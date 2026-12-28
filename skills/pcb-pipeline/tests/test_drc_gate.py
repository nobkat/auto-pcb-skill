import unittest

import helpers
from drc_gate import classify, repeated, router_uuids


def violation(kind, *items):
    return {"type": kind, "items": list(items)}


def item(desc, uuid, x=1.0, y=1.0):
    return {"description": desc, "uuid": uuid, "pos": {"x": x, "y": y}}


class Classify(unittest.TestCase):
    def setUp(self):
        self.dump = helpers.board(tracks=[helpers.track("A", "F.Cu", 1, 1, 2, 1, locked=False, uuid="r1"),
                                          helpers.track("B", "F.Cu", 1, 2, 2, 2, locked=True, uuid="f1")])
        self.routed = router_uuids(self.dump)

    def test_router_uuids_are_the_unlocked_ones(self):
        self.assertEqual(self.routed, {"r1"})

    def test_clean(self):
        self.assertEqual(classify({"violations": [], "unconnected_items": []}, self.routed)["status"], "ok")

    def test_unconnected_only(self):
        drc = {"violations": [], "unconnected_items": [helpers.unconnected(
            helpers.pad_item("R1", "1", "A", 1, 1), helpers.pad_item("R2", "1", "A", 9, 1))]}
        r = classify(drc, self.routed)
        self.assertEqual((r["status"], r["unconnected"], r["nets"]), ("unconnected", 1, ["A"]))

    def test_violation_on_router_copper_can_be_ripped(self):
        drc = {"violations": [violation("clearance", item("Track [A] on F.Cu", "r1"),
                                        item("Pad 1 [B] of R3 on F.Cu", "p3"))], "unconnected_items": []}
        r = classify(drc, self.routed)
        self.assertEqual(r["status"], "router_violations")
        self.assertEqual(r["router_violations"][0]["nets"], ["A"])   # only the router's net

    def test_violation_between_fixed_items_stops(self):
        drc = {"violations": [violation("clearance", item("Track [B] on F.Cu", "f1"),
                                        item("Pad 1 [A] of R1 on F.Cu", "p1")),
                              violation("clearance", item("Track [A] on F.Cu", "r1"))],
               "unconnected_items": []}
        r = classify(drc, self.routed)
        self.assertEqual(r["status"], "design_violations")
        self.assertEqual(r["design_violations"], {"clearance": 1})

    def test_pre_ignores_what_routing_will_fix(self):
        drc = {"violations": [violation("via_dangling", item("Via [GND] on F.Cu - B.Cu", "v1")),
                              violation("items_not_allowed", item("Track [B] on F.Cu", "f1"))],
               "unconnected_items": [helpers.unconnected(
                   helpers.pad_item("R1", "1", "A", 1, 1), helpers.pad_item("R2", "1", "A", 9, 1))]}
        self.assertEqual(classify(drc, pre=True)["status"], "ok")
        drc["violations"].append(violation("shorting_items", item("Track [B] on F.Cu", "f1")))
        self.assertEqual(classify(drc, pre=True)["design_violations"], {"shorting_items": 1})


class Repeated(unittest.TestCase):
    def test_same_net_twice(self):
        self.assertEqual(repeated([{"nets": ["A", "B"]}], ["B", "C"]), ["B"])

    def test_first_attempt(self):
        self.assertEqual(repeated([], ["A"]), [])


if __name__ == "__main__":
    unittest.main()
