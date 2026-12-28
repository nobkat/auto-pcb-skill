import unittest

import helpers
from unrouted_report import report, text


def drc_for_net_a(size=10.0):
    return {"unconnected_items": [helpers.unconnected(
        helpers.pad_item("R1", "1", "A", 1.5, size / 2), helpers.pad_item("R2", "1", "A", size - 1.5, size / 2))]}


class Report(unittest.TestCase):
    def test_router_copper_in_the_way_is_congestion(self):
        dump = helpers.board(tracks=[helpers.track("B", "F.Cu", 5, 1, 5, 9, locked=False)])
        e = report(drc_for_net_a(), dump)[0]
        self.assertEqual(e["net"], "A")
        self.assertEqual(e["ends"][0]["pad"], "R1.1")
        self.assertEqual(e["verdict"], "congested")
        self.assertEqual(e["blockers"]["F.Cu"]["count"], 1)
        self.assertEqual(e["blockers"]["F.Cu"]["fixed"], 0)

    def test_pad_boxed_in_by_fixed_copper_is_enclosed(self):
        walls = [helpers.track("B", "F.Cu", 0.8, 4.3, 2.2, 4.3), helpers.track("B", "F.Cu", 0.8, 5.7, 2.2, 5.7),
                 helpers.track("B", "F.Cu", 0.8, 4.3, 0.8, 5.7), helpers.track("B", "F.Cu", 2.2, 4.3, 2.2, 5.7)]
        e = report(drc_for_net_a(), helpers.board(tracks=walls))[0]
        self.assertEqual(e["escape"][0], {"F.Cu": 0})
        self.assertEqual(e["verdict"], "enclosed")
        self.assertIn("enclosed", text([e]))


if __name__ == "__main__":
    unittest.main()
