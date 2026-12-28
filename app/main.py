from __future__ import annotations

import asyncio
import json
import os
import re
from contextlib import asynccontextmanager
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import CATEGORY_LABELS, STATIC_DIR, TIER_INTERVALS
from .db import Database
from .notifiers import event_bus, send_test_alert
from .scheduler import SentinelScheduler
from .summarizer import summarize_cluster
from .triage import active_llm_provider

load_dotenv()

db = Database()
scheduler = SentinelScheduler(db)


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler.start()
    try:
        yield
    finally:
        await scheduler.stop()
        db.close()


app = FastAPI(
    title="SignalPulse Sentinel Agent",
    description="Real-time AI, Cybersecurity, Robotics & Quantum News Sentinel with Green/Yellow/Red triage.",
    version="1.0.0",
    lifespan=lifespan,
)

STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class FeedbackBody(BaseModel):
    feedback: int = Field(..., ge=-1, le=1)


class ReadBody(BaseModel):
    is_read: bool = True


class SettingsUpdateBody(BaseModel):
    push_min_severity: str | None = None
    ntfy_server: str | None = None
    ntfy_topic: str | None = None
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    discord_webhook_url: str | None = None
    public_base_url: str | None = None
    browser_notify_min: str | None = None
    llm_provider: str | None = None


class SourceCreateBody(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    url: str = Field(..., min_length=8, max_length=500)
    kind: str = "rss"  # rss | youtube_rss
    category: str = "tech"
    tier: str = "medium"
    authority: int = Field(7, ge=1, le=10)


class SourceToggleBody(BaseModel):
    enabled: bool


class TestNotifyBody(BaseModel):
    channel: str  # web | ntfy | discord | telegram


@app.get("/")
async def index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "is_polling": scheduler.is_polling,
        "last_run_at": scheduler.last_run_at,
        "last_run_summary": scheduler.last_run_summary,
        "llm_active": active_llm_provider(db.get_setting("llm_provider", "auto")),
        "tier_intervals_sec": TIER_INTERVALS,
    }


@app.get("/api/stats")
async def stats():
    s = db.get_stats()
    s["is_polling"] = scheduler.is_polling
    s["last_run_at"] = scheduler.last_run_at
    s["llm_active"] = active_llm_provider(db.get_setting("llm_provider", "auto"))
    s["category_labels"] = CATEGORY_LABELS
    return s


@app.get("/api/clusters")
async def list_clusters(
    severity: str | None = Query(None),
    category: str | None = Query(None),
    search: str | None = Query(None),
    unread_only: bool = Query(False),
    corroborated_only: bool = Query(False),
    sort: str = Query("latest"),
    limit: int = Query(80, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    items = db.list_clusters(
        severity=severity,
        category=category,
        search=search,
        unread_only=unread_only,
        corroborated_only=corroborated_only,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return {"items": items, "count": len(items)}


@app.get("/api/clusters/{cluster_id}")
async def get_cluster(cluster_id: str):
    c = db.get_cluster(cluster_id)
    if not c:
        raise HTTPException(status_code=404, detail="Story cluster not found")
    return c


@app.post("/api/clusters/{cluster_id}/summarize")
async def summarize(cluster_id: str, force: bool = Query(False)):
    cluster = await summarize_cluster(db, cluster_id, force=force)
    if not cluster:
        raise HTTPException(status_code=404, detail="Story cluster not found")
    db.mark_cluster_read(cluster_id, True)
    cluster["is_read"] = True
    await event_bus.publish("stats_update", db.get_stats())
    return cluster


@app.post("/api/clusters/{cluster_id}/read")
async def set_read(cluster_id: str, body: ReadBody):
    if not db.get_cluster(cluster_id):
        raise HTTPException(status_code=404, detail="Story cluster not found")
    db.mark_cluster_read(cluster_id, body.is_read)
    await event_bus.publish("stats_update", db.get_stats())
    return {"ok": True, "is_read": body.is_read}


@app.post("/api/clusters/read-all")
async def read_all():
    updated = db.mark_all_read()
    await event_bus.publish("stats_update", db.get_stats())
    return {"ok": True, "updated": updated}


@app.post("/api/clusters/{cluster_id}/feedback")
async def set_feedback(cluster_id: str, body: FeedbackBody):
    updated = db.set_cluster_feedback(cluster_id, body.feedback)
    if not updated:
        raise HTTPException(status_code=404, detail="Story cluster not found")
    return updated


@app.post("/api/poll")
async def trigger_poll(tier: str = Query("all")):
    if tier in ("fast", "medium", "slow"):
        res = await scheduler.poll_tier(tier, notify_new=True)
    else:
        res = await scheduler.poll_all(notify_new=True)
    return {"ok": True, "result": res, "stats": db.get_stats()}


@app.get("/api/sources")
async def list_sources():
    return {"items": db.list_sources()}


@app.post("/api/sources")
async def add_source(body: SourceCreateBody):
    url = body.url.strip()
    kind = body.kind if body.kind in ("rss", "youtube_rss") else "rss"
    # Convenience: convert raw YouTube channel_id input (UC...) into Atom RSS URL automatically
    if re.fullmatch(r"UC[A-Za-z0-9_-]{20,}", url):
        url = f"https://www.youtube.com/feeds/videos.xml?channel_id={url}"
        kind = "youtube_rss"
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Source URL must start with http:// or https://, or be a YouTube Channel ID (UC...)")
    tier = body.tier if body.tier in ("fast", "medium", "slow") else "medium"
    cat = body.category if body.category in CATEGORY_LABELS else "tech"
    slug = re.sub(r"[^a-z0-9]+", "_", body.name.lower()).strip("_")[:32]
    source_id = f"custom_{slug}_{os.urandom(2).hex()}"
    src = db.add_source(source_id, body.name.strip(), url, kind, cat, tier, body.authority, [cat])
    return {"ok": True, "source": src}


@app.patch("/api/sources/{source_id}")
async def toggle_source(source_id: str, body: SourceToggleBody):
    if not db.toggle_source(source_id, body.enabled):
        raise HTTPException(status_code=404, detail="Source not found")
    return {"ok": True}


@app.delete("/api/sources/{source_id}")
async def delete_source(source_id: str):
    if not db.delete_source(source_id):
        raise HTTPException(status_code=404, detail="Custom source not found")
    return {"ok": True}


def _mask_settings(raw: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = dict(raw)
    tok = raw.get("telegram_bot_token", "")
    out["telegram_bot_token_set"] = bool(tok)
    out["telegram_bot_token"] = f"••••{tok[-4:]}" if len(tok) > 6 else ("••••" if tok else "")
    hook = raw.get("discord_webhook_url", "")
    out["discord_webhook_url_set"] = bool(hook)
    out["discord_webhook_url"] = f"••••{hook[-8:]}" if len(hook) > 12 else ("••••" if hook else "")
    out["llm_keys"] = {
        "gemini": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        "openai": bool(os.getenv("OPENAI_API_KEY", "").strip()),
        "anthropic": bool(os.getenv("ANTHROPIC_API_KEY", "").strip()),
    }
    out["llm_active"] = active_llm_provider(raw.get("llm_provider", "auto"))
    return out


@app.get("/api/settings")
async def get_settings():
    return _mask_settings(db.get_settings())


@app.put("/api/settings")
async def update_settings(body: SettingsUpdateBody):
    updates: dict[str, str] = {}
    for k, v in body.model_dump(exclude_none=True).items():
        # Preserve existing secret if user left masked placeholder untouched
        if k in ("telegram_bot_token", "discord_webhook_url") and v.startswith("••••"):
            continue
        updates[k] = str(v).strip()
    if updates.get("push_min_severity") not in (None, "green", "yellow", "red"):
        raise HTTPException(status_code=400, detail="Invalid push_min_severity")
    if updates.get("browser_notify_min") not in (None, "green", "yellow", "red"):
        raise HTTPException(status_code=400, detail="Invalid browser_notify_min")
    saved = db.update_settings(updates)
    return _mask_settings(saved)


@app.post("/api/notify/test")
async def test_notify(body: TestNotifyBody):
    return await send_test_alert(db, body.channel)


@app.get("/api/notifications")
async def list_notifications(limit: int = Query(30, ge=1, le=100)):
    return {"items": db.list_notifications(limit=limit)}


@app.get("/api/events")
async def sse_events():
    queue = event_bus.subscribe()

    async def gen():
        try:
            yield f"data: {json.dumps({'type': 'connected', 'data': db.get_stats()})}\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield f"data: {json.dumps(event)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            event_bus.unsubscribe(queue)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
