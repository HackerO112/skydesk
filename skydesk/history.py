"""Persistent local run history for SkyDesk (no network, no telemetry)."""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import STATE_DIR

HISTORY_PATH = STATE_DIR / "history.json"
MAX_ENTRIES = 20
VALID_STATUSES = ("done", "stopped", "error")
MAX_GOAL_CHARS = 500


@dataclass(frozen=True)
class HistoryEntry:
    goal: str
    status: str
    steps: int
    started_at: float
    finished_at: float


def _coerce_entry(item: object) -> HistoryEntry | None:
    if not isinstance(item, dict):
        return None
    goal = str(item.get("goal") or "").strip()
    if not goal:
        return None
    status = item.get("status")
    if status not in VALID_STATUSES:
        status = "stopped"
    try:
        steps = max(0, int(item.get("steps") or 0))
        started_at = max(0.0, float(item.get("started_at") or 0.0))
        finished_at = max(0.0, float(item.get("finished_at") or started_at))
    except (TypeError, ValueError):
        return None
    return HistoryEntry(goal[:MAX_GOAL_CHARS], status, steps, started_at, finished_at)


def load_history(path: Path = HISTORY_PATH) -> list[HistoryEntry]:
    """Return saved runs, newest first. Missing or corrupt files yield an empty list."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    entries = [e for e in (_coerce_entry(item) for item in raw) if e is not None]
    entries.sort(key=lambda e: e.finished_at, reverse=True)
    return entries[:MAX_ENTRIES]


def save_history(entries: list[HistoryEntry], path: Path = HISTORY_PATH) -> None:
    """Write history atomically with owner-only permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    payload = [asdict(e) for e in entries[:MAX_ENTRIES]]
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def record_run(
    goal: str,
    status: str,
    steps: int,
    started_at: float | None = None,
    finished_at: float | None = None,
    path: Path = HISTORY_PATH,
) -> list[HistoryEntry]:
    """Store one finished run, replacing older entries for the same goal."""
    clean = (goal or "").strip()[:MAX_GOAL_CHARS]
    if not clean:
        return load_history(path)
    now = time.time()
    entry = HistoryEntry(
        goal=clean,
        status=status if status in VALID_STATUSES else "stopped",
        steps=max(0, int(steps)),
        started_at=started_at if started_at is not None else now,
        finished_at=finished_at if finished_at is not None else now,
    )
    entries = [entry]
    entries.extend(e for e in load_history(path) if e.goal != entry.goal)
    entries = entries[:MAX_ENTRIES]
    save_history(entries, path)
    return entries


def format_age(timestamp: float, now: float | None = None) -> str:
    """Compact relative age such as 'just now', '5m ago', '2h ago' or '3d ago'."""
    current = time.time() if now is None else now
    delta = max(0.0, current - timestamp)
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)}m ago"
    if delta < 86400:
        return f"{int(delta // 3600)}h ago"
    return f"{int(delta // 86400)}d ago"
