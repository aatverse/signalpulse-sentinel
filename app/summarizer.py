from __future__ import annotations

import ipaddress
import json
import re
import socket
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from .db import Database
from .fetcher import USER_AGENT
from .triage import active_llm_provider, llm_generate_text

SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])")


def _is_safe_public_url(url: str) -> bool:
    """Blocks non-HTTP schemes and private/loopback IPs (SSRF guard)."""
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        host = parsed.hostname.lower()
        if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
            return False
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return True
    except Exception:
        return False


async def fetch_article_text(url: str) -> str:
    if not _is_safe_public_url(url):
        return ""
    try:
        async with httpx.AsyncClient(
            timeout=10.0,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            r = await client.get(url)
            if r.status_code != 200:
                return ""
            ctype = r.headers.get("content-type", "").lower()
            if "text/html" not in ctype and "application/xhtml" not in ctype:
                return ""
            soup = BeautifulSoup(r.text, "html.parser")
            for bad in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript", "svg"]):
                bad.decompose()
            container = soup.find("article") or soup.find("main") or soup.body
            if not container:
                return ""
            paras = [
                re.sub(r"\s+", " ", p.get_text(" ", strip=True))
                for p in container.find_all("p")
            ]
            meaningful = [
                p for p in paras
                if len(p) >= 55
                and "cookie" not in p.lower()[:40]
                and "subscribe to" not in p.lower()[:40]
                and "sign up for" not in p.lower()[:40]
                and "all rights reserved" not in p.lower()
            ]
            return "\n".join(meaningful[:18])[:7000]
    except Exception:
        return ""


def _extractive_summary(title: str, source_texts: list[tuple[str, str]]) -> tuple[str, list[str]]:
    """Zero-hallucination extractive summarizer grounded strictly in fetched source text."""
    title_words = {
        w.lower() for w in re.findall(r"[a-z0-9]{3,}", title)
    }
    candidates: list[tuple[float, str, str]] = []
    seen_norm: set[str] = set()

    key_terms = re.compile(
        r"\b(confirmed|disclosed|patched|exploited|breach|stolen|million|billion|percent|%|"
        r"released|announced|researchers|attackers|vulnerability|cve-\d{4}-\d+|update|model|"
        r"benchmark|government|warned|cisa|microsoft|openai|google|apple|meta|nvidia|linux)\b",
        re.I,
    )

    for source_name, text in source_texts:
        raw_sentences = SENTENCE_SPLIT.split(re.sub(r"\s+", " ", text).strip())
        for idx, sent in enumerate(raw_sentences[:25]):
            sent = sent.strip()
            if len(sent) < 48 or len(sent) > 340:
                continue
            low = sent.lower()
            if any(skip in low for skip in ("read more", "click here", "advertisement", "follow us on", "share this", "discussion: https://news.ycombinator")):
                continue
            sig = re.sub(r"[^a-z0-9]+", "", low)[:60]
            if sig in seen_norm:
                continue
            seen_norm.add(sig)

            words = set(re.findall(r"[a-z0-9]{3,}", low))
            overlap = len(words & title_words)
            kw_hits = len(key_terms.findall(sent))
            has_num = 1.5 if re.search(r"\d", sent) else 0.0
            lead_bonus = 2.0 if idx < 2 else (1.0 if idx < 5 else 0.0)
            score = overlap * 1.4 + kw_hits * 1.1 + has_num + lead_bonus
            candidates.append((score, sent, source_name))

    candidates.sort(key=lambda x: x[0], reverse=True)

    picked: list[str] = []
    picked_sets: list[set[str]] = []
    for _, sent, _ in candidates:
        wset = set(re.findall(r"[a-z0-9]{3,}", sent.lower()))
        if any(len(wset & ps) / max(1, min(len(wset), len(ps))) > 0.65 for ps in picked_sets):
            continue
        picked.append(sent)
        picked_sets.append(wset)
        if len(picked) >= 6:
            break

    if not picked:
        fallback = source_texts[0][1][:320].strip() if source_texts and source_texts[0][1] else ""
        if fallback:
            return fallback, [f"Open the source links below for full details on: {title}."]
        return (
            f"Breaking item tracked from verified feed sources: {title}.",
            ["Full article body could not be fetched directly; click the cited source links below to read the original report."],
        )

    overview = " ".join(picked[:2])
    if len(picked) > 2:
        bullets = picked[2:6]
    elif len(candidates) > 1:
        bullets = [c[1] for c in candidates[1:4] if c[1] != picked[0]]
    else:
        bullets = [picked[0]]
    return overview, bullets


async def summarize_cluster(db: Database, cluster_id: str, force: bool = False) -> dict[str, Any] | None:
    cluster = db.get_cluster(cluster_id)
    if not cluster:
        return None
    if cluster.get("summary") and not force:
        return cluster

    articles = db.get_cluster_articles(cluster_id)
    if not articles:
        return cluster

    source_texts: list[tuple[str, str]] = []
    # Fetch full article text for up to top 2 authoritative sources
    for art in articles[:2]:
        full = art.get("full_text") or ""
        if not full:
            fetched = await fetch_article_text(art["url"])
            if fetched:
                db.save_article_full_text(art["id"], fetched)
                full = fetched
        combined = (full or art.get("excerpt") or "").strip()
        if combined:
            source_texts.append((art["source_name"], combined))

    # Add excerpts from remaining corroborating sources
    for art in articles[2:5]:
        exc = (art.get("excerpt") or "").strip()
        if exc:
            source_texts.append((art["source_name"], exc))

    llm_pref = db.get_setting("llm_provider", "auto")
    if active_llm_provider(llm_pref) and source_texts:
        context_blocks = []
        for idx, (sname, text) in enumerate(source_texts[:4], start=1):
            context_blocks.append(f"[Source {idx}: {sname}]\n{text[:2200]}")
        prompt = (
            "Summarize this breaking tech/cyber news story STRICTLY using only the source excerpts below. "
            "Do NOT add outside facts or speculate. If a detail is unconfirmed, state that clearly.\n"
            "Return ONLY valid JSON: "
            "{\"summary\": \"2 crisp sentences\", \"bullets\": [\"key fact 1\", \"key fact 2\", \"key fact 3\"]}\n\n"
            f"Headline: {cluster['title']}\nVerification: {cluster['verification']} ({cluster['source_count']} source(s))\n\n"
            + "\n\n".join(context_blocks)
        )
        llm_res = await llm_generate_text(prompt, preferred=llm_pref, max_tokens=420)
        if llm_res:
            raw_text, mode = llm_res
            try:
                m = re.search(r"\{.*\}", raw_text, re.S)
                if m:
                    parsed = json.loads(m.group(0))
                    summary = str(parsed.get("summary", "")).strip()
                    bullets = [str(b).strip() for b in parsed.get("bullets", []) if str(b).strip()][:5]
                    if summary:
                        return db.save_cluster_summary(cluster_id, summary, bullets, mode)
            except Exception:
                pass

    # Grounded extractive fallback (always works, zero API keys, zero hallucinations)
    summary, bullets = _extractive_summary(cluster["title"], source_texts)
    return db.save_cluster_summary(cluster_id, summary, bullets, "extractive-grounded")
