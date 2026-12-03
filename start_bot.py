"""start_bot.py — WaifuOverlord artifact-selection automation worker.

Usage:
    python start_bot.py --duration 24h
    python start_bot.py --duration 60m   (stability test)
    python start_bot.py --once          (single selection-screen pass, for testing)

The worker:
  1. Polls the existing Chrome window (never restarts it).
  2. Detects artifact selection screens via OCR.
  3. Recognizes & classifies cards with the deterministic engine.
  4. Executes safe selections / rerolls (max 2 per screen, no Evasion).
  5. Logs everything to JSONL and persists state for 24-hour operation.
  6. Stops safely if the session is lost or state can't be recognized.

Run this from: C:/Users/gawis/waifuoverlord_bot
"""

import argparse
import asyncio
import json
import os
import signal
import sys
import time
from datetime import datetime, timezone

import config

# Allow running both as `python start_bot.py` and from a parent package.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import (PROJECT_DIR, LOGS_DIR, SCREENSHOTS_DIR, REPORTS_DIR, STATE_DIR,
                    STATE_FILE, SCREEN_POLL_INTERVAL, MAX_REROLLS_PER_SCREEN,
                    SCREEN_WIDTH, SCREEN_HEIGHT)
from browser_controller import screenshot
from artifact_recognizer import (recognize_screenshot, extract_cards, extract_currency,
                                 extract_reroll, extract_upgrade_altar, is_selection_screen)
from artifact_classifier import classify_card
from decision_engine import decide
from reroll_manager import RerollManager, reroll_affordable
from selection_executor import SelectionExecutor
from session_monitor import SessionMonitor
from event_logger import log_event, log_session, log_stability
from auto_clean import auto_clean


RUNNING = True


def handle_signal(signum, frame):
    global RUNNING
    RUNNING = False
    log_session(f"Received signal {signum}; shutting down gracefully.")


signal.signal(signal.SIGINT, handle_signal)
signal.signal(signal.SIGTERM, handle_signal)


def parse_duration(text: str) -> float:
    text = text.strip().lower()
    if text.endswith("h"):
        return float(text[:-1]) * 3600.0
    if text.endswith("m"):
        return float(text[:-1]) * 60.0
    if text.endswith("s"):
        return float(text[:-1])
    return float(text)  # seconds default


def _run_async(coro):
    """Run an async coroutine on a new event loop (synchronous wrapper)."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


class Worker:
    def __init__(self):
        os.makedirs(LOGS_DIR, exist_ok=True)
        os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
        os.makedirs(REPORTS_DIR, exist_ok=True)
        os.makedirs(STATE_DIR, exist_ok=True)

        self.reroll_mgr = RerollManager()
        self.executor = SelectionExecutor(
            screen_width=config.SCREEN_WIDTH, screen_height=config.SCREEN_HEIGHT,
            screenshot_fn=screenshot)
        self.monitor = SessionMonitor()
        self.screen_id_counter = 0
        self.last_screen_id = None

        # Network interceptor removed — CDP was causing Chrome disconnection issues.
        # Bot uses OCR-only pipeline via mss screenshots.

        # Counters (persisted in state file)
        self.state = self._load_state()
        self.start_time = time.time()

    def _load_state(self) -> dict:
        if os.path.exists(STATE_FILE):
            try:
                with open(STATE_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {
            "screens_detected": 0,
            "selections": 0,
            "rerolls": 0,
            "currency_spent": 0,
            "altar_upgrades": 0,
            "evasion_rejected": 0,
            "unknown_cards": 0,
            "missed_screens": 0,
            "duplicate_clicks": 0,
            "disconnections": 0,
            "recognition_failures": 0,
            "recovery_events": 0,
        }

    def _check_control(self) -> str:
        """Check control_state.json for pause/stop/resume commands.

        Returns: "running", "paused", or "stopped"
        """
        try:
            ctrl_path = os.path.join(PROJECT_DIR, "control_state.json")
            if os.path.exists(ctrl_path):
                with open(ctrl_path, "r", encoding="utf-8") as f:
                    ctrl = json.load(f)
                return ctrl.get("pc_bot", "running")
        except Exception:
            pass
        return "running"

    def _save_state(self):
        self.state["disconnections"] = self.monitor.disconnections
        self.state["recognition_failures"] = self.monitor.recognition_failures
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(self.state, f, indent=2)
        except Exception as exc:
            log_session(f"STATE SAVE ERROR: {exc}")

    def _new_screen_id(self) -> str:
        self.screen_id_counter += 1
        return f"screen_{self.screen_id_counter:04d}"

    def run_once(self) -> dict:
        """Single poll cycle: detect, recognize, decide, execute. Returns result."""
        result = {"screen": False, "action": None, "reason": None}

        # --- Control state check (pause/stop/resume) ---------------------
        control = self._check_control()
        if control == "stopped":
            result["action"] = "stop"
            result["reason"] = "Stopped via control dashboard"
            log_event(event="stop", reason=result["reason"])
            return result
        if control == "paused":
            result["action"] = "paused"
            result["reason"] = "Paused via control dashboard"
            log_event(event="paused", reason=result["reason"])
            return result

        # --- Browser/watchdog check -------------------------------------
        mon = self.monitor.check()
        if not mon["alive"]:
            result["action"] = "stop"
            result["reason"] = "Chrome/game window lost; stopping safely."
            log_event(event="stop", reason=result["reason"])
            return result

        # --- OCR-based screen detection ---
        try:
            items, shot_path = recognize_screenshot()
        except Exception as exc:
            self.monitor.record_recognition_failure()
            self.state["recognition_failures"] += 1
            log_event(event="ocr_error", error=str(exc))
            result["action"] = "retry"
            result["reason"] = f"OCR failed: {exc}"
            return result

        # --- Detect selection screen ------------------------------------
        if not is_selection_screen(items):
            self.monitor.heartbeat()
            self._save_state()
            return result  # no selection screen right now

        # --- Selection screen present -----------------------------------
        self.screen_id_counter += 1
        screen_id = f"screen_{self.screen_id_counter:04d}"
        self.state["screens_detected"] += 1
        result["screen"] = True
        result["screen_id"] = screen_id

        # New selection screen -> reset reroll state.
        if screen_id != self.last_screen_id:
            self.reroll_mgr.new_screen(screen_id)
            self.last_screen_id = screen_id

        # --- Recognize cards --------------------------------------------
        cards = extract_cards(items)
        currency = extract_currency(items)
        reroll_info = extract_reroll(items)
        altar_info = extract_upgrade_altar(items)

        # Log all recognized cards with classifications.
        classifications = [classify_card(c.name, c.attributes, c.raw_text) for c in cards]
        evasion_count = sum(1 for cl in classifications
                            if cl.category == "EVASION_FORBIDDEN")
        unknown_count = sum(1 for cl in classifications
                            if cl.category == "UNKNOWN")
        self.state["evasion_rejected"] += evasion_count
        self.state["unknown_cards"] += unknown_count

        log_event(event="screen_recognized", screen_id=screen_id,
                  currency=currency, card_count=len(cards),
                  reroll_used=self.reroll_mgr.state.used if self.reroll_mgr.state else 0,
                  cards=[{
                      "index": c.index, "name": c.name,
                      "classification": cl.category, "slot": cl.slot,
                      "value": cl.value, "confidence": cl.confidence,
                      "reason": cl.reason,
                  } for c, cl in zip(cards, classifications)],
                  screenshot=shot_path)

        # --- Decide ---
        reroll_cost = reroll_info["cost"] if reroll_info else None
        altar_cost = altar_info["cost"] if altar_info else None
        decision = decide(
            cards, classifications, currency,
            self.reroll_mgr.state.used if self.reroll_mgr.state else 0,
            reroll_cost,
            altar_info,
        )
        result["action"] = decision["action"]
        result["reason"] = decision.get("reason", "")

        # --- Execute ---
        action = decision["action"]
        if action == "select":
            card = decision["card"]
            cl = decision["classification"]
            exec_res = self.executor.execute(screen_id, card, cl, decision["reason"],
                                             before_items=items)
            if exec_res.get("verified"):
                self.state["selections"] += 1
            else:
                self.state["duplicate_clicks"] += 1
            result.update(exec_res)

        elif action == "reroll":
            cost = decision.get("reroll_cost")
            # If currency is None (unreadable), still attempt reroll — costs
            # are small (2 and 4) and we'd rather reroll than select forbidden.
            if currency is not None and not reroll_affordable(currency, cost):
                result["action"] = "wait_safe"
                result["reason"] = f"Reroll cost {cost} not affordable with currency {currency}."
                log_event(event="reroll_skipped", screen_id=screen_id,
                          cost=cost, currency=currency,
                          reason="insufficient currency")
                self._save_state()
                return result
            try:
                from browser_controller import click as _click
                cx, cy = reroll_info["button"]
                _click(cx, cy)
                self.state["rerolls"] += 1
                if cost is not None:
                    self.state["currency_spent"] += cost
                self.reroll_mgr.record_reroll(cost)
                log_event(event="reroll_executed", screen_id=screen_id,
                          cost=cost, currency=currency,
                          total_rerolls=self.state["rerolls"])
                result["reason"] = f"Executed reroll {self.reroll_mgr.state.used}/2 cost {cost}."
            except Exception as exc:
                self.monitor.record_recognition_failure()
                log_event(event="reroll_error", screen_id=screen_id, error=str(exc))
                result["reason"] = f"Reroll click failed: {exc}"

        elif action == "upgrade_altar":
            altar_cost = decision.get("altar_cost")
            altar_button = decision.get("altar_button")
            # If currency is None (unreadable), still attempt altar — we'd
            # rather upgrade than miss the opportunity.
            if currency is not None and altar_cost is not None and currency < altar_cost:
                result["action"] = "wait_safe"
                result["reason"] = f"Upgrade Altar cost {altar_cost} not affordable with currency {currency}."
                log_event(event="altar_skipped", screen_id=screen_id,
                          cost=altar_cost, currency=currency,
                          reason="insufficient currency")
                self._save_state()
                return result
            try:
                from browser_controller import click as _click
                cx, cy = altar_button
                _click(cx, cy)
                self.state["altar_upgrades"] = self.state.get("altar_upgrades", 0) + 1
                if altar_cost is not None:
                    self.state["currency_spent"] = self.state.get("currency_spent", 0) + altar_cost
                log_event(event="altar_executed", screen_id=screen_id,
                          cost=altar_cost, currency=currency,
                          total_altar_upgrades=self.state["altar_upgrades"])
                result["reason"] = f"Executed Upgrade Altar cost {altar_cost}."
            except Exception as exc:
                self.monitor.record_recognition_failure()
                log_event(event="altar_error", screen_id=screen_id, error=str(exc))
                result["reason"] = f"Upgrade Altar click failed: {exc}"

        elif action == "wait_safe":
            log_event(event="wait_safe", screen_id=screen_id,
                      evasion_present=decision.get("evasion_present"),
                      unknown_count=decision.get("unknown_count"),
                      reason=decision["reason"])

        self._save_state()
        self.monitor.heartbeat()
        return result

    def run_for(self, duration_seconds: float):
        deadline = time.time() + duration_seconds
        log_session(f"Worker started. Duration={duration_seconds}s "
                    f"until {datetime.fromtimestamp(deadline, timezone.utc).isoformat()}")
        log_event(event="worker_start", duration_seconds=duration_seconds)
        last_auto_clean = 0.0
        while RUNNING and time.time() < deadline:
            result = self.run_once()
            action = result.get("action")
            reason = result.get("reason", "")

            # Auto-restart: if Chrome disconnected, wait and retry instead of stopping
            if action == "stop" and "Chrome/game window lost" in reason:
                log_session("Chrome disconnected — waiting 30s before retrying...")
                time.sleep(30)
                continue

            # Control dashboard: stopped -> exit loop
            if action == "stop":
                log_session(f"Stopped via control dashboard: {reason}")
                break

            # Control dashboard: paused -> sleep and poll control state again
            if action == "paused":
                time.sleep(SCREEN_POLL_INTERVAL)
                continue

            # Periodic auto-clean of old screenshots/logs/state (every ~10 min)
            now = time.time()
            if now - last_auto_clean > 600.0:
                clean_res = auto_clean()
                if clean_res["enabled"] and clean_res["deleted_files"] > 0:
                    log_session(f"Auto-clean: removed {clean_res['deleted_files']} files, "
                                f"freed {clean_res['freed_bytes'] / 1024:.1f} KB")
                last_auto_clean = now

            time.sleep(SCREEN_POLL_INTERVAL)
        log_session("Worker loop ended.")
        log_event(event="worker_end",
                  runtime_seconds=time.time() - self.start_time)
        self._save_state()
        self._write_report()

    def _write_report(self):
        report = {
            "start_time": self.start_time,
            "runtime_seconds": time.time() - self.start_time,
            "state": self.state,
        }
        path = os.path.join(REPORTS_DIR, "run_report.json")
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(report, f, indent=2)
            log_session(f"Run report written to {path}")
        except Exception as exc:
            log_session(f"REPORT WRITE ERROR: {exc}")


def main():
    ap = argparse.ArgumentParser(description="WaifuOverlord artifact automation worker")
    ap.add_argument("--duration", default="24h",
                    help="Run duration, e.g. 24h, 60m, 3600s")
    ap.add_argument("--once", action="store_true",
                    help="Run a single selection-screen pass and exit (testing)")
    args = ap.parse_args()

    worker = Worker()
    if args.once:
        res = worker.run_once()
        print(json.dumps(res, indent=2, default=str))
        return
    worker.run_for(parse_duration(args.duration))


if __name__ == "__main__":
    main()
