"""Reroll management with the two-reroll limit and currency verification.

Tracks state per selection screen. A "screen" is identified by a screen id
(the recognizer's snapshot); the counter resets on a genuinely new selection
screen and never exceeds two rerolls.
"""

from dataclasses import dataclass, field
from typing import Optional

import config
from event_logger import log_event


@dataclass
class RerollState:
    screen_id: str
    used: int = 0
    costs_seen: list = field(default_factory=list)

    def can_reroll(self) -> bool:
        return self.used < config.MAX_REROLLS_PER_SCREEN


class RerollManager:
    def __init__(self):
        self.state: Optional[RerollState] = None

    def new_screen(self, screen_id: str) -> RerollState:
        self.state = RerollState(screen_id=screen_id)
        return self.state

    def record_reroll(self, cost: int):
        if self.state is None:
            self.state = RerollState(screen_id="unknown")
        self.state.used += 1
        self.state.costs_seen.append(cost)
        log_event(event="reroll", screen_id=self.state.screen_id,
                  reroll_used=self.state.used, cost=cost)

    def reset(self):
        self.state = None


def reroll_affordable(currency: Optional[int], cost: Optional[int]) -> bool:
    if currency is None or cost is None:
        return False
    return currency >= cost
