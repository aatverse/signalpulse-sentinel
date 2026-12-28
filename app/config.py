from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = Path(os.getenv("DB_PATH", str(DATA_DIR / "signalpulse.db")))

# Polling intervals in seconds
TIER_INTERVALS = {
    "fast": 120,     # 2 min: breaking cyber, HN, GitHub advisories, CISA KEV
    "medium": 600,   # 10 min: AI labs, tech news, India tech, robotics, quantum, YouTube
    "slow": 14400,   # 4 hr: research papers (arXiv, HF Daily Papers)
}


@dataclass(frozen=True)
class SourceDef:
    id: str
    name: str
    url: str
    kind: str  # rss | hn | ghsa | cisa_kev | hf_papers | youtube_rss
    category: str  # cyber | ai | robotics | quantum | tech | india_tech | research | youtube
    tier: str  # fast | medium | slow
    authority: int  # 1-10 source trust weight
    enabled: bool = True
    tags: tuple[str, ...] = field(default_factory=tuple)


DEFAULT_SOURCES: list[SourceDef] = [
    # --- FAST TIER: Breaking Cybersecurity & Real-time Tech ---
    SourceDef(
        id="bleepingcomputer",
        name="BleepingComputer",
        url="https://www.bleepingcomputer.com/feed/",
        kind="rss",
        category="cyber",
        tier="fast",
        authority=9,
        tags=("cyber", "breach", "malware"),
    ),
    SourceDef(
        id="thehackernews",
        name="The Hacker News",
        url="https://feeds.feedburner.com/TheHackersNews",
        kind="rss",
        category="cyber",
        tier="fast",
        authority=9,
        tags=("cyber", "vuln", "exploit"),
    ),
    SourceDef(
        id="securityweek",
        name="SecurityWeek",
        url="https://www.securityweek.com/feed/",
        kind="rss",
        category="cyber",
        tier="fast",
        authority=8,
        tags=("cyber", "enterprise"),
    ),
    SourceDef(
        id="krebsonsecurity",
        name="Krebs on Security",
        url="https://krebsonsecurity.com/feed/",
        kind="rss",
        category="cyber",
        tier="fast",
        authority=10,
        tags=("cyber", "investigations"),
    ),
    SourceDef(
        id="darkreading",
        name="Dark Reading",
        url="https://www.darkreading.com/rss.xml",
        kind="rss",
        category="cyber",
        tier="fast",
        authority=8,
        tags=("cyber", "threat-intel"),
    ),
    SourceDef(
        id="ghsa",
        name="GitHub Security Advisories",
        url="https://api.github.com/advisories?per_page=20&sort=published&direction=desc",
        kind="ghsa",
        category="cyber",
        tier="fast",
        authority=10,
        tags=("cyber", "github", "cve", "supply-chain"),
    ),
    SourceDef(
        id="cisa_kev",
        name="CISA KEV Catalog",
        url="https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json",
        kind="cisa_kev",
        category="cyber",
        tier="fast",
        authority=10,
        tags=("cyber", "zero-day", "kev", "gov"),
    ),
    SourceDef(
        id="hn_front",
        name="Hacker News (Live)",
        url="https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=30",
        kind="hn",
        category="tech",
        tier="fast",
        authority=8,
        tags=("social", "realtime", "dev"),
    ),
    # --- MEDIUM TIER: AI Labs, Robotics, Quantum, Tech & India, YouTube ---
    SourceDef(
        id="openai_news",
        name="OpenAI News",
        url="https://openai.com/news/rss.xml",
        kind="rss",
        category="ai",
        tier="medium",
        authority=10,
        tags=("ai", "official-lab"),
    ),
    SourceDef(
        id="deepmind_blog",
        name="Google DeepMind",
        url="https://deepmind.google/blog/rss.xml",
        kind="rss",
        category="ai",
        tier="medium",
        authority=10,
        tags=("ai", "official-lab", "research"),
    ),
    SourceDef(
        id="nvidia_blog",
        name="NVIDIA Blog",
        url="https://blogs.nvidia.com/feed/",
        kind="rss",
        category="ai",
        tier="medium",
        authority=8,
        tags=("ai", "chips", "robotics"),
    ),
    SourceDef(
        id="ieee_robotics",
        name="IEEE Spectrum Robotics",
        url="https://spectrum.ieee.org/feeds/topic/robotics.rss",
        kind="rss",
        category="robotics",
        tier="medium",
        authority=9,
        tags=("robotics", "hardware"),
    ),
    SourceDef(
        id="quantum_insider",
        name="The Quantum Insider",
        url="https://thequantuminsider.com/feed/",
        kind="rss",
        category="quantum",
        tier="medium",
        authority=8,
        tags=("quantum", "computing"),
    ),
    SourceDef(
        id="ars_technica",
        name="Ars Technica",
        url="https://feeds.arstechnica.com/arstechnica/technology-lab",
        kind="rss",
        category="tech",
        tier="medium",
        authority=8,
        tags=("tech", "science"),
    ),
    SourceDef(
        id="techcrunch",
        name="TechCrunch",
        url="https://techcrunch.com/feed/",
        kind="rss",
        category="tech",
        tier="medium",
        authority=7,
        tags=("tech", "startups", "ai"),
    ),
    SourceDef(
        id="the_verge",
        name="The Verge",
        url="https://www.theverge.com/rss/index.xml",
        kind="rss",
        category="tech",
        tier="medium",
        authority=7,
        tags=("tech", "consumer"),
    ),
    SourceDef(
        id="mit_tr",
        name="MIT Technology Review",
        url="https://www.technologyreview.com/feed/",
        kind="rss",
        category="ai",
        tier="medium",
        authority=9,
        tags=("ai", "deep-tech", "policy"),
    ),
    SourceDef(
        id="toi_tech",
        name="Times of India Tech",
        url="https://timesofindia.indiatimes.com/rssfeeds/66949542.cms",
        kind="rss",
        category="india_tech",
        tier="medium",
        authority=7,
        tags=("india", "tech"),
    ),
    SourceDef(
        id="yt_twominutepapers",
        name="YouTube · Two Minute Papers",
        url="https://www.youtube.com/feeds/videos.xml?channel_id=UCbfYPyITQ-7l4upoX8nvctg",
        kind="youtube_rss",
        category="youtube",
        tier="medium",
        authority=7,
        tags=("youtube", "ai", "papers"),
    ),
    SourceDef(
        id="yt_fireship",
        name="YouTube · Fireship",
        url="https://www.youtube.com/feeds/videos.xml?channel_id=UCsBjURrPoezykLs9EqgamOA",
        kind="youtube_rss",
        category="youtube",
        tier="medium",
        authority=7,
        tags=("youtube", "tech", "dev"),
    ),
    # --- SLOW TIER: Research Papers ---
    SourceDef(
        id="hf_daily_papers",
        name="Hugging Face Daily Papers",
        url="https://huggingface.co/api/daily_papers?limit=25",
        kind="hf_papers",
        category="research",
        tier="slow",
        authority=9,
        tags=("ai", "papers", "arxiv"),
    ),
    SourceDef(
        id="arxiv_cs_ai",
        name="arXiv · cs.AI",
        url="https://rss.arxiv.org/rss/cs.AI",
        kind="rss",
        category="research",
        tier="slow",
        authority=9,
        tags=("arxiv", "ai", "papers"),
    ),
    SourceDef(
        id="arxiv_cs_cr",
        name="arXiv · cs.CR (Security)",
        url="https://rss.arxiv.org/rss/cs.CR",
        kind="rss",
        category="research",
        tier="slow",
        authority=9,
        tags=("arxiv", "cyber", "papers"),
    ),
    SourceDef(
        id="arxiv_cs_ro",
        name="arXiv · cs.RO (Robotics)",
        url="https://rss.arxiv.org/rss/cs.RO",
        kind="rss",
        category="research",
        tier="slow",
        authority=9,
        tags=("arxiv", "robotics", "papers"),
    ),
    SourceDef(
        id="arxiv_quant_ph",
        name="arXiv · quant-ph (Quantum)",
        url="https://rss.arxiv.org/rss/quant-ph",
        kind="rss",
        category="research",
        tier="slow",
        authority=9,
        tags=("arxiv", "quantum", "papers"),
    ),
]

CATEGORY_LABELS = {
    "cyber": "Cybersecurity",
    "ai": "AI",
    "robotics": "Robotics",
    "quantum": "Quantum",
    "tech": "Big Tech",
    "india_tech": "India Tech",
    "research": "Research",
    "youtube": "YouTube",
}

SEVERITY_ORDER = {"green": 1, "yellow": 2, "red": 3}

DEFAULT_SETTINGS = {
    "push_min_severity": os.getenv("PUSH_MIN_SEVERITY", "yellow"),
    "ntfy_server": os.getenv("NTFY_SERVER", "https://ntfy.sh"),
    "ntfy_topic": os.getenv("NTFY_TOPIC", ""),
    "telegram_bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
    "telegram_chat_id": os.getenv("TELEGRAM_CHAT_ID", ""),
    "discord_webhook_url": os.getenv("DISCORD_WEBHOOK_URL", ""),
    "public_base_url": os.getenv("PUBLIC_BASE_URL", "http://localhost:8080"),
    "browser_notify_min": "yellow",
    "llm_provider": os.getenv("LLM_PROVIDER", "auto"),
    "digest_include_green": "true",
}
