import unittest

from app.key_rotation import RoundRobinKeys, split_api_keys


class KeyRotationTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.waits = []
        self.logs = []

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += seconds

    def pool(self, keys):
        return RoundRobinKeys(keys, clock=lambda: self.now, sleep=self.sleep)

    def use(self, pool):
        index, key = pool.next_key()
        pool.wait_until_ready(index, self.logs.append)
        pool.mark_used(index)
        return key

    def test_split_and_deduplicate(self):
        self.assertEqual(split_api_keys(' a, b, ,a, c, '), ('a', 'b', 'c'))
        self.assertEqual(split_api_keys(' , '), ())

    def test_four_keys_wrap_and_wait_only_remaining_time(self):
        pool = self.pool(('a', 'b', 'c', 'd'))
        for key in ('a', 'b', 'c', 'd'):
            self.assertEqual(self.use(pool), key)
            self.now += 5
        self.assertEqual(self.waits, [])
        self.assertEqual(self.use(pool), 'a')
        self.assertEqual(self.waits, [15])
        self.assertIn('#1', self.logs[0])
        self.now += 5
        self.assertEqual(self.use(pool), 'b')
        self.assertEqual(self.waits, [15])

    def test_already_cooled_down(self):
        pool = self.pool(('a', 'b'))
        self.use(pool)
        self.now += 20
        self.use(pool)
        self.now += 20
        self.assertEqual(self.use(pool), 'a')
        self.assertEqual(self.waits, [])

    def test_single_key(self):
        pool = self.pool(('a',))
        self.use(pool)
        self.now += 7
        self.assertEqual(self.use(pool), 'a')
        self.assertEqual(self.waits, [28])

    def test_retry_same_key_does_not_advance_rotation(self):
        pool = self.pool(('a', 'b'))
        index, key = pool.next_key()
        pool.mark_used(index)
        self.now += 15
        pool.wait_until_ready(index, self.logs.append)
        pool.mark_used(index)
        self.assertEqual(self.waits, [20])
        self.assertEqual(pool.next_key(), (1, 'b'))

    def test_empty_keys(self):
        with self.assertRaises(EnvironmentError):
            self.pool(()).next_key()


if __name__ == '__main__':
    unittest.main()
