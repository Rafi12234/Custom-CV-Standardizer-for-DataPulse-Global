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
