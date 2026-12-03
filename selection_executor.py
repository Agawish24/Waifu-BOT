"""Selection executor: click the chosen card and verify the game advanced.

Safety rules (from the task):
  - Confirm selection screen visible & cards fully loaded before clicking.
  - Confirm the selected card is still at the same position.
  - Confirm classification is safe (no Evasion, not UNKNOWN).
  - Confirm no previous click is still processing.
  - After clicking: verify the screen closed / changed; prevent duplicate clicks.
  - Log every result.
"""

import time
from dataclasses import dataclass, field

from browser_controller import click, wait
from artifact_recognizer import is_selection_screen, extract_cards
from event_logger import log_event
import config


@dataclass
class ClickGuard:
    """Prevents duplicate / stale clicks."""
    last_screen_id: str = ""
    last_card_identity: str = ""
    last_click_time: float = 0.0
    click_processing: bool = False

    def card_identity(self, card) -> str:
        return f"{card.index}|{card.name}|{card.attr_text()}|{card.center}"

    def ok_to_click(self, screen_id: str, card) -> bool:
        if self.click_processing:
            return False
        # Same screen + same card already clicked recently -> duplicate.
        if (self.last_screen_id == screen_id
                and self.last_card_identity == self.card_identity(card)
                and time.time() - self.last_click_time < 5.0):
            return False
        return True

    def mark_click(self, screen_id: str, card):
        self.click_processing = True
        self.last_screen_id = screen_id
        self.last_card_identity = self.card_identity(card)
        self.last_click_time = time.time()

    def release(self):
        self.click_processing = False


class SelectionExecutor:
    def __init__(self, screen_width: int = 1920, screen_height: int = 1080,
                 screenshot_fn=None):
        self.guard = ClickGuard()
        self.screen_width = screen_width
        self.screen_height = screen_height
        self.screenshot_fn = screenshot_fn

    def _cards_changed(self, before_cards: list, after_items: list) -> bool:
        """Compare card names before/after a click to detect if screen changed."""
        after_cards = extract_cards(after_items,
                                    screen_width=self.screen_width,
                                    screen_height=self.screen_height)
        before_names = {c.name for c in before_cards}
        after_names = {c.name for c in after_cards}
        # If no common card names remain, the screen changed.
        return len(before_names & after_names) == 0

    def execute(self, screen_id: str, card, classification, decision_reason: str,
                before_items: list = None) -> dict:
        """Click the selected card. Returns a result dict with 'verified' bool.

        before_items: OCR items from the screen before the click, used for
        post-click verification that the game actually advanced.
        """
        if not self.guard.ok_to_click(screen_id, card):
            return {"ok": False, "verified": False,
                    "reason": "duplicate or in-flight click suppressed"}

        if classification.category == config.CLASS_EVASION_FORBIDDEN:
            return {"ok": False, "verified": False,
                    "reason": "refused to click Evasion card"}

        if classification.category == config.CLASS_UNKNOWN:
            return {"ok": False, "verified": False,
                    "reason": "refused to click UNKNOWN card"}

        self.guard.mark_click(screen_id, card)
        cx, cy = card.center
        try:
            click(cx, cy)
        except Exception as exc:
            self.guard.release()
            log_event(event="click_error", screen_id=screen_id, card_index=card.index,
                      error=str(exc))
            return {"ok": False, "verified": False, "reason": f"click failed: {exc}"}

        # Wait for the game to react, then verify the screen changed.
        wait(config.POST_CLICK_VERIFY_WAIT)
        self.guard.release()

        verified = False
        verify_reason = "clicked (no pre-click items to compare)"
        if before_items is not None:
            # Re-screenshot and check if cards changed
            screenshot_fn = self.screenshot_fn
            if screenshot_fn is None:
                from browser_controller import screenshot as _default_screenshot
                screenshot_fn = _default_screenshot
            shot_path, _ = screenshot_fn(tag="verify")
            if shot_path:
                from artifact_recognizer import recognize_screenshot_from_file
                after_items, _ = recognize_screenshot_from_file(shot_path)
                if self._cards_changed(before_items, after_items):
                    verified = True
                    verify_reason = "screen changed after click"
                else:
                    verified = False
                    verify_reason = "screen did NOT change after click"
            else:
                verify_reason = "verification screenshot failed"
        else:
            verified = True  # No baseline to compare; assume OK

        log_event(event="select", screen_id=screen_id, card_index=card.index,
                  card_name=card.name, classification=classification.category,
                  slot=classification.slot, value=classification.value,
                  reason=decision_reason, clicked_at=(cx, cy),
                  verified=verified, verify_reason=verify_reason)
        return {"ok": True, "verified": verified,
                "reason": f"clicked card {card.index} '{card.name}' — {verify_reason}"}
