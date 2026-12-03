"""Session monitor / watchdog.

Detects browser disconnection, tab closure, and long recognition failures.
Reports recovery events. Does not restart Chrome or bypass authentication.
"""

import time

from browser_controller import is_connected
from event_logger import log_event, log_session


class SessionMonitor:
    def __init__(self):
        self.last_heartbeat = time.time()
        self.disconnections = 0
        self.recognition_failures = 0

    def chrome_alive(self) -> bool:
        return is_connected()

    def heartbeat(self):
        self.last_heartbeat = time.time()

    def check(self) -> dict:
        """Return status dict. Caller acts on 'alive' False."""
        alive = self.chrome_alive()
        if not alive:
            self.disconnections += 1
            log_event(event="browser_disconnected", disconnections=self.disconnections)
            log_session("WATCHDOG: Chrome/game window not found; worker pausing.")
        return {"alive": alive, "disconnections": self.disconnections,
                "recognition_failures": self.recognition_failures}

    def record_recognition_failure(self):
        self.recognition_failures += 1
        log_event(event="recognition_failure", count=self.recognition_failures)
