import unittest

import helpers  # noqa: F401
from routelog import best_unrouted, parse_passes, stalled

LOG_21 = """\
2026-01-01 10:00:00.000 INFO   [J] Auto-router pass #1 on board 'x' was completed in 3.0 seconds with the score of 960.1 (12 unrouted), using 1.0 CPU seconds
2026-01-01 10:00:04.000 INFO   [J] Auto-router pass #2 on board 'x' was completed in 2.0 seconds with the score of 990.0 (3 unrouted), using 1.0 CPU seconds
"""
LOG_26 = """\
2026-01-01 10:00:00.000 INFO   [J] Fanout pass #1 on board 'x' completed in 0.4 seconds with 18 SMD pins fanouted, 9 not routed
2026-01-01 10:00:01.000 INFO   [J] Auto-routing pass #1 on board 'x' was completed in 1.2 seconds with score 975.9 (22 unrouted and 3 violations).
2026-01-01 10:00:02.000 INFO   [J] Auto-routing pass #2 [continue] on board 'x' was completed in 1.2 seconds with score 989.0 (4 unrouted and 3 violations).
"""


class ParsePasses(unittest.TestCase):
    def test_both_versions(self):
        self.assertEqual(parse_passes(LOG_21), [12, 3])
        self.assertEqual(parse_passes(LOG_26), [22, 4])   # fanout passes are not routing passes

    def test_best_and_last(self):
        self.assertEqual(best_unrouted(LOG_21), 3)
        self.assertEqual(best_unrouted("", last=True), None)


class Stalled(unittest.TestCase):
    def test_improving_is_not_stalled(self):
        self.assertFalse(stalled([30, 20, 10, 5, 4], 3))

    def test_flat_tail_is_stalled(self):
        self.assertTrue(stalled([30, 7, 7, 8, 7], 3))

    def test_too_few_passes(self):
        self.assertFalse(stalled([7, 7, 7], 3))

    def test_disabled(self):
        self.assertFalse(stalled([7] * 50, 0))


if __name__ == "__main__":
    unittest.main()
