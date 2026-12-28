import unittest

import helpers

try:
    import numpy  # noqa: F401
    from grid_route import run
except ImportError:   # KiCad's Python has no numpy: run with `uv run --with numpy`
    run = None


def drc_for_net_a(size=10.0):
    return {"unconnected_items": [helpers.unconnected(
        helpers.pad_item("R1", "1", "A", 1.5, size / 2), helpers.pad_item("R2", "1", "A", size - 1.5, size / 2))]}


@unittest.skipIf(run is None, "needs numpy")
class GridRoute(unittest.TestCase):
    def quiet(self, *_):
        pass

    def test_straight_on_the_pads_layer(self):
        res = run(helpers.board(), drc_for_net_a(), {}, self.quiet)
        r = res["routes"][0]
        self.assertEqual(r["vias"], [])
        self.assertEqual([s["layer"] for s in r["segs"]], ["F.Cu"])
        self.assertEqual(r["segs"][0]["pts"][0], (1.5, 5.0))
        self.assertEqual(r["width"], 0.2)            # from the net class

    def test_fixed_wall_sends_it_to_the_other_layer(self):
        wall = helpers.track("B", "F.Cu", 5, 0.5, 5, 9.5)
        r = run(helpers.board(tracks=[wall]), drc_for_net_a(), {}, self.quiet)["routes"][0]
        self.assertEqual(len(r["vias"]), 2)
        self.assertIn("B.Cu", [s["layer"] for s in r["segs"]])

    def test_keepout_on_the_other_layer_makes_it_fail(self):
        wall = helpers.track("B", "F.Cu", 5, 0.5, 5, 9.5)
        keep = {"name": "k", "layers": ["B.Cu"], "tracks": True, "vias": False, "pads": False,
                "poly": [[3, 0], [7, 0], [7, 10], [3, 10]]}
        res = run(helpers.board(tracks=[wall], keepouts=[keep]), drc_for_net_a(), {}, self.quiet)
        self.assertEqual(res["routes"], [])
        self.assertEqual(res["failed"][0]["net"], "A")

    def test_router_copper_is_ripped_up(self):
        walls = [helpers.track("B", layer, 5, 0.5, 5, 9.5, locked=False) for layer in ("F.Cu", "B.Cu")]
        res = run(helpers.board(tracks=walls), drc_for_net_a(), {}, self.quiet)
        self.assertEqual(res["ripped"], ["B"])
        self.assertEqual(res["routes"][0]["net"], "A")

    def test_zone_nets_are_never_ripped(self):
        walls = [helpers.track("GND", layer, 5, 0.5, 5, 9.5, locked=False) for layer in ("F.Cu", "B.Cu")]
        zone = {"name": "auto-pcb-post-gnd", "net": "GND", "layer": "B.Cu", "filled": []}
        res = run(helpers.board(tracks=walls, zones=[zone]), drc_for_net_a(), {}, self.quiet)
        self.assertEqual(res["ripped"], [])
        self.assertEqual(res["routes"], [])


if __name__ == "__main__":
    unittest.main()
