from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import datetime, timezone
from typing import Any

import httpx

from .clustering import find_matching_cluster, tokenize
from .config import SEVERITY_ORDER, TIER_INTERVALS
from .db import Database, utc_now_iso
from .fetcher import USER_AGENT, fetch_source
from .notifiers import dispatch_cluster_alerts, event_bus
from .summarizer import summarize_cluster
from .triage import heuristic_triage, triage_story

logger = logging.getLogger("signalpulse.scheduler")


class SentinelScheduler:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._tasks: list[asyncio.Task[Any]] = []
        self._stop_event = asyncio.Event()
        self._poll_lock = asyncio.Lock()
        self.is_polling = False
        self.last_run_at: str | None = None
        self.last_run_summary: dict[str, Any] = {}
        self._tg_offset = 0

    def start(self) -> None:
        self._stop_event.clear()
        self._tasks = [
            asyncio.create_task(self._initial_and_loop("fast", TIER_INTERVALS["fast"])),
            asyncio.create_task(self._delayed_loop("medium", TIER_INTERVALS["medium"], 4)),
            asyncio.create_task(self._delayed_loop("slow", TIER_INTERVALS["slow"], 10)),
            asyncio.create_task(self._telegram_callback_loop()),
        ]

    async def stop(self) -> None:
        self._stop_event.set()
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def _initial_and_loop(self, tier: str, interval: int) -> None:
        await self.poll_tier(tier, notify_new=False)
        await self._wait_and_loop(tier, interval)

    async def _delayed_loop(self, tier: str, interval: int, delay: int) -> None:
        await asyncio.sleep(delay)
        if not self._stop_event.is_set():
            await self.poll_tier(tier, notify_new=False)
        await self._wait_and_loop(tier, interval)

    async def _wait_and_loop(self, tier: str, interval: int) -> None:
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
                return
            except asyncio.TimeoutError:
                await self.poll_tier(tier, notify_new=True)

    async def poll_all(self, notify_new: bool = True) -> dict[str, Any]:
        results = {"new_clusters": 0, "merged": 0, "errors": 0, "fetched": 0, "tiers": {}}
        for tier in ("fast", "medium", "slow"):
            r = await self.poll_tier(tier, notify_new=notify_new)
            results["new_clusters"] += r["new_clusters"]
            results["merged"] += r["merged"]
            results["errors"] += r["errors"]
            results["fetched"] += r["fetched"]
            results["tiers"][tier] = r
        return results

    async def poll_tier(self, tier: str, notify_new: bool = True) -> dict[str, Any]:
        async with self._poll_lock:
            self.is_polling = True
            await event_bus.publish("poll_status", {"is_polling": True, "tier": tier})
            summary = {"tier": tier, "fetched": 0, "new_clusters": 0, "merged": 0, "errors": 0}
            try:
                sources = self.db.list_sources(tier=tier, enabled_only=True)
                llm_pref = self.db.get_setting("llm_provider", "auto")
                recent_clusters = self.db.get_recent_clusters_for_matching(limit=400)

                async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}) as client:
                    sem = asyncio.Semaphore(6)

                    async def _fetch_one(src: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str | None]:
                        async with sem:
                            try:
                                items = await fetch_source(src, client)
                                return src, items, None
                            except Exception as e:
                                return src, [], f"{type(e).__name__}: {e}"

                    fetched_batches = await asyncio.gather(*(_fetch_one(s) for s in sources))

                for src, items, err in fetched_batches:
                    if err:
                        summary["errors"] += 1
                        self.db.mark_source_status(src["id"], 0, error=err)
                        logger.warning("Feed error [%s]: %s", src["id"], err)
                        continue
                    self.db.mark_source_status(src["id"], len(items), error=None)
                    summary["fetched"] += len(items)

                    for art in items:
                        if self.db.article_url_exists(art["url"]):
                            continue
                        matched = find_matching_cluster(art, recent_clusters)
                        if matched:
                            await self._handle_merge(matched, art, notify_new, recent_clusters)
                            summary["merged"] += 1
                        else:
                            await self._handle_new(art, llm_pref, notify_new, recent_clusters)
                            summary["new_clusters"] += 1

                self.last_run_at = utc_now_iso()
                self.last_run_summary = summary
                await event_bus.publish("stats_update", self.db.get_stats())
            finally:
                self.is_polling = False
                await event_bus.publish("poll_status", {"is_polling": False, "tier": tier, "summary": summary})
            return summary

    async def _handle_new(
        self,
        art: dict[str, Any],
        llm_pref: str,
        notify_new: bool,
        recent_clusters: list[dict[str, Any]],
    ) -> None:
        triage = await triage_story(
            title=art["title"],
            excerpt=art.get("excerpt", ""),
            category=art["category"],
            source_authority=art["source_authority"],
            source_count=1,
            extra_tags=art.get("tags", []),
            llm_pref=llm_pref,
        )
        cid = hashlib.sha1(f"{art['url']}:{art['title']}".encode("utf-8")).hexdigest()[:12]
        now_iso = utc_now_iso()
        tokens = tokenize(art["title"])
        cluster_payload = {
            "id": cid,
            "title": art["title"],
            "canonical_url": art["url"],
            "category": triage["category"],
            "tags": sorted(set(art.get("tags", []))),
            "severity": triage["severity"],
            "score": triage["score"],
            "reasons": triage["reasons"],
            "verification": triage["verification"],
            "triage_mode": triage["triage_mode"],
            "first_seen_at": now_iso,
            "last_updated_at": now_iso,
            "published_at": art.get("published_at") or now_iso,
            "tokens": tokens,
        }
        try:
            created = self.db.create_cluster_and_article(cluster_payload, art)
        except Exception:
            # Duplicate race guard
            return
        recent_clusters.insert(
            0,
            {
                "id": cid,
                "title": created["title"],
                "canonical_url": created["canonical_url"],
                "category": created["category"],
                "severity": created["severity"],
                "score": created["score"],
                "tokens": tokens,
                "source_count": 1,
                "first_seen_at": now_iso,
                "last_updated_at": now_iso,
            },
        )
        if notify_new:
            await dispatch_cluster_alerts(self.db, created, is_upgrade=False)

    async def _handle_merge(
        self,
        matched: dict[str, Any],
        art: dict[str, Any],
        notify_new: bool,
        recent_clusters: list[dict[str, Any]],
    ) -> None:
        cluster = self.db.get_cluster(matched["id"])
        if not cluster:
            return
        existing_source_ids = {s["source_id"] for s in cluster.get("sources", [])}
        distinct_count = len(existing_source_ids | {art["source_id"]})
        max_auth = max(
            [art["source_authority"]] + [s["source_authority"] for s in cluster.get("sources", [])]
        )
        merged_tags = sorted(set(cluster.get("tags", [])) | set(art.get("tags", [])))
        merged_tokens = set(matched.get("tokens") or set()) | tokenize(art["title"])

        retriaged = heuristic_triage(
            title=cluster["title"],
            excerpt=art.get("excerpt", ""),
            category=cluster["category"],
            source_authority=max_auth,
            source_count=distinct_count,
            extra_tags=merged_tags,
        )
        # Never downgrade an existing score when merging another source
        new_score = max(cluster["score"], retriaged["score"])
        new_sev = (
            retriaged["severity"]
            if SEVERITY_ORDER[retriaged["severity"]] >= SEVERITY_ORDER[cluster["severity"]]
            else cluster["severity"]
        )
        try:
            updated, upgraded = self.db.attach_article_to_cluster(
                cluster["id"],
                art,
                new_severity=new_sev,
                new_score=new_score,
                new_reasons=retriaged["reasons"],
                verification=retriaged["verification"],
                merged_tokens=merged_tokens,
                merged_tags=merged_tags,
            )
        except Exception:
            return

        matched["tokens"] = merged_tokens
        matched["source_count"] = updated["source_count"]
        matched["severity"] = updated["severity"]
        matched["score"] = updated["score"]
        matched["last_updated_at"] = updated["last_updated_at"]

        if notify_new and (upgraded or updated["source_count"] == 2):
            await dispatch_cluster_alerts(self.db, updated, is_upgrade=True)

    async def _telegram_callback_loop(self) -> None:
        """Handles inline 'Summarize & Sources' button taps when Telegram bot token is configured."""
        while not self._stop_event.is_set():
            token = (self.db.get_setting("telegram_bot_token") or "").strip()
            if not token:
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=15)
                    return
                except asyncio.TimeoutError:
                    continue
            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    r = await client.get(
                        f"https://api.telegram.org/bot{token}/getUpdates",
                        params={"offset": self._tg_offset, "timeout": 15, "allowed_updates": '["callback_query"]'},
                    )
                    if r.status_code != 200:
                        await asyncio.sleep(10)
                        continue
                    data = r.json()
                    for upd in data.get("result", []):
                        self._tg_offset = upd["update_id"] + 1
                        cq = upd.get("callback_query")
                        if not cq:
                            continue
                        cb_data = cq.get("data") or ""
                        if not cb_data.startswith("sum:"):
                            continue
                        cid = cb_data.split(":", 1)[1]
                        await client.post(
                            f"https://api.telegram.org/bot{token}/answerCallbackQuery",
                            json={"callback_query_id": cq["id"], "text": "Generating grounded summary…"},
                        )
                        cluster = await summarize_cluster(self.db, cid)
                        if cluster:
                            chat_id = cq["message"]["chat"]["id"]
                            bullets = "\n".join(f"• {b}" for b in cluster.get("summary_bullets", [])[:5])
                            sources = "\n".join(
                                f"• <a href=\"{s['url']}\">{s['source_name']}</a>"
                                for s in cluster.get("sources", [])[:5]
                            )
                            msg = (
                                f"<b>Summary</b> ({cluster.get('summary_mode')})\n"
                                f"{cluster.get('summary', '')}\n\n"
                                f"<b>Key Points</b>\n{bullets}\n\n"
                                f"<b>Sources</b>\n{sources}"
                            )
                            await client.post(
                                f"https://api.telegram.org/bot{token}/sendMessage",
                                json={
                                    "chat_id": chat_id,
                                    "text": msg,
                                    "parse_mode": "HTML",
                                    "disable_web_page_preview": True,
                                },
                            )
            except asyncio.CancelledError:
                return
            except Exception:
                await asyncio.sleep(10)
