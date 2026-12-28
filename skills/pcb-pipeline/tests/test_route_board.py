"""route_board.flow with the tools replaced by a script of DRC results. No KiCad, no Freerouting."""

import contextlib
import io
import os
import tempfile
import types
import unittest

import helpers  # noqa: F401
import route_board


def drc(unconnected=0, nets=(), router=(), design=None):
    status = "ok"
    if router:
        status = "router_violations"
    elif unconnected:
        status = "unconnected"
    return {"status": status, "unconnected": unconnected, "nets": list(nets),
            "router_violations": [{"type": "clearance", "nets": list(n)} for n in router],
            "design_violations": design or {}, "repeated": False}


class FakeRun:
    """Stands in for route_board.Run. Each DRC returns the next scripted result."""

    def __init__(self, results, zone_nets=()):
        self.dir = tempfile.mkdtemp()
        self.pcb = os.path.join(self.dir, "b.kicad_pcb")
        open(self.pcb, "w").close()
        self.results = list(results)
        self.zone_nets = set(zone_nets)
        self.calls = []
        self.history = []
        self.t0 = 0.0

    def path(self, name):
        return os.path.join(self.dir, name)

    def user(self, label, cmd):
        if cmd:
            self.calls.append(label)

    def py(self, label, script, *args, ok=(0,)):
        self.calls.append(label)
        return 0, ""

    def sh(self, label, cmd, ok=(0,), shell=False):
        self.calls.append(label)
        if label.startswith("Freerouting"):
            open(self.path("board.ses"), "w").close()
        return 0, ""

    def drc(self, label, name="drc.json", stage=None, pre=False):
        self.calls.append(label)
        open(self.path(name), "w").close()
        return self.results.pop(0) if self.results else drc()

    def rip(self, nets):
        ripped = set(nets) - self.zone_nets
        self.calls.append("rip " + ",".join(sorted(ripped)))
        return ripped

    def report(self):
        self.calls.append("report")


ARGS = types.SimpleNamespace(pre="pre-cmd {pcb}", post="post-cmd {pcb}", dsn_filter=None)


def flow(run, tries=2, retry_above=0, rounds=8):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = route_board.flow(run, ARGS, tries, retry_above, rounds)
    return code, out.getvalue()


class PreBeforeEveryFreerouting(unittest.TestCase):
    def test_second_run_gets_the_routing_keepouts_again(self):
        # post takes the routing-only keepouts off; the second DSN needs pre to put them back
        run = FakeRun([drc(), drc(30, ["A", "B"]), drc()])
        code, _ = flow(run)
        self.assertEqual(code, 0)
        first, second = run.calls.index("Freerouting #1"), run.calls.index("Freerouting #2")
        self.assertIn("pre", run.calls[first:second])
        self.assertLess(run.calls.index("pre", first), run.calls.index("DSN", first))


class ZoneNetViolations(unittest.TestCase):
    def test_stops_when_ripping_cannot_help(self):
        # Only GND and VBUS are in the violations, and both have zones: rip-up takes nothing off,
        # so the same DRC would come back every round
        stuck = drc(0, [], router=[("GND", "VBUS")])
        run = FakeRun([drc()] + [stuck] * 20, zone_nets={"GND", "VBUS"})
        code, out = flow(run)
        self.assertEqual(code, 5)
        self.assertLessEqual(sum(1 for c in run.calls if c.startswith("DRC")), 2)
        self.assertNotIn("grid round 1", run.calls)
        self.assertIn("GND", out)
        self.assertIn("zone", out)

    def test_router_nets_still_ripped(self):
        run = FakeRun([drc(), drc(0, [], router=[("SIG", "GND")]), drc()], zone_nets={"GND"})
        code, _ = flow(run)
        self.assertEqual(code, 0)
        self.assertIn("rip SIG", run.calls)


if __name__ == "__main__":
    unittest.main()
