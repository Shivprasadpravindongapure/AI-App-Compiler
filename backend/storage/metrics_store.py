"""
storage/metrics_store.py — SQLite-backed metrics persistence (v2).

Schema
──────
compilations(
    id, request_id, prompt_snippet, status,
    latency_ms, validation_errors_count,
    repair_attempts, repair_success,
    failure_types, created_at
)

Public API
──────────
    init_db()             → None
    save_metric(...)      → None
    get_summary_metrics() → dict
    get_recent_metrics(n) → list[dict]
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime, timezone
from typing import Any

import aiosqlite

from config import DATABASE_URL

logger = logging.getLogger(__name__)

# Strip the sqlite:/// / sqlite:// prefix so aiosqlite gets a plain file path
_DB_PATH: str = (
    DATABASE_URL
    .replace("sqlite:///", "")
    .replace("sqlite://", "")
    .strip()
)

# ─────────────────────────────────────────────────────────────────────────────
# DDL
# ─────────────────────────────────────────────────────────────────────────────

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS compilations (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id              TEXT,
    prompt_snippet          TEXT,
    status                  TEXT,
    latency_ms              REAL,
    validation_errors_count INTEGER DEFAULT 0,
    repair_attempts         INTEGER DEFAULT 0,
    repair_success          INTEGER DEFAULT 0,
    failure_types           TEXT    DEFAULT '[]',
    created_at              TEXT    NOT NULL
)
"""


# ─────────────────────────────────────────────────────────────────────────────
# Public helpers
# ─────────────────────────────────────────────────────────────────────────────

async def init_db() -> None:
    """Create the compilations table if it does not already exist."""
    async with aiosqlite.connect(_DB_PATH) as db:
        await db.execute(_CREATE_TABLE_SQL)
        await db.commit()
    logger.info("Metrics DB initialised at %s", _DB_PATH)


async def save_metric(
    request_id: str,
    prompt: str,
    status: str,
    latency_ms: float,
    validation_errors_count: int,
    repair_attempts: int,
    repair_success: bool,
    failure_types: list[str],
) -> None:
    """Persist one compilation run to SQLite.

    Parameters
    ----------
    request_id:
        UUID string identifying the HTTP request.
    prompt:
        Original user prompt (truncated to 200 chars for storage).
    status:
        Pipeline outcome: 'success' | 'failed' | 'error'.
    latency_ms:
        Wall-clock time for the full pipeline in milliseconds.
    validation_errors_count:
        Number of validation errors *before* any repair attempt.
    repair_attempts:
        How many repair cycles were run.
    repair_success:
        True if the final config passed validation after repair.
    failure_types:
        List of rule-code strings for each remaining error
        (e.g. ['V1', 'V3']).
    """
    async with aiosqlite.connect(_DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO compilations
              (request_id, prompt_snippet, status, latency_ms,
               validation_errors_count, repair_attempts, repair_success,
               failure_types, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                prompt[:200],
                status,
                round(latency_ms, 3),
                validation_errors_count,
                repair_attempts,
                int(repair_success),
                json.dumps(failure_types),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        await db.commit()
    logger.debug("Metric saved: request_id=%s status=%s latency=%.1fms",
                 request_id, status, latency_ms)


async def get_summary_metrics() -> dict[str, Any]:
    """Return aggregated statistics across all stored compilations.

    Returns
    -------
    dict with keys:
        total_requests, success_count, failed_count, success_rate,
        average_latency_ms, average_repair_attempts,
        most_common_failure_types, status_breakdown
    """
    async with aiosqlite.connect(_DB_PATH) as db:
        db.row_factory = aiosqlite.Row

        # ── Totals ────────────────────────────────────────────────────────────
        async with db.execute("SELECT COUNT(*) AS n FROM compilations") as cur:
            row = await cur.fetchone()
            total: int = row["n"] if row else 0

        if total == 0:
            return {
                "total_requests": 0,
                "success_count": 0,
                "failed_count": 0,
                "success_rate": 0.0,
                "average_latency_ms": 0.0,
                "average_repair_attempts": 0.0,
                "most_common_failure_types": {},
                "status_breakdown": {},
            }

        # ── Aggregate numerics ────────────────────────────────────────────────
        async with db.execute(
            """
            SELECT
                SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END) AS successes,
                AVG(latency_ms)      AS avg_latency,
                AVG(repair_attempts) AS avg_repairs
            FROM compilations
            """
        ) as cur:
            agg = await cur.fetchone()

        success_count: int = int(agg["successes"] or 0)
        failed_count: int = total - success_count
        avg_latency: float = round(float(agg["avg_latency"] or 0.0), 2)
        avg_repairs: float = round(float(agg["avg_repairs"] or 0.0), 3)

        # ── Status breakdown ──────────────────────────────────────────────────
        status_breakdown: dict[str, int] = {}
        async with db.execute(
            "SELECT status, COUNT(*) AS cnt FROM compilations GROUP BY status"
        ) as cur:
            async for row in cur:
                status_breakdown[row["status"]] = row["cnt"]

        # ── Failure type frequencies ──────────────────────────────────────────
        counter: Counter[str] = Counter()
        async with db.execute(
            "SELECT failure_types FROM compilations WHERE status != 'success'"
        ) as cur:
            async for row in cur:
                raw = row["failure_types"] or "[]"
                try:
                    types: list[str] = json.loads(raw)
                except (json.JSONDecodeError, ValueError):
                    types = []
                for ft in types:
                    counter[ft] += 1

        return {
            "total_requests": total,
            "success_count": success_count,
            "failed_count": failed_count,
            "success_rate": round(success_count / total * 100, 2),
            "average_latency_ms": avg_latency,
            "average_repair_attempts": avg_repairs,
            "most_common_failure_types": dict(counter.most_common()),
            "status_breakdown": status_breakdown,
        }


async def get_recent_metrics(limit: int = 20) -> list[dict[str, Any]]:
    """Return the *limit* most-recent compilation records.

    Each record is a plain dict; `failure_types` is decoded from JSON.
    """
    async with aiosqlite.connect(_DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM compilations ORDER BY id DESC LIMIT ?",
            (limit,),
        ) as cur:
            rows = await cur.fetchall()

    records: list[dict[str, Any]] = []
    for row in rows:
        rec = dict(row)
        # Decode stored JSON list back to a Python list
        try:
            rec["failure_types"] = json.loads(rec.get("failure_types") or "[]")
        except (json.JSONDecodeError, ValueError):
            rec["failure_types"] = []
        records.append(rec)

    return records
