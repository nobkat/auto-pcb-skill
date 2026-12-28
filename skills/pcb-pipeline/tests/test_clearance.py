import unittest

import helpers  # noqa: F401
from clearance import Obstacles


class ViaFits(unittest.TestCase):
    def test_thin_track_between_old_sample_points(self):
        # A 0.15 mm track 0.33 mm from the via centre on another layer: a 0.6 mm via with
        # 0.15 mm clearance needs 0.3 + 0.075 + 0.15 = 0.525 mm
        obs = Obstacles()
        obs.segment("SIG", 0, 10.33, 20, 10.33, 0.075, "In2.Cu")
        self.assertFalse(obs.via_fits("GND", 10, 10, 0.3, 0.15))
        self.assertTrue(obs.via_fits("GND", 10, 9.4, 0.3, 0.15))

    def test_same_net_is_not_an_obstacle(self):
        obs = Obstacles()
        obs.segment("GND", 0, 10, 20, 10, 0.1, "In2.Cu")
        self.assertTrue(obs.via_fits("GND", 10, 10, 0.3, 0.15))

    def test_pads_and_vias(self):
        obs = Obstacles()
        obs.rect("A", 4.6, 4.6, 5.4, 5.4)
        obs.circle("B", 8, 8, 0.3)
        self.assertFalse(obs.via_fits("GND", 5.8, 5.0, 0.3, 0.15))   # 0.4 from the pad edge
        self.assertTrue(obs.via_fits("GND", 5.9, 5.0, 0.3, 0.15))    # 0.5 from it
        self.assertFalse(obs.via_fits("GND", 8.7, 8, 0.3, 0.15))     # 0.4 between the via rims
        self.assertTrue(obs.via_fits("GND", 8.8, 8, 0.3, 0.15))

    def test_long_track_seen_from_every_cell(self):
        obs = Obstacles(cell=1.0)
        obs.segment("SIG", 0, 0, 50, 50, 0.1)
        self.assertIsNotNone(obs.blocker("GND", 37.0, 37.2, 0.3, 0.15))


if __name__ == "__main__":
    unittest.main()
