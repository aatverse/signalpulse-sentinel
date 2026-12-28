from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from .config import CATEGORY_LABELS, SEVERITY_ORDER
from .db import Database

SEVERITY_EMOJI = {"red": "🔴", "yellow": "🟡", "green": "🟢"}
SEVERITY_LABEL = {"red": "CRITICAL", "yellow": "NOTABLE", "green": "WATCH"}
DISCORD_COLORS = {"red": 0xEF4444, "yellow": 0xF59E0B, "green": 0x10B981}
NTFY_PRIORITIES = {"red": "urgent", "yellow": "default", "green": "low"}
NTFY_TAGS = {"red": "rotating_light,red_circle", "yellow": "warning,yellow_circle", "green": "information_source,green_circle"}

VERIFICATION_LABELS = {
    "corroborated": "Corroborated",
    "single_official": "Official source",
    "unverified": "Single source (unverified)",
}


class EventBus:
    """In-memory pub/sub for real-time Server-Sent Events to connected dashboard clients."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(q)

    async def publish(self, event_type: str, data: dict[str, Any]) -> None:
        payload = {"type": event_type, "data": data}
        dead: list[asyncio.Queue[dict[str, Any]]] = []
        for q in list(self._subscribers):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                dead.append(q)
        for q in dead:
            self._subscribers.discard(q)


event_bus = EventBus()


def _format_summary_link(base_url: str, cluster_id: str) -> str:
    clean = (base_url or "http://localhost:8080").rstrip("/")
    return f"{clean}/?story={cluster_id}"


async def send_ntfy(
    cluster: dict[str, Any],
    settings: dict[str, str],
    client: httpx.AsyncClient,
) -> tuple[bool, str]:
    topic = (settings.get("ntfy_topic") or "").strip()
    if not topic:
        return False, "not_configured"
    server = (settings.get("ntfy_server") or "https://ntfy.sh").rstrip("/")
    sev = cluster["severity"]
    cat = CATEGORY_LABELS.get(cluster["category"], cluster["category"])
    ver = VERIFICATION_LABELS.get(cluster["verification"], cluster["verification"])
    reasons = " · ".join(cluster.get("reasons", [])[:2])
    body = (
        f"[{cat} | Score {cluster['score']}/100 | {ver} · {cluster['source_count']} src]\n"
        f"{reasons}\n"
        f"Source: {cluster['canonical_url']}"
    )
    click_url = cluster.get("canonical_url") or _format_summary_link(settings.get("public_base_url", ""), cluster["id"])
    # If user configured a public SignalPulse URL (not localhost), open the summary drawer on tap
    pub = (settings.get("public_base_url") or "").strip()
    if pub and "localhost" not in pub and "127.0.0.1" not in pub:
        click_url = _format_summary_link(pub, cluster["id"])

    prio_map = {"red": 5, "yellow": 3, "green": 2}
    tags_map = {
        "red": ["rotating_light", "red_circle"],
        "yellow": ["warning", "yellow_circle"],
        "green": ["information_source", "green_circle"],
    }
    payload = {
        "topic": topic,
        "title": f"{SEVERITY_EMOJI[sev]} {SEVERITY_LABEL[sev]}: {cluster['title'][:120]}",
        "message": body,
        "priority": prio_map.get(sev, 3),
        "tags": tags_map.get(sev, ["information_source"]),
        "click": click_url,
    }
    try:
        r = await client.post(server, json=payload, timeout=10.0)
        if r.status_code < 300:
            return True, f"HTTP {r.status_code}"
        return False, f"HTTP {r.status_code}: {r.text[:120]}"
    except Exception as e:
        return False, str(e)[:150]


async def send_discord(
    cluster: dict[str, Any],
    settings: dict[str, str],
    client: httpx.AsyncClient,
) -> tuple[bool, str]:
    webhook = (settings.get("discord_webhook_url") or "").strip()
    if not webhook:
        return False, "not_configured"
    sev = cluster["severity"]
    cat = CATEGORY_LABELS.get(cluster["category"], cluster["category"])
    ver = VERIFICATION_LABELS.get(cluster["verification"], cluster["verification"])
    click_url = _format_summary_link(settings.get("public_base_url", ""), cluster["id"])
    sources_md = "\n".join(
        f"• [{s['source_name']}]({s['url']})" for s in cluster.get("sources", [])[:5]
    ) or cluster["canonical_url"]
    embed = {
        "title": f"{SEVERITY_EMOJI[sev]} {cluster['title'][:220]}",
        "url": click_url,
        "color": DISCORD_COLORS[sev],
        "description": (
            f"**{SEVERITY_LABEL[sev]}** · Score **{cluster['score']}/100** · {cat}\n"
            f"Verification: *{ver}* ({cluster['source_count']} source(s))\n\n"
            f"**Why flagged:** " + (" · ".join(cluster.get("reasons", [])[:3]) or "Monitored feed")
            + f"\n\n**Sources:**\n{sources_md}"
        ),
        "footer": {"text": "SignalPulse Sentinel Agent · Click title for full summary"},
    }
    try:
        r = await client.post(webhook, json={"embeds": [embed]}, timeout=10.0)
        if r.status_code < 300:
            return True, f"HTTP {r.status_code}"
        return False, f"HTTP {r.status_code}: {r.text[:120]}"
    except Exception as e:
        return False, str(e)[:150]


async def send_telegram(
    cluster: dict[str, Any],
    settings: dict[str, str],
    client: httpx.AsyncClient,
) -> tuple[bool, str]:
    token = (settings.get("telegram_bot_token") or "").strip()
    chat_id = (settings.get("telegram_chat_id") or "").strip()
    if not token or not chat_id:
        return False, "not_configured"
    sev = cluster["severity"]
    cat = CATEGORY_LABELS.get(cluster["category"], cluster["category"])
    ver = VERIFICATION_LABELS.get(cluster["verification"], cluster["verification"])
    reasons = " · ".join(cluster.get("reasons", [])[:3])
    text = (
        f"{SEVERITY_EMOJI[sev]} <b>{SEVERITY_LABEL[sev]} · {cluster['score']}/100</b> ({cat})\n\n"
        f"<b>{_escape_html(cluster['title'])}</b>\n\n"
        f"Status: {_escape_html(ver)} ({cluster['source_count']} source(s))\n"
        f"Signal: {_escape_html(reasons)}"
    )
    reply_markup = {
        "inline_keyboard": [
            [
                {"text": "Summarize & Sources", "callback_data": f"sum:{cluster['id']}"},
                {"text": "Open Original", "url": cluster["canonical_url"]},
            ]
        ]
    }
    api_url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        r = await client.post(
            api_url,
            json={
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
                "reply_markup": reply_markup,
            },
            timeout=10.0,
        )
        if r.status_code < 300:
            return True, "sent"
        return False, f"HTTP {r.status_code}: {r.text[:120]}"
    except Exception as e:
        return False, str(e)[:150]


def _escape_html(text: str) -> str:
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


async def dispatch_cluster_alerts(
    db: Database,
    cluster: dict[str, Any],
    is_upgrade: bool = False,
) -> None:
    """Broadcasts live SSE event to web UI and sends external push if above threshold."""
    await event_bus.publish(
        "cluster_upgrade" if is_upgrade else "cluster_new",
        cluster,
    )

    settings = db.get_settings()
    min_sev = settings.get("push_min_severity", "yellow")
    if SEVERITY_ORDER.get(cluster["severity"], 1) < SEVERITY_ORDER.get(min_sev, 2):
        return

    # Skip duplicate push at the same severity level
    prev_notified = cluster.get("notified_severity")
    if prev_notified and SEVERITY_ORDER.get(cluster["severity"], 0) <= SEVERITY_ORDER.get(prev_notified, 0):
        return

    async with httpx.AsyncClient() as client:
        channels = [
            ("ntfy", send_ntfy),
            ("discord", send_discord),
            ("telegram", send_telegram),
        ]
        for ch_name, fn in channels:
            ok, detail = await fn(cluster, settings, client)
            if detail == "not_configured":
                continue
            db.mark_notified(
                cluster["id"],
                cluster["severity"],
                ch_name,
                "sent" if ok else "failed",
                detail,
            )


async def send_test_alert(db: Database, channel: str) -> dict[str, Any]:
    """Sends a sample Red alert to verify the configured push channel."""
    settings = db.get_settings()
    sample = {
        "id": "test-alert",
        "title": "Test Alert — SignalPulse Sentinel is online and connected",
        "canonical_url": "https://github.com/advisories",
        "category": "cyber",
        "severity": "red",
        "score": 88,
        "verification": "corroborated",
        "source_count": 3,
        "reasons": ["Channel verification test", "Green/Yellow/Red triage active"],
        "sources": [
            {"source_name": "SignalPulse Test", "url": "https://example.com"},
        ],
    }
    async with httpx.AsyncClient() as client:
        if channel == "ntfy":
            ok, detail = await send_ntfy(sample, settings, client)
        elif channel == "discord":
            ok, detail = await send_discord(sample, settings, client)
        elif channel == "telegram":
            ok, detail = await send_telegram(sample, settings, client)
        elif channel == "web":
            await event_bus.publish("cluster_new", {**sample, "is_test": True})
            ok, detail = True, "broadcast_to_open_dashboards"
        else:
            return {"ok": False, "detail": f"Unknown channel: {channel}"}
    return {"ok": ok, "channel": channel, "detail": detail}
