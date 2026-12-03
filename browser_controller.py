"""Browser controller for the existing Chrome session.

Uses PyAutoGUI for clicks and mss for screenshots — no CDP dependency,
which was causing Chrome disconnection issues. The browser process is
never restarted by this module.
"""

import os
import time
from datetime import datetime
from typing import Optional

import mss
import pyautogui

from config import (
    SCREEN_WIDTH, SCREEN_HEIGHT, SCREENSHOTS_DIR, POST_CLICK_VERIFY_WAIT,
)

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.05


def _ensure_dirs():
    os.makedirs(SCREENSHOTS_DIR, exist_ok=True)


def screenshot(tag="screen"):
    """Capture screenshot via mss and save to screenshots/."""
    _ensure_dirs()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    path = os.path.join(SCREENSHOTS_DIR, f"{tag}_{ts}.png")
    try:
        with mss.mss() as sct:
            mon = {"top": 0, "left": 0, "width": SCREEN_WIDTH, "height": SCREEN_HEIGHT}
            img = sct.grab(mon)
            import mss.tools
            mss.tools.to_png(img.rgb, img.size, output=path)
        return path, path
    except Exception as exc:
        print(f"[browser_controller] screenshot failed: {exc}")
        return None, None


def click(x: int, y: int) -> bool:
    """Click at screen coordinates via PyAutoGUI."""
    try:
        x = int(round(x))
        y = int(round(y))
        pyautogui.click(x=x, y=y)
        return True
    except Exception as exc:
        print(f"[browser_controller] click failed: {exc}")
        return False


def click_selector(selector: str) -> bool:
    """Click via CSS selector - not supported in PyAutoGUI mode."""
    print(f"[browser_controller] CSS selector click not supported: {selector}")
    return False


def evaluate_js(script: str):
    """JavaScript evaluation - not supported in PyAutoGUI mode."""
    print(f"[browser_controller] JS evaluation not supported in PyAutoGUI mode")
    return None


def wait(seconds):
    time.sleep(float(seconds))


def is_connected() -> bool:
    """Chrome is assumed running if we can import mss and pyautogui."""
    return True


def close():
    """No cleanup needed for PyAutoGUI mode."""
    pass
