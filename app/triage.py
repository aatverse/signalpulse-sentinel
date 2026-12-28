from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx

CRITICAL_PATTERNS: list[tuple[re.Pattern[str], int, str]] = [
    (re.compile(r"\b(zero[- ]?day|0[- ]?day|actively exploited|in the wild|cisa kev|emergency patch)\b", re.I), 38, "Active exploitation / zero-day"),
    (re.compile(r"\b(remote code execution|\brce\b|unauthenticated|no[- ]?login exploit|pre[- ]?auth|cvss\s*(9\.\d|10(\.0)?))\b", re.I), 32, "Critical RCE / auth bypass"),
    (re.compile(r"\b(ransomware|supply[- ]?chain attack|breach(?:ed|es)?|data leak|expos(?:ed|ure) of customer|platform offline|hacked|drained|stolen|heist|exploit(?:ed)? for \$\d+|billion.*hack|million.*hack)\b", re.I), 32, "Major hack / breach / outage"),
    (re.compile(r"\b(rogue ai|ai agent.*(?:rogue|escape|attack|hack|autonomous)|self[- ]replicat|sandbox(?:es)?.*(?:breach|escape)|critical jailbreak|ai safety incident|model leaked)\b", re.I), 34, "Rogue AI / sandbox breach"),
    (re.compile(r"\b(gpt-?[5-9]|o[3-9]|claude\s*[4-9]|gemini\s*[3-9]|deepseek[- ]?r[2-9]|llama\s*[4-9]|agi\b|superintelligence|quantum supremacy|breaks? rsa|post[- ]quantum crack)\b", re.I), 28, "Frontier model / major breakthrough"),
    (re.compile(r"\b(binance|coinbase|openai|anthropic|deepmind|mistral|xai|microsoft|apple|google|amazon|aws|cloudflare|crowdstrike|nvidia|linux kernel|openssl|meta)\b", re.I), 16, "Major platform involved"),
    (re.compile(r"\b(malware|backdoor|botnet|trojan|infostealer|spyware|apt\d+|state[- ]sponsored|nation[- ]state|ddos|exploit)\b", re.I), 22, "Active cyber threat"),
    (re.compile(r"\b(elon musk|sam altman|dario amodei|demis hassabis|jensen huang|satya nadella|sundar pichai)\b", re.I), 14, "High-impact tech leader news"),
    (re.compile(r"\b(critical vulnerability|high severity|security advisory|cve-\d{4}-\d{4,7}|flaw allows|patches? \d+ vulns)\b", re.I), 20, "Tracked security vulnerability"),
]

NOTABLE_PATTERNS: list[tuple[re.Pattern[str], int, str]] = [
    (re.compile(r"\b(agentic|ai agents?|autonomous|multimodal|reasoning model|open[- ]weights?|fine[- ]tun|benchmark|sota|frontier)\b", re.I), 12, "Notable AI development"),
    (re.compile(r"\b(humanoid|boston dynamics|figure ai|optimus|robotics?|drone swarm|autonomous vehicle|waymo)\b", re.I), 14, "Robotics milestone"),
    (re.compile(r"\b(quantum|qubit|error correction|cryogenic|topological|photonic)\b", re.I), 14, "Quantum computing update"),
    (re.compile(r"\b(acquisition|acquires|billion|funding|ipo|ban|lawsuit|regulation|antitrust|outage|down globally|global outage)\b", re.I), 14, "Major industry / outage event"),
    (re.compile(r"\b(india|isro|upi|meity|cert-in|bangalore|bengaluru|iit|tata|reliance|jio)\b", re.I), 10, "India tech relevance"),
    (re.compile(r"\b(vulnerability|exploit|patch|phishing|credential|leak|exposed|misconfig|breach|cyber)\b", re.I), 12, "Cybersecurity relevance"),
]

CATEGORY_BOOST = {
    "cyber": 10,
    "ai": 8,
    "quantum": 6,
    "robotics": 6,
    "research": 4,
    "india_tech": 4,
    "tech": 3,
    "youtube": 2,
}

CATEGORY_DETECT: list[tuple[str, re.Pattern[str]]] = [
    ("cyber", re.compile(r"\b(cve-\d{4}-\d+|ransomware|malware|zero[- ]?day|phishing|hacked|breach|exploit|cyber|vulnerability|infostealer|botnet|cisa|ddos|backdoor|trojan|ghsa)\b", re.I)),
    ("quantum", re.compile(r"\b(quantum|qubit|post[- ]quantum|quantum computer|error[- ]corrected)\b", re.I)),
    ("robotics", re.compile(r"\b(robot|robotics|humanoid|drone|quadruped|actuator|autonomous vehicle|optimus)\b", re.I)),
    ("ai", re.compile(r"\b(ai|llm|gpt|claude|gemini|openai|anthropic|deepmind|neural|transformer|diffusion|agentic|ai agent|deepseek|llama|nvidia)\b", re.I)),
]


def detect_category(title: str, excerpt: str, default_category: str) -> str:
    if default_category in ("youtube", "research", "india_tech"):
        return default_category
    text = f"{title} {excerpt[:250]}"
    for cat, pat in CATEGORY_DETECT:
        if pat.search(text):
            return cat
    return default_category


def score_to_severity(score: int) -> str:
    if score >= 70:
        return "red"
    if score >= 40:
        return "yellow"
    return "green"


def compute_verification(source_count: int, max_authority: int) -> str:
    if source_count >= 2:
        return "corroborated"
    if max_authority >= 9:
        return "single_official"
    return "unverified"


def heuristic_triage(
    title: str,
    excerpt: str,
    category: str,
    source_authority: int = 7,
    source_count: int = 1,
    extra_tags: list[str] | None = None,
) -> dict[str, Any]:
    blob = f"{title} {excerpt[:500]}"
    tags = set(extra_tags or [])
    score = 10 + CATEGORY_BOOST.get(category, 2)
    reasons: list[str] = []

    if source_authority >= 9:
        score += 8
        reasons.append("High-authority primary source")
    elif source_authority >= 8:
        score += 4

    if "[CRITICAL]" in title.upper():
        score += 30
        reasons.append("Marked CRITICAL by GitHub Advisory")
    elif "[HIGH]" in title.upper():
        score += 18
        reasons.append("Marked HIGH severity by GitHub Advisory")

    if "hn-trending" in tags:
        score += 14
        reasons.append("High Hacker News traction")
    if "trending-paper" in tags:
        score += 12
        reasons.append("Trending research paper")

    matched_crit = 0
    for pat, pts, reason in CRITICAL_PATTERNS:
        if pat.search(blob):
            score += pts
            if reason not in reasons:
                reasons.append(reason)
            matched_crit += 1
            if matched_crit >= 3:
                break

    matched_notable = 0
    for pat, pts, reason in NOTABLE_PATTERNS:
        if pat.search(blob):
            score += pts
            if reason not in reasons and len(reasons) < 5:
                reasons.append(reason)
            matched_notable += 1
            if matched_notable >= 2:
                break

    # Corroboration boost! Breaking news picked up by multiple independent outlets climbs fast
    if source_count >= 4:
        score += 24
        reasons.insert(0, f"Corroborated by {source_count} independent sources")
    elif source_count == 3:
        score += 18
        reasons.insert(0, "Corroborated by 3 independent sources")
    elif source_count == 2:
        score += 11
        reasons.insert(0, "Corroborated by 2 independent sources")

    score = max(5, min(100, int(score)))
    severity = score_to_severity(score)
    verification = compute_verification(source_count, source_authority)

    return {
        "score": score,
        "severity": severity,
        "reasons": reasons[:5] if reasons else ["General tech monitoring"],
        "verification": verification,
        "category": detect_category(title, excerpt, category),
        "triage_mode": "heuristic",
    }


def active_llm_provider(preferred: str = "auto") -> str | None:
    pref = (preferred or os.getenv("LLM_PROVIDER", "auto")).lower()
    has_gemini = bool(os.getenv("GEMINI_API_KEY", "").strip())
    has_openai = bool(os.getenv("OPENAI_API_KEY", "").strip())
    has_anthropic = bool(os.getenv("ANTHROPIC_API_KEY", "").strip())

    if pref == "gemini" and has_gemini:
        return "gemini"
    if pref == "openai" and has_openai:
        return "openai"
    if pref == "anthropic" and has_anthropic:
        return "anthropic"
    if pref == "none":
        return None
    if has_gemini:
        return "gemini"
    if has_openai:
        return "openai"
    if has_anthropic:
        return "anthropic"
    return None


async def llm_generate_text(prompt: str, preferred: str = "auto", max_tokens: int = 450) -> tuple[str, str] | None:
    """Calls whichever LLM API key is configured. Returns (text, provider_name) or None."""
    provider = active_llm_provider(preferred)
    if not provider:
        return None

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            if provider == "gemini":
                key = os.getenv("GEMINI_API_KEY", "").strip()
                model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.2, "maxOutputTokens": max_tokens},
                }
                r = await client.post(url, json=payload)
                r.raise_for_status()
                data = r.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                return text.strip(), f"gemini:{model}"

            if provider == "openai":
                key = os.getenv("OPENAI_API_KEY", "").strip()
                model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
                r = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.2,
                        "max_tokens": max_tokens,
                    },
                )
                r.raise_for_status()
                text = r.json()["choices"][0]["message"]["content"]
                return text.strip(), f"openai:{model}"

            if provider == "anthropic":
                key = os.getenv("ANTHROPIC_API_KEY", "").strip()
                model = os.getenv("ANTHROPIC_MODEL", "claude-3-5-haiku-latest")
                r = await client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": key,
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json",
                    },
                    json={
                        "model": model,
                        "max_tokens": max_tokens,
                        "messages": [{"role": "user", "content": prompt}],
                    },
                )
                r.raise_for_status()
                text = r.json()["content"][0]["text"]
                return text.strip(), f"anthropic:{model}"
    except Exception:
        return None
    return None


async def triage_story(
    title: str,
    excerpt: str,
    category: str,
    source_authority: int = 7,
    source_count: int = 1,
    extra_tags: list[str] | None = None,
    llm_pref: str = "auto",
) -> dict[str, Any]:
    """Runs fast heuristic triage; if an LLM key is set and story is noteworthy, refines score."""
    base = heuristic_triage(title, excerpt, category, source_authority, source_count, extra_tags)
    provider = active_llm_provider(llm_pref)
    if not provider or base["score"] < 30:
        return base

    prompt = (
        "You are a breaking tech & cybersecurity triage analyst. Score the significance of this story "
        "from 1 to 100 for a reader who wants instant alerts on major AI, Cybersecurity, Robotics, Quantum, "
        "or Big Tech events (e.g., major hacks, zero-days, frontier AI launches, rogue AI incidents, big leadership announcements).\n"
        "Respond ONLY with valid JSON: {\"score\": int, \"reason\": \"short phrase under 10 words\"}\n\n"
        f"Title: {title}\nCategory: {base['category']}\nSources reporting: {source_count}\nExcerpt: {excerpt[:400]}"
    )
    res = await llm_generate_text(prompt, preferred=llm_pref, max_tokens=80)
    if not res:
        return base
    raw_text, mode = res
    try:
        m = re.search(r"\{.*\}", raw_text, re.S)
        if not m:
            return base
        parsed = json.loads(m.group(0))
        llm_score = max(5, min(100, int(parsed["score"])))
        # Blend LLM judgment with deterministic corroboration/source rules
        blended = int(round(llm_score * 0.65 + base["score"] * 0.35))
        reason = str(parsed.get("reason", "")).strip()
        reasons = ([reason] if reason else []) + [r for r in base["reasons"] if r != reason]
        return {
            **base,
            "score": blended,
            "severity": score_to_severity(blended),
            "reasons": reasons[:5],
            "triage_mode": mode,
        }
    except Exception:
        return base
