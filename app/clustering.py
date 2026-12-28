from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from .fetcher import normalize_url

STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "over", "after",
    "before", "about", "what", "when", "where", "how", "why", "who", "are", "was",
    "were", "will", "would", "could", "should", "has", "have", "had", "been", "being",
    "its", "their", "them", "they", "you", "your", "our", "out", "new", "now", "more",
    "most", "than", "just", "says", "said", "report", "reports", "news", "latest",
    "update", "updates", "breaking", "alert", "video", "youtube", "today", "week",
    "year", "years", "make", "makes", "using", "used", "via", "amid", "back", "can",
    "not", "but", "all", "one", "two", "first", "high", "critical", "moderate", "low",
}

CVE_PATTERN = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.IGNORECASE)
TOKEN_PATTERN = re.compile(r"[a-z0-9][a-z0-9+#.-]{1,24}")


def extract_cves(text: str) -> set[str]:
    return {m.upper() for m in CVE_PATTERN.findall(text or "")}


def tokenize(text: str) -> set[str]:
    lowered = (text or "").lower()
    raw_tokens = TOKEN_PATTERN.findall(lowered)
    tokens: set[str] = set()
    for t in raw_tokens:
        t = t.strip(".-")
        if len(t) < 3 or t in STOPWORDS or t.isdigit():
            continue
        tokens.add(t)
    return tokens


def _hours_apart(iso_a: str | None, iso_b: str | None) -> float:
    if not iso_a or not iso_b:
        return 0.0
    try:
        a = datetime.fromisoformat(iso_a.replace("Z", "+00:00"))
        b = datetime.fromisoformat(iso_b.replace("Z", "+00:00"))
        if a.tzinfo is None:
            a = a.replace(tzinfo=timezone.utc)
        if b.tzinfo is None:
            b = b.replace(tzinfo=timezone.utc)
        return abs((a - b).total_seconds()) / 3600.0
    except Exception:
        return 0.0


def find_matching_cluster(
    article: dict[str, Any],
    recent_clusters: list[dict[str, Any]],
    max_window_hours: float = 96.0,
) -> dict[str, Any] | None:
    """Finds an existing story cluster that matches the incoming article."""
    norm_url = normalize_url(article.get("url", ""))
    title = article.get("title", "")
    art_tokens = tokenize(title)
    art_cves = extract_cves(f"{title} {article.get('excerpt', '')}")
    art_time = article.get("published_at") or article.get("fetched_at")

    best_cluster: dict[str, Any] | None = None
    best_sim = 0.0

    for cluster in recent_clusters:
        if normalize_url(cluster.get("canonical_url", "")) == norm_url:
            return cluster

        if _hours_apart(art_time, cluster.get("last_updated_at")) > max_window_hours:
            continue

        # Exact CVE match is almost always the same vulnerability event
        cl_cves = extract_cves(cluster.get("title", ""))
        if art_cves and cl_cves and (art_cves & cl_cves):
            return cluster

        cl_tokens: set[str] = cluster.get("tokens") or tokenize(cluster.get("title", ""))
        if not art_tokens or not cl_tokens:
            continue

        overlap = art_tokens & cl_tokens
        n_overlap = len(overlap)
        if n_overlap < 2:
            continue

        union = art_tokens | cl_tokens
        jaccard = n_overlap / len(union)
        overlap_coeff = n_overlap / min(len(art_tokens), len(cl_tokens))

        if (jaccard >= 0.40 and n_overlap >= 3) or (overlap_coeff >= 0.65 and n_overlap >= 3):
            sim = max(jaccard, overlap_coeff * 0.85)
            if sim > best_sim:
                best_sim = sim
                best_cluster = cluster

    return best_cluster
