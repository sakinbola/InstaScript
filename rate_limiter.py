import time
import random
import logging

log = logging.getLogger(__name__)


class RateLimiter:
    def __init__(self, per_hour: int):
        self.cap = per_hour
        self.interval = 3600 / per_hour
        self._window_start = time.time()
        self._count = 0

    @property
    def count(self):
        return self._count

    def wait(self) -> int:
        now = time.time()

        if self._window_start is None or (now - self._window_start) >= 3600:
            self._window_start = now
            self._count = 0

        if self._count >= self.cap:
            secs_remaining = 3600 - (time.time() - self._window_start)
            mins = int(secs_remaining / 60) + 1
            log.info("")
            log.info(f"{'─' * 50}")
            log.info(f"  CAP REACHED {self.cap}/{self.cap} — waiting {mins} min for next window")
            log.info(f"{'─' * 50}")
            time.sleep(max(secs_remaining, 0))
            self._window_start = time.time()
            self._count = 0

        jitter = random.uniform(0.8, 1.2)
        time.sleep(self.interval * jitter)
        self._count += 1
        return self._count
