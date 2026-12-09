from threading import Lock
from time import monotonic, sleep


class TokenBucket:
    def __init__(self, requests_per_minute: int):
        if requests_per_minute <= 0:
            raise ValueError("requests_per_minute must be positive")

        self._refill_per_second = requests_per_minute / 60
        self._tokens = 1.0
        self._updated_at = monotonic()
        self._lock = Lock()

    def acquire(self) -> None:
        while True:
            with self._lock:
                now = monotonic()
                elapsed = now - self._updated_at
                self._tokens = min(
                    1.0, self._tokens + elapsed * self._refill_per_second
                )
                self._updated_at = now

                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return

                delay = (1.0 - self._tokens) / self._refill_per_second

            sleep(delay)
