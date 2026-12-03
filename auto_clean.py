"""Auto-clean module — removes old screenshots, logs, and cache files.

Configurable via config.AUTO_CLEAN_SETTINGS. Runs periodically in the bot loop
to keep disk usage bounded. Only removes files older than AUTO_CLEAN_MAX_AGE_DAYS.

Cleanup targets:
  - screenshots/  and screenshots_android/  (PNG files older than max age)
  - logs/         and logs_android/         (*.jsonl, *.log files older than max age)
  - state/        (worker_state.json files older than max age)
"""

import os
import time
from datetime import datetime, timezone, timedelta
from typing import Optional

import config


def _is_within_git_repo(path: str) -> bool:
    """Return True if path is inside a .git directory (never delete git internals)."""
    return "/.git/" in path.replace("\\", "/") or path.endswith("/.git")


def _should_delete(path: str, max_age_seconds: float) -> bool:
    """Return True if file should be deleted (old enough, not in .git)."""
    if not os.path.isfile(path):
        return False
    if _is_within_git_repo(path):
        return False
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return False
    age = time.time() - mtime
    return age > max_age_seconds


def auto_clean() -> dict:
    """Delete old files from screenshots, logs, and state directories.

    Returns a dict with counts of deleted files and freed bytes.
    """
    settings = getattr(config, "AUTO_CLEAN_SETTINGS", {})
    max_age_days = settings.get("max_age_days", 7)
    enabled = settings.get("enabled", True)
    max_age_seconds = max_age_days * 86400

    result = {
        "enabled": enabled,
        "max_age_days": max_age_days,
        "deleted_files": 0,
        "freed_bytes": 0,
        "errors": [],
    }

    if not enabled:
        return result

    # Directories to clean (relative to PROJECT_DIR)
    clean_dirs = [
        "screenshots",
        "screenshots_android",
        "logs",
        "logs_android",
        "state",
        "reports",
    ]

    project_dir = getattr(config, "PROJECT_DIR", os.getcwd())

    for rel_dir in clean_dirs:
        abs_dir = os.path.join(project_dir, rel_dir)
        if not os.path.isdir(abs_dir):
            continue
        for root, _dirs, files in os.walk(abs_dir):
            for fname in files:
                fpath = os.path.join(root, fname)
                try:
                    if _should_delete(fpath, max_age_seconds):
                        fsize = os.path.getsize(fpath)
                        os.remove(fpath)
                        result["deleted_files"] += 1
                        result["freed_bytes"] += fsize
                except OSError as exc:
                    result["errors"].append(f"{fpath}: {exc}")

    return result