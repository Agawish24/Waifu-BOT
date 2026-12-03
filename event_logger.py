"""Persistent JSONL event logger for the WaifuOverlord worker.

Every decision, action, error and recovery is appended as a single JSON line.
Files are opened in append mode per call so a long-running 24h process can be
killed and restarted without losing the log tail.
"""

import json
import os
import threading
from datetime import datetime, timezone

from config import EVENTS_LOG, SESSION_LOG, STABILITY_LOG, LOGS_DIR


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _ensure_dirs():
    for d in (LOGS_DIR,):
        os.makedirs(d, exist_ok=True)


_lock = threading.Lock()


def log_event(**fields):
    """Append one JSONL event to the events log."""
    _ensure_dirs()
    entry = {"ts": _now_iso()}
    entry.update(fields)
    line = json.dumps(entry, ensure_ascii=False)
    with _lock:
        with open(EVENTS_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def log_session(message):
    """Human-readable session log line."""
    _ensure_dirs()
    line = f"[{_now_iso()}] {message}\n"
    with _lock:
        with open(SESSION_LOG, "a", encoding="utf-8") as f:
            f.write(line)


def log_stability(**fields):
    """Append one JSONL stability-metrics sample."""
    _ensure_dirs()
    entry = {"ts": _now_iso()}
    entry.update(fields)
    line = json.dumps(entry, ensure_ascii=False)
    with _lock:
        with open(STABILITY_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
