from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import DATA_DIR, DB_PATH, DEFAULT_SETTINGS, DEFAULT_SOURCES, SEVERITY_ORDER


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: Path | str = DB_PATH) -> None:
        self.path = Path(path)
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._init_schema()
        self._seed_defaults()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sources (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    url TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    category TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    authority INTEGER NOT NULL DEFAULT 7,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    last_polled_at TEXT,
                    last_success_at TEXT,
                    last_error TEXT,
                    items_fetched INTEGER NOT NULL DEFAULT 0,
                    is_custom INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS clusters (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    canonical_url TEXT NOT NULL,
                    category TEXT NOT NULL,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    severity TEXT NOT NULL,          -- green | yellow | red
                    score INTEGER NOT NULL,            -- 0..100
                    reasons_json TEXT NOT NULL DEFAULT '[]',
                    source_count INTEGER NOT NULL DEFAULT 1,
                    verification TEXT NOT NULL,        -- unverified | single_official | corroborated
                    triage_mode TEXT NOT NULL DEFAULT 'heuristic',
                    summary TEXT,
                    summary_bullets_json TEXT,
                    summary_mode TEXT,
                    summary_updated_at TEXT,
                    first_seen_at TEXT NOT NULL,
                    last_updated_at TEXT NOT NULL,
                    published_at TEXT,
                    is_read INTEGER NOT NULL DEFAULT 0,
                    feedback INTEGER NOT NULL DEFAULT 0, -- -1, 0, 1
                    notified_severity TEXT,
                    tokens_json TEXT NOT NULL DEFAULT '[]'
                );

                CREATE TABLE IF NOT EXISTS articles (
                    id TEXT PRIMARY KEY,
                    cluster_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    source_authority INTEGER NOT NULL DEFAULT 7,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    excerpt TEXT NOT NULL DEFAULT '',
                    full_text TEXT,
                    published_at TEXT,
                    fetched_at TEXT NOT NULL,
                    UNIQUE(url),
                    FOREIGN KEY(cluster_id) REFERENCES clusters(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cluster_id TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT,
                    sent_at TEXT NOT NULL,
                    FOREIGN KEY(cluster_id) REFERENCES clusters(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_clusters_score ON clusters(score DESC, last_updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_clusters_severity ON clusters(severity, last_updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_clusters_updated ON clusters(last_updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_articles_cluster ON articles(cluster_id);
                """
            )
            self._conn.commit()

    def _seed_defaults(self) -> None:
        with self._lock:
            for src in DEFAULT_SOURCES:
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO sources
                    (id, name, url, kind, category, tier, authority, enabled, tags_json, is_custom)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (
                        src.id,
                        src.name,
                        src.url,
                        src.kind,
                        src.category,
                        src.tier,
                        src.authority,
                        1 if src.enabled else 0,
                        json.dumps(list(src.tags)),
                    ),
                )
            for key, val in DEFAULT_SETTINGS.items():
                self._conn.execute(
                    "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                    (key, str(val)),
                )
            self._conn.commit()

    # ---------- Settings ----------
    def get_settings(self) -> dict[str, str]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM settings").fetchall()
            return {r["key"]: r["value"] for r in rows}

    def get_setting(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def update_settings(self, updates: dict[str, str]) -> dict[str, str]:
        with self._lock:
            for k, v in updates.items():
                self._conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (k, str(v)),
                )
            self._conn.commit()
        return self.get_settings()

    # ---------- Sources ----------
    def list_sources(self, tier: str | None = None, enabled_only: bool = False) -> list[dict[str, Any]]:
        query = "SELECT * FROM sources WHERE 1=1"
        params: list[Any] = []
        if tier:
            query += " AND tier = ?"
            params.append(tier)
        if enabled_only:
            query += " AND enabled = 1"
        query += " ORDER BY tier ASC, authority DESC, name ASC"
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
            return [self._row_to_source(r) for r in rows]

    def _row_to_source(self, r: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": r["id"],
            "name": r["name"],
            "url": r["url"],
            "kind": r["kind"],
            "category": r["category"],
            "tier": r["tier"],
            "authority": r["authority"],
            "enabled": bool(r["enabled"]),
            "tags": json.loads(r["tags_json"] or "[]"),
            "last_polled_at": r["last_polled_at"],
            "last_success_at": r["last_success_at"],
            "last_error": r["last_error"],
            "items_fetched": r["items_fetched"],
            "is_custom": bool(r["is_custom"]),
        }

    def add_source(
        self,
        source_id: str,
        name: str,
        url: str,
        kind: str,
        category: str,
        tier: str = "medium",
        authority: int = 7,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO sources (id, name, url, kind, category, tier, authority, enabled, tags_json, is_custom)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, 1)
                """,
                (source_id, name, url, kind, category, tier, authority, json.dumps(tags or [])),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
            return self._row_to_source(row)

    def toggle_source(self, source_id: str, enabled: bool) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE sources SET enabled = ? WHERE id = ?", (1 if enabled else 0, source_id)
            )
            self._conn.commit()
            return cur.rowcount > 0

    def delete_source(self, source_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM sources WHERE id = ? AND is_custom = 1", (source_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def mark_source_status(self, source_id: str, fetched: int, error: str | None = None) -> None:
        now = utc_now_iso()
        with self._lock:
            if error:
                self._conn.execute(
                    "UPDATE sources SET last_polled_at = ?, last_error = ? WHERE id = ?",
                    (now, error[:300], source_id),
                )
            else:
                self._conn.execute(
                    """
                    UPDATE sources
                    SET last_polled_at = ?, last_success_at = ?, last_error = NULL,
                        items_fetched = items_fetched + ?
                    WHERE id = ?
                    """,
                    (now, now, fetched, source_id),
                )
            self._conn.commit()

    # ---------- Articles & Clusters ----------
    def article_url_exists(self, url: str) -> bool:
        with self._lock:
            row = self._conn.execute("SELECT 1 FROM articles WHERE url = ?", (url,)).fetchone()
            return row is not None

    def get_recent_clusters_for_matching(self, limit: int = 350) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, title, canonical_url, category, severity, score, tokens_json,
                       source_count, first_seen_at, last_updated_at
                FROM clusters
                ORDER BY last_updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            out = []
            for r in rows:
                out.append(
                    {
                        "id": r["id"],
                        "title": r["title"],
                        "canonical_url": r["canonical_url"],
                        "category": r["category"],
                        "severity": r["severity"],
                        "score": r["score"],
                        "tokens": set(json.loads(r["tokens_json"] or "[]")),
                        "source_count": r["source_count"],
                        "first_seen_at": r["first_seen_at"],
                        "last_updated_at": r["last_updated_at"],
                    }
                )
            return out

    def create_cluster_and_article(
        self,
        cluster: dict[str, Any],
        article: dict[str, Any],
    ) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO clusters (
                    id, title, canonical_url, category, tags_json, severity, score,
                    reasons_json, source_count, verification, triage_mode,
                    first_seen_at, last_updated_at, published_at, tokens_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cluster["id"],
                    cluster["title"],
                    cluster["canonical_url"],
                    cluster["category"],
                    json.dumps(cluster.get("tags", [])),
                    cluster["severity"],
                    int(cluster["score"]),
                    json.dumps(cluster.get("reasons", [])),
                    1,
                    cluster["verification"],
                    cluster.get("triage_mode", "heuristic"),
                    cluster["first_seen_at"],
                    cluster["last_updated_at"],
                    cluster.get("published_at"),
                    json.dumps(sorted(cluster.get("tokens", []))),
                ),
            )
            self._conn.execute(
                """
                INSERT INTO articles (
                    id, cluster_id, source_id, source_name, source_authority,
                    title, url, excerpt, published_at, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    article["id"],
                    cluster["id"],
                    article["source_id"],
                    article["source_name"],
                    article["source_authority"],
                    article["title"],
                    article["url"],
                    article.get("excerpt", ""),
                    article.get("published_at"),
                    article["fetched_at"],
                ),
            )
            self._conn.commit()
        return self.get_cluster(cluster["id"])  # type: ignore[return-value]

    def attach_article_to_cluster(
        self,
        cluster_id: str,
        article: dict[str, Any],
        new_severity: str,
        new_score: int,
        new_reasons: list[str],
        verification: str,
        merged_tokens: set[str],
        merged_tags: list[str],
    ) -> tuple[dict[str, Any], bool]:
        """Returns (updated_cluster, upgraded_severity_bool)."""
        now = utc_now_iso()
        with self._lock:
            existing = self._conn.execute(
                "SELECT severity, score FROM clusters WHERE id = ?", (cluster_id,)
            ).fetchone()
            if not existing:
                raise KeyError(cluster_id)
            old_rank = SEVERITY_ORDER.get(existing["severity"], 1)
            new_rank = SEVERITY_ORDER.get(new_severity, 1)
            upgraded = new_rank > old_rank

            self._conn.execute(
                """
                INSERT INTO articles (
                    id, cluster_id, source_id, source_name, source_authority,
                    title, url, excerpt, published_at, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    article["id"],
                    cluster_id,
                    article["source_id"],
                    article["source_name"],
                    article["source_authority"],
                    article["title"],
                    article["url"],
                    article.get("excerpt", ""),
                    article.get("published_at"),
                    article["fetched_at"],
                ),
            )
            source_count = self._conn.execute(
                "SELECT COUNT(DISTINCT source_id) AS cnt FROM articles WHERE cluster_id = ?",
                (cluster_id,),
            ).fetchone()["cnt"]

            self._conn.execute(
                """
                UPDATE clusters
                SET source_count = ?,
                    severity = ?,
                    score = ?,
                    reasons_json = ?,
                    verification = ?,
                    tags_json = ?,
                    tokens_json = ?,
                    last_updated_at = ?
                WHERE id = ?
                """,
                (
                    source_count,
                    new_severity,
                    int(new_score),
                    json.dumps(new_reasons),
                    verification,
                    json.dumps(merged_tags),
                    json.dumps(sorted(merged_tokens)),
                    now,
                    cluster_id,
                ),
            )
            self._conn.commit()
        return self.get_cluster(cluster_id), upgraded  # type: ignore[return-value]

    def get_cluster_articles(self, cluster_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM articles
                WHERE cluster_id = ?
                ORDER BY source_authority DESC, fetched_at ASC
                """,
                (cluster_id,),
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "cluster_id": r["cluster_id"],
                    "source_id": r["source_id"],
                    "source_name": r["source_name"],
                    "source_authority": r["source_authority"],
                    "title": r["title"],
                    "url": r["url"],
                    "excerpt": r["excerpt"],
                    "full_text": r["full_text"],
                    "published_at": r["published_at"],
                    "fetched_at": r["fetched_at"],
                }
                for r in rows
            ]

    def save_article_full_text(self, article_id: str, full_text: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE articles SET full_text = ? WHERE id = ?",
                (full_text[:15000], article_id),
            )
            self._conn.commit()

    def save_cluster_summary(
        self, cluster_id: str, summary: str, bullets: list[str], mode: str
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                UPDATE clusters
                SET summary = ?, summary_bullets_json = ?, summary_mode = ?, summary_updated_at = ?
                WHERE id = ?
                """,
                (summary, json.dumps(bullets), mode, now, cluster_id),
            )
            self._conn.commit()
        return self.get_cluster(cluster_id)  # type: ignore[return-value]

    def mark_cluster_read(self, cluster_id: str, is_read: bool = True) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE clusters SET is_read = ? WHERE id = ?", (1 if is_read else 0, cluster_id)
            )
            self._conn.commit()

    def mark_all_read(self) -> int:
        with self._lock:
            cur = self._conn.execute("UPDATE clusters SET is_read = 1 WHERE is_read = 0")
            self._conn.commit()
            return cur.rowcount

    def set_cluster_feedback(self, cluster_id: str, feedback: int) -> dict[str, Any] | None:
        val = max(-1, min(1, int(feedback)))
        with self._lock:
            self._conn.execute("UPDATE clusters SET feedback = ? WHERE id = ?", (val, cluster_id))
            self._conn.commit()
        return self.get_cluster(cluster_id)

    def mark_notified(self, cluster_id: str, severity: str, channel: str, status: str, detail: str = "") -> None:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO notifications (cluster_id, channel, severity, status, detail, sent_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (cluster_id, channel, severity, status, detail[:300], now),
            )
            if status == "sent":
                row = self._conn.execute(
                    "SELECT notified_severity FROM clusters WHERE id = ?", (cluster_id,)
                ).fetchone()
                prev = row["notified_severity"] if row else None
                if not prev or SEVERITY_ORDER.get(severity, 0) > SEVERITY_ORDER.get(prev, 0):
                    self._conn.execute(
                        "UPDATE clusters SET notified_severity = ? WHERE id = ?",
                        (severity, cluster_id),
                    )
            self._conn.commit()

    def _row_to_cluster(self, r: sqlite3.Row, include_articles: bool = True) -> dict[str, Any]:
        articles = self.get_cluster_articles(r["id"]) if include_articles else []
        return {
            "id": r["id"],
            "title": r["title"],
            "canonical_url": r["canonical_url"],
            "category": r["category"],
            "tags": json.loads(r["tags_json"] or "[]"),
            "severity": r["severity"],
            "score": r["score"],
            "reasons": json.loads(r["reasons_json"] or "[]"),
            "source_count": r["source_count"],
            "verification": r["verification"],
            "triage_mode": r["triage_mode"],
            "summary": r["summary"],
            "summary_bullets": json.loads(r["summary_bullets_json"]) if r["summary_bullets_json"] else [],
            "summary_mode": r["summary_mode"],
            "summary_updated_at": r["summary_updated_at"],
            "first_seen_at": r["first_seen_at"],
            "last_updated_at": r["last_updated_at"],
            "published_at": r["published_at"],
            "is_read": bool(r["is_read"]),
            "feedback": r["feedback"],
            "notified_severity": r["notified_severity"],
            "sources": [
                {
                    "id": a["id"],
                    "source_id": a["source_id"],
                    "source_name": a["source_name"],
                    "source_authority": a["source_authority"],
                    "title": a["title"],
                    "url": a["url"],
                    "excerpt": a["excerpt"],
                    "published_at": a["published_at"],
                }
                for a in articles
            ],
        }

    def get_cluster(self, cluster_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM clusters WHERE id = ?", (cluster_id,)).fetchone()
            return self._row_to_cluster(row) if row else None

    def list_clusters(
        self,
        severity: str | None = None,
        category: str | None = None,
        search: str | None = None,
        unread_only: bool = False,
        corroborated_only: bool = False,
        sort: str = "latest",
        limit: int = 80,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM clusters WHERE 1=1"
        params: list[Any] = []
        if severity in ("green", "yellow", "red"):
            query += " AND severity = ?"
            params.append(severity)
        if category and category != "all":
            query += " AND category = ?"
            params.append(category)
        if unread_only:
            query += " AND is_read = 0"
        if corroborated_only:
            query += " AND source_count >= 2"
        if search:
            like = f"%{search.strip()}%"
            query += " AND (title LIKE ? OR tags_json LIKE ? OR summary LIKE ?)"
            params.extend([like, like, like])

        if sort == "score":
            query += " ORDER BY score DESC, COALESCE(published_at, first_seen_at) DESC"
        elif sort == "sources":
            query += " ORDER BY source_count DESC, score DESC, COALESCE(published_at, first_seen_at) DESC"
        else:
            query += " ORDER BY COALESCE(published_at, first_seen_at) DESC, score DESC"

        query += " LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
            return [self._row_to_cluster(r, include_articles=True) for r in rows]

    def get_stats(self) -> dict[str, Any]:
        with self._lock:
            totals = self._conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN severity = 'red' THEN 1 ELSE 0 END) AS red,
                    SUM(CASE WHEN severity = 'yellow' THEN 1 ELSE 0 END) AS yellow,
                    SUM(CASE WHEN severity = 'green' THEN 1 ELSE 0 END) AS green,
                    SUM(CASE WHEN is_read = 0 THEN 1 ELSE 0 END) AS unread,
                    SUM(CASE WHEN source_count >= 2 THEN 1 ELSE 0 END) AS corroborated
                FROM clusters
                """
            ).fetchone()
            articles_cnt = self._conn.execute("SELECT COUNT(*) AS c FROM articles").fetchone()["c"]
            sources_rows = self._conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN enabled = 1 THEN 1 ELSE 0 END) AS enabled,
                    SUM(CASE WHEN enabled = 1 AND last_error IS NULL AND last_success_at IS NOT NULL THEN 1 ELSE 0 END) AS healthy
                FROM sources
                """
            ).fetchone()
            cat_rows = self._conn.execute(
                "SELECT category, COUNT(*) AS c FROM clusters GROUP BY category ORDER BY c DESC"
            ).fetchall()
            notif_cnt = self._conn.execute(
                "SELECT COUNT(*) AS c FROM notifications WHERE status = 'sent'"
            ).fetchone()["c"]
            return {
                "total_clusters": totals["total"] or 0,
                "red": totals["red"] or 0,
                "yellow": totals["yellow"] or 0,
                "green": totals["green"] or 0,
                "unread": totals["unread"] or 0,
                "corroborated": totals["corroborated"] or 0,
                "total_articles": articles_cnt or 0,
                "sources_total": sources_rows["total"] or 0,
                "sources_enabled": sources_rows["enabled"] or 0,
                "sources_healthy": sources_rows["healthy"] or 0,
                "notifications_sent": notif_cnt or 0,
                "categories": {r["category"]: r["c"] for r in cat_rows},
            }

    def list_notifications(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT n.*, c.title AS cluster_title
                FROM notifications n
                JOIN clusters c ON c.id = n.cluster_id
                ORDER BY n.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
