from __future__ import annotations

import asyncio
import hashlib
import html
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import feedparser
import httpx
from bs4 import BeautifulSoup

USER_AGENT = "SignalPulse/1.0 (+tech-cyber-sentinel; contact: local)"

NOISE_PATTERNS = re.compile(
    r"\b(wordle|connections hint|strands hint|quordle|horoscope|promo code|coupon|"
    r"black friday deal|prime day|best deals|save \$\d+|% off|gift guide|"
    r"astrology|bollywood|cricket match score|ipl score|movie review|box office|"
    r"tv show|netflix release|price prediction|memecoin|dogecoin rally|shiba inu|"
    r"virtual event|register now|live webinar)\b",
    re.IGNORECASE,
)

TECH_RELEVANCE_HN = re.compile(
    r"\b(ai|llm|gpt|claude|gemini|openai|anthropic|deepmind|meta|llama|deepseek|agent|rag|"
    r"cyber|security|hack|breach|vuln|cve|zero-day|0day|ransomware|malware|exploit|phish|"
    r"auth|crypto|binance|coinbase|wallet|linux|kernel|openssl|ssh|rust|python|git|github|"
    r"robot|humanoid|drone|quantum|qubit|nvidia|chip|gpu|tpu|cuda|apple|google|microsoft|"
    r"aws|cloudflare|spacex|tesla|elon|rogue|jailbreak|alignment|safety|model|paper|arxiv)\b",
    re.IGNORECASE,
)

TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "utm_id", "fbclid", "gclid", "mc_cid", "mc_eid", "ref", "source", "s", "si",
}


def normalize_url(raw_url: str) -> str:
    if not raw_url:
        return ""
    raw_url = raw_url.strip()
    try:
        parsed = urlparse(raw_url)
        scheme = "https" if parsed.scheme in ("http", "https") else parsed.scheme
        netloc = parsed.netloc.lower()
        if netloc.startswith("www."):
            netloc = netloc[4:]
        path = parsed.path.rstrip("/") or "/"
        query_pairs = [
            (k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if k.lower() not in TRACKING_PARAMS
        ]
        query = urlencode(sorted(query_pairs))
        return urlunparse((scheme, netloc, path, "", query, ""))
    except Exception:
        return raw_url


def strip_html(raw: str, max_len: int = 800) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    if "<" in text and ">" in text:
        soup = BeautifulSoup(text, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        text = soup.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 1].rsplit(" ", 1)[0] + "…"
    return text


def parse_date(val: Any) -> str | None:
    if not val:
        return None
    now = datetime.now(timezone.utc)
    dt: datetime | None = None
    if isinstance(val, datetime):
        dt = val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    else:
        s = str(val).strip()
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            try:
                dt = parsedate_to_datetime(s)
            except Exception:
                return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc)
    if dt > now:
        dt = now
    return dt.isoformat()


def make_article_id(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]


def is_noise(title: str, excerpt: str = "") -> bool:
    blob = f"{title} {excerpt[:200]}"
    return bool(NOISE_PATTERNS.search(blob))


async def fetch_source(source: dict[str, Any], client: httpx.AsyncClient) -> list[dict[str, Any]]:
    kind = source["kind"]
    url = source["url"]
    resp = None
    for attempt in range(2):
        resp = await client.get(url, timeout=15.0, follow_redirects=True)
        if resp.status_code in (429, 502, 503, 504) and attempt == 0:
            await asyncio.sleep(1.5)
            continue
        break
    assert resp is not None
    resp.raise_for_status()

    if kind in ("rss", "youtube_rss"):
        items = _parse_rss(resp.content, source)
    elif kind == "hn":
        items = _parse_hn(resp.json(), source)
    elif kind == "ghsa":
        items = _parse_ghsa(resp.json(), source)
    elif kind == "cisa_kev":
        items = _parse_cisa_kev(resp.json(), source)
    elif kind == "hf_papers":
        items = _parse_hf_papers(resp.json(), source)
    else:
        items = _parse_rss(resp.content, source)

    cleaned: list[dict[str, Any]] = []
    seen: set[str] = set()
    now_iso = datetime.now(timezone.utc).isoformat()
    for item in items:
        norm = normalize_url(item.get("url", ""))
        title = strip_html(item.get("title", ""), max_len=240)
        excerpt = strip_html(item.get("excerpt", ""), max_len=850)
        if not norm or not title or norm in seen:
            continue
        if is_noise(title, excerpt):
            continue
        seen.add(norm)
        cleaned.append(
            {
                "id": make_article_id(norm),
                "source_id": source["id"],
                "source_name": source["name"],
                "source_authority": source["authority"],
                "category": item.get("category") or source["category"],
                "tags": list(set(source.get("tags", [])) | set(item.get("extra_tags", []))),
                "title": title,
                "url": norm,
                "excerpt": excerpt,
                "published_at": item.get("published_at") or now_iso,
                "fetched_at": now_iso,
            }
        )
    return cleaned


def _parse_rss(raw_bytes: bytes, source: dict[str, Any]) -> list[dict[str, Any]]:
    feed = feedparser.parse(raw_bytes)
    out: list[dict[str, Any]] = []
    for entry in feed.entries[:25]:
        link = getattr(entry, "link", "") or ""
        title = getattr(entry, "title", "") or ""
        summary = (
            getattr(entry, "summary", "")
            or getattr(entry, "description", "")
            or ""
        )
        if hasattr(entry, "content") and entry.content:
            content_val = entry.content[0].get("value", "")
            if len(content_val) > len(summary):
                summary = content_val
        pub = (
            getattr(entry, "published", None)
            or getattr(entry, "updated", None)
            or getattr(entry, "created", None)
        )
        if source["kind"] == "youtube_rss":
            media_group = getattr(entry, "media_description", "") or summary
            summary = f"YouTube video from {source['name']}. {media_group}"
        out.append(
            {
                "title": title,
                "url": link,
                "excerpt": summary,
                "published_at": parse_date(pub),
                "extra_tags": ["youtube"] if source["kind"] == "youtube_rss" else [],
            }
        )
    return out


def _parse_hn(data: dict[str, Any], source: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for hit in data.get("hits", []):
        title = hit.get("title") or ""
        url = hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
        points = hit.get("points") or 0
        comments = hit.get("num_comments") or 0
        if not title:
            continue
        # Filter HN frontpage to keep it laser-focused on tech/AI/cyber/robotics/quantum
        if not TECH_RELEVANCE_HN.search(title) and points < 250:
            continue
        hn_discussion = f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
        excerpt = f"Trending on Hacker News ({points} points, {comments} comments). Discussion: {hn_discussion}"
        out.append(
            {
                "title": title,
                "url": url,
                "excerpt": excerpt,
                "published_at": parse_date(hit.get("created_at")),
                "extra_tags": ["hn-trending"] if points >= 200 else [],
            }
        )
    return out


def _parse_ghsa(data: Any, source: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(data, list):
        return []
    out: list[dict[str, Any]] = []
    for adv in data[:20]:
        sev = (adv.get("severity") or "unknown").lower()
        # Skip low/unknown advisories to prevent noisy alerts
        if sev not in ("critical", "high", "moderate"):
            continue
        ghsa_id = adv.get("ghsa_id") or ""
        cve_id = adv.get("cve_id") or ""
        summary_title = adv.get("summary") or f"Security Advisory {ghsa_id}"
        desc = adv.get("description") or ""
        cvss = (adv.get("cvss") or {}).get("score")
        pkgs = []
        for v in (adv.get("vulnerabilities") or [])[:3]:
            pkg = v.get("package") or {}
            if pkg.get("name"):
                eco = pkg.get("ecosystem") or ""
                pkgs.append(f"{eco}:{pkg['name']}" if eco else pkg["name"])
        pkg_str = ", ".join(pkgs)
        prefix = f"[{sev.upper()}] "
        if cve_id:
            prefix += f"{cve_id} · "
        title = f"{prefix}{summary_title}"
        meta = []
        if ghsa_id:
            meta.append(ghsa_id)
        if cvss:
            meta.append(f"CVSS {cvss}")
        if pkg_str:
            meta.append(f"Affected: {pkg_str}")
        excerpt = (" | ".join(meta) + ". " if meta else "") + desc
        extra_tags = ["github", sev]
        if cve_id:
            extra_tags.append(cve_id.lower())
        out.append(
            {
                "title": title,
                "url": adv.get("html_url") or f"https://github.com/advisories/{ghsa_id}",
                "excerpt": excerpt,
                "published_at": parse_date(adv.get("published_at")),
                "extra_tags": extra_tags,
            }
        )
    return out


def _parse_cisa_kev(data: dict[str, Any], source: dict[str, Any]) -> list[dict[str, Any]]:
    vulns = data.get("vulnerabilities") or []
    vulns_sorted = sorted(vulns, key=lambda v: v.get("dateAdded", ""), reverse=True)
    out: list[dict[str, Any]] = []
    for v in vulns_sorted[:15]:
        cve = v.get("cveID") or ""
        vendor = v.get("vendorProject") or ""
        product = v.get("product") or ""
        name = v.get("vulnerabilityName") or ""
        desc = v.get("shortDescription") or ""
        ransom = v.get("knownRansomwareCampaignUse") == "Known"
        title = f"CISA KEV: {vendor} {product} — {cve} ({name})".strip()
        excerpt = (
            f"Actively exploited vulnerability added to CISA KEV on {v.get('dateAdded')}. "
            f"{'Known ransomware campaign use. ' if ransom else ''}"
            f"{desc} Remediation: {v.get('requiredAction', '')}"
        )
        out.append(
            {
                "title": title,
                "url": f"https://nvd.nist.gov/vuln/detail/{cve}" if cve else "https://www.cisa.gov/known-exploited-vulnerabilities-catalog",
                "excerpt": excerpt,
                "published_at": parse_date(v.get("dateAdded")),
                "extra_tags": ["zero-day", "kev", cve.lower()] + (["ransomware"] if ransom else []),
            }
        )
    return out


def _parse_hf_papers(data: Any, source: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(data, list):
        return []
    out: list[dict[str, Any]] = []
    for row in data[:20]:
        paper = row.get("paper") or row
        paper_id = paper.get("id") or ""
        title = paper.get("title") or ""
        summary = paper.get("summary") or ""
        upvotes = paper.get("upvotes") or row.get("upvotes") or 0
        if not title or not paper_id:
            continue
        url = f"https://huggingface.co/papers/{paper_id}"
        excerpt = f"Trending AI paper on Hugging Face ({upvotes} upvotes, arXiv:{paper_id}). {summary}"
        out.append(
            {
                "title": title,
                "url": url,
                "excerpt": excerpt,
                "published_at": parse_date(row.get("publishedAt") or paper.get("publishedAt")),
                "extra_tags": ["arxiv", "paper"] + (["trending-paper"] if upvotes >= 25 else []),
            }
        )
    return out
