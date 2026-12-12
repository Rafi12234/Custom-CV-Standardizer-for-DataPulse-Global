import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.key_rotation import AvailableKeys
from app import gemini_parser as parser


class FailoverTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.waits = []
        self.logs = []

    def sleep(self, duration):
        self.waits.append(duration)
        self.now += duration

    def pool(self, keys=("a", "b", "c")):
        return AvailableKeys(keys, clock=lambda: self.now, sleep=self.sleep)

    def test_longest_idle_ready(self):
        pool = self.pool()
        self.assertEqual(pool.acquire(self.logs.append), (0, "a"))
        self.now += 5
        self.assertEqual(pool.acquire(self.logs.append), (1, "b"))
        pool.defer(1, 15)
        self.assertEqual(pool.acquire(self.logs.append), (2, "c"))
        self.now += 35
        self.assertEqual(pool.acquire(self.logs.append), (0, "a"))
        self.assertEqual(self.waits, [])

    def test_wait_only_until_first_available(self):
        pool = self.pool(("a", "b"))
        pool.acquire(self.logs.append)
        self.now += 5
        pool.acquire(self.logs.append)
        self.assertEqual(pool.acquire(self.logs.append), (0, "a"))
        self.assertEqual(self.waits, [30])

    def test_disabled_key_never_selected(self):
        pool = self.pool(("a", "b"))
        pool.disable(0)
        self.assertEqual(pool.acquire(self.logs.append), (1, "b"))
        pool.disable(1)
        with self.assertRaises(RuntimeError):
            pool.acquire(self.logs.append)

    def run_parser(self, failures, expected):
        pool = self.pool()
        clients = [MagicMock() for _ in range(3)]
        for i, client in enumerate(clients):
            client.files.upload.return_value = SimpleNamespace(name=f"file-{i}")
            client.models.generate_content.side_effect = failures.get(i, [SimpleNamespace(text="{}")])
        used = []
        def get_client(index, key):
            used.append(index)
            return clients[index]
        with patch.object(parser, "_key_pool", pool), \
             patch.object(parser, "GEMINI_API_KEYS", pool.keys), \
             patch.object(parser, "RETRY_MAX_ATTEMPTS", 3), \
             patch.object(parser, "RETRY_INITIAL_WAIT", 15), \
             patch.object(parser, "_get_client", side_effect=get_client), \
             patch.object(parser, "_upload_pdf", side_effect=lambda path, client: client.files.upload()):
            self.assertEqual(parser._call_gemini_with_retry(Path("dummy.pdf"), self.logs.append), "{}")
        self.assertEqual(used, expected)
        return clients

    def test_503_immediate_failover_and_correct_cleanup(self):
        clients = self.run_parser({0: [RuntimeError("503 unavailable")]}, [0, 1])
        self.assertEqual(self.waits, [])
        clients[0].files.delete.assert_called_once_with(name="file-0")
        clients[1].files.delete.assert_called_once_with(name="file-1")

    def test_429_respects_backoff_no_key_switch(self):
        self.run_parser({0: [RuntimeError("429 resource_exhausted"), SimpleNamespace(text="{}")]}, [0, 0])
        self.assertEqual(self.waits, [60])

    def test_invalid_key_failover(self):
        self.run_parser({0: [RuntimeError("400 API_KEY_INVALID")]}, [0, 1])
        self.assertEqual(self.waits, [])


if __name__ == "__main__":
    unittest.main()
