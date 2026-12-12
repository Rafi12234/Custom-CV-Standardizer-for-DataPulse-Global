"""Round-robin Gemini credentials with an independent cooldown per key."""
import time


def split_api_keys(raw: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(key.strip() for key in raw.split(',') if key.strip()))


class RoundRobinKeys:
    """Used by the sequential CV worker; retain timestamps across batches."""

    def __init__(self, keys, cooldown=35, *, clock=time.monotonic, sleep=time.sleep):
        self.keys = tuple(keys)
        self.cooldown = cooldown
        self._clock = clock
        self._sleep = sleep
        self._next = 0
        self._last_used = {}

    def next_key(self):
        if not self.keys:
            raise EnvironmentError('GEMINI_API_KEY is not set in your .env file.')
        index = self._next
        self._next = (index + 1) % len(self.keys)
        return index, self.keys[index]

    def wait_until_ready(self, index, log=print):
        last = self._last_used.get(index)
        if last is not None:
            remaining = self.cooldown - (self._clock() - last)
            if remaining > 0:
                log(f'  ⏱ API key #{index + 1} cooling down; waiting {remaining:.1f}s...')
                self._sleep(remaining)

    def mark_used(self, index):
        self._last_used[index] = self._clock()


class AvailableKeys(RoundRobinKeys):
    """Select the longest-idle ready key; retain failure cooldowns across CVs.

    A single sequential worker owns this pool. No overlapping requests.
    Quota backoff is global because configured keys may share a project.
    """

    def __init__(self, keys, cooldown=35, **kwargs):
        super().__init__(keys, cooldown, **kwargs)
        self._blocked_until = {}
        self._disabled = set()
        self._global_until = float("-inf")

    def ready_at(self, index):
        return max(self._last_used.get(index, float("-inf")) + self.cooldown,
                   self._blocked_until.get(index, float("-inf")),
                   self._global_until)

    def acquire(self, log=print, only=None):
        candidates = [i for i in range(len(self.keys))
                      if i not in self._disabled and (only is None or i == only)]
        if not candidates:
            raise RuntimeError("No usable Gemini credentials remain. Check API configuration.")
        while True:
            now = self._clock()
            ready = [i for i in candidates if self.ready_at(i) <= now]
            if ready:
                index = min(ready, key=lambda i: (self._last_used.get(i, float("-inf")), i))
                self.mark_used(index)
                return index, self.keys[index]
            remaining = min(self.ready_at(i) for i in candidates) - now
            log(f"  ⏱ Waiting {remaining:.1f}s for API availability...")
            self._sleep(remaining)

    def defer(self, index, seconds):
        self._blocked_until[index] = max(self._blocked_until.get(index, float("-inf")),
                                         self._clock() + seconds)

    def pause_all(self, seconds):
        self._global_until = max(self._global_until, self._clock() + seconds)

    def disable(self, index):
        self._disabled.add(index)
