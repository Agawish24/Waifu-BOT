"""Android/Mumu Emulator browser automation via ADB.

Uses ADB (Android Debug Bridge) instead of Chrome DevTools Protocol:
- Screenshots: `adb shell screencap -p` -> saved as PNG
- Clicks: `adb shell input tap x y`
- OCR: same rapidocr pipeline on the captured PNG

This works with any Android emulator (Mumu, LDPlayer, BlueStacks, etc.)
as long as ADB debugging is enabled and the device is connected.

Prerequisites:
  - adb in PATH (or ANDROID_HOME/platform-tools/adb)
  - Emulator running: `adb connect 127.0.0.1:7555` (Mumu default) or `adb devices`
  - USB debugging enabled in the emulator
  - Waifu Overlord APK installed on the emulator

Usage:
  python start_bot_android.py --duration 8h
  python start_bot_android.py --once
  python start_bot_android.py --duration 8h --serial 127.0.0.1:7555
  python start_bot_android.py --duration 8h --adb-path /c/LDPlayer/LDPlayer9/adb.exe --serial 127.0.0.1:5555
"""

import argparse
import asyncio
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from typing import Optional

# Allow running both as `python start_bot_android.py` and from a parent package.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import (
    SCREEN_POLL_INTERVAL, MAX_REROLLS_PER_SCREEN,
    SCREEN_WIDTH, SCREEN_HEIGHT,
)
import config as _config

# Android-specific directories — separate from PC bot so they don't conflict
_config.LOGS_DIR = os.path.join(_config.PROJECT_DIR, "logs_android")
_config.SCREENSHOTS_DIR = os.path.join(_config.PROJECT_DIR, "screenshots_android")
_config.REPORTS_DIR = os.path.join(_config.PROJECT_DIR, "reports_android")
_config.STATE_DIR = os.path.join(_config.PROJECT_DIR, "state_android")
_config.EVENTS_LOG = os.path.join(_config.LOGS_DIR, "events.jsonl")
_config.SESSION_LOG = os.path.join(_config.LOGS_DIR, "session.log")
_config.STATE_FILE = os.path.join(_config.STATE_DIR, "worker_state.json")

from config import (
    LOGS_DIR, SCREENSHOTS_DIR, REPORTS_DIR, STATE_DIR,
    STATE_FILE, SCREEN_POLL_INTERVAL, MAX_REROLLS_PER_SCREEN,
)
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
    return float(text)


def _run_async(coro):
    """Run an async coroutine on a new event loop."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# Common ADB locations for auto-detection
ADB_COMMON_PATHS = [
    "adb",  # Try PATH first
    r"C:\LDPlayer\LDPlayer9\adb.exe",
    r"C:\LDPlayer\dnplayer.exe",
    r"C:\Program Files\LDPlayer\LDPlayer9\adb.exe",
    r"C:\Program Files\MuMu\MuMuPlayer-12.0\shell\adb.exe",
    r"C:\Program Files\MuMu\MuMuPlayer\shell\adb.exe",
    r"C:\Users\gawis\LDPlayer\LDPlayer9\adb.exe",
    os.path.expanduser("~/AppData/Local/MuMu/emulator/emulator-shell/adb.exe"),
]


def find_adb() -> Optional[str]:
    """Auto-detect adb executable path."""
    import shutil
    # First try PATH
    adb_path = shutil.which("adb")
    if adb_path:
        return adb_path
    # Then try common locations
    for p in ADB_COMMON_PATHS:
        if os.path.isfile(p):
            return p
    return None


class AdbController:
    """ADB-based browser/controller for Android emulator.

    Replaces Playwright/CDP with ADB commands:
      - screenshot: adb shell screencap -p
      - click: adb shell input tap x y
    """

    def __init__(self, adb_path: Optional[str] = None, adb_serial: Optional[str] = None):
        self.adb_path = adb_path or find_adb() or "adb"
        self.adb_serial = adb_serial
        self.adb_cmd = [self.adb_path]
        if adb_serial:
            self.adb_cmd = [self.adb_path, "-s", adb_serial]

    def _run_adb(self, args: list, timeout: int = 10) -> subprocess.CompletedProcess:
        """Run an adb command."""
        cmd = self.adb_cmd + args
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)

    def is_connected(self) -> bool:
        """Check if ADB device is connected."""
        try:
            result = self._run_adb(["devices"], timeout=5)
            output = result.stdout
            # Look for our device in the list
            for line in output.splitlines():
                if self.adb_serial and self.adb_serial in line:
                    return "device" in line
            # If no specific serial, check if any device is listed
            lines = output.strip().splitlines()
            if len(lines) > 1:  # header + at least one device
                return True
            return False
        except Exception:
            return False

    def screenshot(self, tag: str = "screen") -> tuple:
        """Capture screenshot via adb shell screencap.

        Returns (path, path) for compatibility with artifact_recognizer.
        """
        os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        path = os.path.join(SCREENSHOTS_DIR, f"{tag}_{ts}.png")

        try:
            # Capture to device storage, then pull
            device_path = "/sdcard/screencap.png"
            self._run_adb(["shell", "screencap", "-p", device_path], timeout=10)
            self._run_adb(["pull", device_path, path], timeout=10)
            # Clean up device file
            self._run_adb(["shell", "rm", device_path], timeout=5)
            return path, path
        except Exception as exc:
            print(f"[adb_controller] screenshot failed: {exc}")
            return None, None

    def click(self, x: int, y: int) -> bool:
        """Click at screen coordinates via adb shell input tap."""
        try:
            self._run_adb(["shell", "input", "tap", str(int(x)), str(int(y))], timeout=5)
            return True
        except Exception as exc:
            print(f"[adb_controller] click failed: {exc}")
            return False

    def click_selector(self, selector: str) -> bool:
        """Click via CSS selector - not supported on ADB, falls back to False."""
        print(f"[adb_controller] CSS selector click not supported on ADB: {selector}")
        return False

    def evaluate_js(self, script: str):
        """JavaScript evaluation - not supported on ADB."""
        print(f"[adb_controller] JS evaluation not supported on ADB")
        return None

    def close(self):
        """No cleanup needed for ADB."""
        pass


class Worker:
    def __init__(self, adb_path: Optional[str] = None, adb_serial: Optional[str] = None):
        os.makedirs(LOGS_DIR, exist_ok=True)
        os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
        os.makedirs(REPORTS_DIR, exist_ok=True)
        os.makedirs(STATE_DIR, exist_ok=True)

        self.adb = AdbController(adb_path=adb_path, adb_serial=adb_serial)

        # Detect emulator screen dimensions for correct card filtering + click coords.
        self.screen_width, self.screen_height = self._detect_screen_size()
        log_session(f"Emulator screen size: {self.screen_width}x{self.screen_height}")

        self.executor = SelectionExecutor(
            screen_width=self.screen_width, screen_height=self.screen_height,
            screenshot_fn=self.adb.screenshot)
        self.reroll_mgr = RerollManager()
        self.monitor = SessionMonitor()
        self.screen_id_counter = 0
        self.last_screen_id = None

        # Network interceptor (primary - via ADB we can't do network interception,
        # so we rely on OCR primarily, but keep the structure for future use)
        self.net_interceptor = None

        # Counters
        self.state = self._load_state()
        self.start_time = time.time()

    def _detect_screen_size(self) -> tuple:
        """Detect emulator screen dimensions from an actual ADB screenshot.

        wm size can report wrong values on emulators (rotation, scaling), so
        we capture one screenshot and read its real pixel dimensions.
        """
        try:
            shot_path, _ = self.adb.screenshot(tag="detect_size")
            if shot_path:
                from PIL import Image
                with Image.open(shot_path) as img:
                    # PIL size is (width, height)
                    return img.size
        except Exception as exc:
            log_session(f"Could not detect screen size from screenshot: {exc}; using 1920x1080 default")
        return 1920, 1080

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
            ctrl_path = os.path.join(_config.PROJECT_DIR, "control_state.json")
            if os.path.exists(ctrl_path):
                with open(ctrl_path, "r", encoding="utf-8") as f:
                    ctrl = json.load(f)
                return ctrl.get("android_bot", "running")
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
        """Single poll cycle: detect, recognize, decide, execute."""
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

        # --- ADB/watchdog check -------------------------------------
        if not self.adb.is_connected():
            result["action"] = "stop"
            result["reason"] = "Android device/emulator lost; stopping safely."
            log_event(event="stop", reason=result["reason"])
            return result

        # --- Capture via ADB screenshot + OCR -------------------------
        try:
            shot_path, _ = self.adb.screenshot(tag="ocr")
            if shot_path is None:
                self.monitor.record_recognition_failure()
                self.state["recognition_failures"] += 1
                log_event(event="ocr_error", error="ADB screenshot failed")
                result["action"] = "retry"
                result["reason"] = "ADB screenshot failed"
                return result

            # Run OCR on the captured screenshot
            from artifact_recognizer import recognize_screenshot_from_file
            items, _ = recognize_screenshot_from_file(shot_path)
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
        cards = extract_cards(items, screen_width=self.screen_width,
                              screen_height=self.screen_height)
        currency = extract_currency(items)
        reroll_info = extract_reroll(items)
        altar_info = extract_upgrade_altar(items)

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
            if currency is not None and not reroll_affordable(currency, cost):
                result["action"] = "wait_safe"
                result["reason"] = f"Reroll cost {cost} not affordable with currency {currency}."
                log_event(event="reroll_skipped", screen_id=screen_id,
                            cost=cost, currency=currency,
                            reason="insufficient currency")
                self._save_state()
                return result
            try:
                cx, cy = reroll_info["button"] if reroll_info else (0, 0)
                self.adb.click(cx, cy)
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
            if currency is not None and altar_cost is not None and currency < altar_cost:
                result["action"] = "wait_safe"
                result["reason"] = f"Upgrade Altar cost {altar_cost} not affordable with currency {currency}."
                log_event(event="altar_skipped", screen_id=screen_id,
                          cost=altar_cost, currency=currency,
                          reason="insufficient currency")
                self._save_state()
                return result
            try:
                cx, cy = altar_button
                self.adb.click(cx, cy)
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

            # Auto-restart: if device disconnected, wait and retry
            if action == "stop" and "device/emulator lost" in reason:
                log_session("Android device disconnected — waiting 30s before retrying...")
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
    ap = argparse.ArgumentParser(description="WaifuOverlord Android ADB automation worker")
    ap.add_argument("--duration", default="24h",
                    help="Run duration, e.g. 24h, 60m, 3600s")
    ap.add_argument("--once", action="store_true",
                    help="Run a single selection-screen pass and exit (testing)")
    ap.add_argument("--serial", default=None,
                    help="ADB device serial (e.g. 127.0.0.1:7555 for Mumu)")
    args = ap.parse_args()

    worker = Worker(adb_serial=args.serial)

    # Verify ADB connection
    if not worker.adb.is_connected():
        print("ERROR: Android device/emulator not found via ADB.")
        print("       Make sure the emulator is running and adb can see it.")
        print("       Try: adb connect 127.0.0.1:7555  (Mumu default)")
        print("       Or:  adb devices")
        return 1

    print("ADB device connected. Starting Waifu Overlord automation...")

    if args.once:
        res = worker.run_once()
        print(json.dumps(res, indent=2, default=str))
        return 0
    worker.run_for(parse_duration(args.duration))
    return 0


if __name__ == "__main__":
    main()