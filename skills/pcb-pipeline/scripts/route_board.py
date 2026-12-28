"""Route a board until the DRC is clean, without wasted reruns: Freerouting first, then the
grid router on what is left, keeping everything that is already good.

  python3 scripts/route_board.py board.kicad_pcb out [--pre CMD] [--post CMD] [--dsn-filter CMD]

  1. pre      CMD (e.g. finish_board.py ... pre), unroute, then a DRC. Clearance, short, mask bridge,
              hole or edge problems among the fixed copper stop here: the router would give
              up on them silently (drc_gate.py --pre)
  2. route    unroute, DSN, Freerouting (route.py), SES, post CMD, DRC. The SES is deleted
              before every run and never imported when Freerouting wrote none. From the
              second run on, pre CMD runs again first: post took the routing-only keepouts
              off, and without them the DSN would let tracks onto the pours.
              Freerouting runs again only while more than ROUTE_RETRY_ABOVE (20) connections
              are left, the left nets changed since the previous run, and ROUTE_TRIES (2) allows
  3. grid     on the best Freerouting result: board_dump, grid_route, apply_routes, DRC, for
              up to GRID_ROUNDS (8) rounds. Stops early when two rounds in a row bring no fewer
              unconnected items
  4. finish   post CMD once more (pours and stitching around the new tracks), final DRC

Violations are told apart (drc_gate.py). Those that touch copper the router drew (unlocked)
are cleared by ripping that net up and letting the grid router draw it again. Nets with a
zone are never ripped (their stitching would go too), so when every net in those violations
has a zone, the run stops at once and names them instead of repeating the same DRC. Any other
violation stops the run with its types listed: rerouting cannot fix the placement, the fixed
copper or the rules. When connections are still left at the end, unrouted_report.py writes
out/unrouted.json and prints where each one is and what is in the way.

out/route_board.json records every step and how long it took. Exit status: 0 clean, 3
unconnected left, 5 violations that rerouting does not fix, 1 other failure.

Environment: KICAD_PYTHON, KICAD_CLI (found like the Makefile does), GRID_PYTHON (a python
with numpy; default `python3` if it has numpy, else `uv run --with numpy python3`), and the
ROUTE_* variables of route.py.
"""

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from drc_gate import classify, repeated, router_uuids  # noqa: E402


def kicad_python() -> str:
    if os.environ.get("KICAD_PYTHON"):
        return os.environ["KICAD_PYTHON"]
    return subprocess.run([os.path.join(HERE, "kicad_python.sh")], capture_output=True, text=True,
                          check=True).stdout.strip()


def kicad_cli() -> str:
    if os.environ.get("KICAD_CLI"):
        return os.environ["KICAD_CLI"]
    found = shutil.which("kicad-cli")
    if found:
        return found
    app = os.environ.get("KICAD_APP", "/Applications/KiCad/KiCad.app")
    return os.path.join(app, "Contents/MacOS/kicad-cli")


def grid_python() -> list:
    if os.environ.get("GRID_PYTHON"):
        return shlex.split(os.environ["GRID_PYTHON"])
    if subprocess.run([sys.executable, "-c", "import numpy"], capture_output=True).returncode == 0:
        return [sys.executable]
    if shutil.which("uv"):
        return ["uv", "run", "-q", "--with", "numpy", "python3"]
    raise SystemExit("grid_route.py needs numpy: set GRID_PYTHON to a python that has it, or install uv")


class Run:
    def __init__(self, pcb, out):
        self.pcb, self.out = os.path.abspath(pcb), os.path.abspath(out)
        os.makedirs(self.out, exist_ok=True)
        self.kp, self.cli = kicad_python(), kicad_cli()
        self.steps = []
        self.t0 = time.time()
        self.history = []

    def path(self, name):
        return os.path.join(self.out, name)

    def sh(self, label, cmd, ok=(0,), shell=False):
        t = time.time()
        r = subprocess.run(cmd, shell=shell, capture_output=True, text=True)
        out = "\n".join(l for l in (r.stdout + r.stderr).splitlines() if "wxApp" not in l)
        self.steps.append({"step": label, "seconds": round(time.time() - t, 1), "exit": r.returncode})
        print(f"[{time.time() - self.t0:7.1f}s] {label}: " + (out.strip().splitlines() or [""])[-1][:160])
        if r.returncode not in ok:
            print(out, file=sys.stderr)
            raise SystemExit(f"{label} failed (exit {r.returncode})")
        return r.returncode, out

    def py(self, label, script, *args, ok=(0,)):
        return self.sh(label, [self.kp, os.path.join(HERE, script), *args], ok)

    def user(self, label, cmd):
        if cmd:
            self.sh(label, cmd.replace("{pcb}", shlex.quote(self.pcb)), shell=True)

    def drc(self, label, name="drc.json", stage=None, pre=False):
        path = self.path(name)
        self.sh(label, [self.cli, "pcb", "drc", "--severity-error", "--format", "json", "-o", path, self.pcb])
        with open(path) as f:
            drc = json.load(f)
        routed = set()
        if not pre:
            self.py("dump", "board_dump.py", self.pcb, self.path("board.json"))
            with open(self.path("board.json")) as f:
                routed = router_uuids(json.load(f))
        r = classify(drc, routed, pre)
        if stage:
            r["repeated"] = repeated([h for h in self.history if h["stage"] == stage], r["nets"])
            self.history.append({"stage": stage, "unconnected": r["unconnected"], "nets": r["nets"],
                                 "status": r["status"]})
        print(f"          -> {r['status']}, {r['unconnected']} unconnected"
              + (f", router violations {len(r['router_violations'])}" if r["router_violations"] else "")
              + (f", other violations {r['design_violations']}" if r["design_violations"] else ""))
        return r

    def rip(self, nets) -> set:
        """Take the router's copper of these nets off, so the grid router draws them again.
        Nets with a zone (GND and the like) are left alone: their stitching would go too.
        Returns the nets that were ripped."""
        with open(self.path("board.json")) as f:
            nets = set(nets) - {z["net"] for z in json.load(f)["zones"]}
        if not nets:
            return set()
        with open(self.path("rip.json"), "w") as f:
            json.dump({"routes": [], "ripped": sorted(nets)}, f)
        self.py("rip " + ",".join(sorted(nets))[:60], "apply_routes.py", self.pcb, self.path("rip.json"))
        return nets

    def save(self):
        with open(self.path("route_board.json"), "w") as f:
            json.dump({"seconds": round(time.time() - self.t0, 1), "steps": self.steps,
                       "attempts": self.history}, f, indent=1)

    def report(self):
        self.py("dump", "board_dump.py", self.pcb, self.path("board.json"))
        self.sh("unrouted report", [sys.executable, os.path.join(HERE, "unrouted_report.py"),
                                    self.path("drc.json"), self.path("board.json"),
                                    self.path("unrouted.json")])
        _, text = self.sh("unrouted report (text)", [sys.executable, os.path.join(HERE, "unrouted_report.py"),
                                                     self.path("drc.json"), self.path("board.json")])
        print(text)


def router_nets(r) -> set:
    return {n for v in r["router_violations"] for n in v["nets"]}


def rip_or_stop(run, r) -> bool:
    """Rip the nets of the router's violations. False when there was nothing to rip: every net
    in them has a zone, so rerouting cannot clear them and the same DRC would come back."""
    if run.rip(router_nets(r)):
        return True
    kinds = sorted({v.get("type", "?") for v in r["router_violations"]})
    nets = sorted(router_nets(r))
    print(f"stop: {len(r['router_violations'])} violation(s) ({', '.join(kinds)}) are only between nets "
          f"with a zone ({', '.join(nets)}). Rip-up leaves zone nets alone, so rerouting cannot clear "
          "them. Look at what post adds on those nets (stitching vias, pours) and at the zones in "
          "out/drc.json")
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("pcb")
    ap.add_argument("out")
    ap.add_argument("--pre", help="shell command run first; {pcb} is the board")
    ap.add_argument("--post", help="shell command run after each SES import and at the end")
    ap.add_argument("--dsn-filter", help="shell command turning {in} into {out} before routing")
    a = ap.parse_args()
    tries = int(os.environ.get("ROUTE_TRIES", "2"))
    retry_above = int(os.environ.get("ROUTE_RETRY_ABOVE", "20"))
    rounds = int(os.environ.get("GRID_ROUNDS", "8"))
    run = Run(a.pcb, a.out)
    try:
        return flow(run, a, tries, retry_above, rounds)
    finally:
        run.save()


def flow(run, a, tries, retry_above, rounds) -> int:
    run.user("pre", a.pre)
    run.py("unroute", "unroute.py", run.pcb)   # 前回の配線が残っていると、配線前の DRC が意味をなさない
    r = run.drc("DRC before routing", "drc_pre.json", pre=True)
    if r["design_violations"]:
        print(f"stop: fix these before routing: {r['design_violations']} (out/drc_pre.json)")
        return 5

    pro = os.path.splitext(run.pcb)[0] + ".kicad_pro"
    best, last = None, None
    for i in range(1, tries + 1):
        if i > 1:
            run.user("pre", a.pre)   # post took the routing-only keepouts off; the DSN needs them
        run.py("unroute", "unroute.py", run.pcb)
        dsn = run.path("board.dsn")
        run.py("DSN", "export_dsn.py", run.pcb, dsn)
        if a.dsn_filter:
            run.sh("DSN filter", a.dsn_filter.replace("{in}", shlex.quote(dsn))
                   .replace("{out}", shlex.quote(run.path("board_r.dsn"))), shell=True)
            dsn = run.path("board_r.dsn")
        ses = run.path("board.ses")
        cmd = [sys.executable, os.path.join(HERE, "route.py"), dsn, ses]
        if os.path.exists(pro):
            cmd += ["--board", pro]
        code, _ = run.sh(f"Freerouting #{i}", cmd, ok=(0, 1))
        if code != 0 or not os.path.exists(ses):
            run.history.append({"stage": "freerouting", "unconnected": None, "nets": [], "status": "no session"})
            continue
        run.py("SES", "import_ses.py", run.pcb, ses)
        run.user("post", a.post)
        r = run.drc(f"DRC after Freerouting #{i}", stage="freerouting")
        if r["design_violations"]:
            print(f"stop: violations rerouting does not fix: {r['design_violations']} (out/drc.json)")
            return 5
        if r["router_violations"]:
            if not rip_or_stop(run, r):
                return 5
            r = run.drc("DRC after rip-up", stage="freerouting-rip")
        shutil.copy(run.pcb, run.path(f"freerouting_{i}.kicad_pcb"))
        shutil.copy(run.path("drc.json"), run.path(f"freerouting_{i}.drc.json"))
        last = i
        if best is None or r["unconnected"] < best[1]:
            best = (i, r["unconnected"], r)
        if r["status"] == "ok":
            break
        if r["unconnected"] <= retry_above or r.get("repeated"):
            break                         # 残りは格子ルータで引く。全部引き直すより速い
    if best is None:
        print("stop: Freerouting wrote no session file in any run (out/router.log)")
        return 1
    if best[0] == last:
        r = best[2]
    else:
        shutil.copy(run.path(f"freerouting_{best[0]}.kicad_pcb"), run.pcb)
        r = run.drc("DRC on the best Freerouting result")
    stale = 0
    state = run.path("grid_state.json")
    if os.path.exists(state):
        os.remove(state)
    for k in range(1, rounds + 1):
        if r["status"] == "ok":
            break
        if r["design_violations"]:
            print(f"stop: violations rerouting does not fix: {r['design_violations']}")
            return 5
        if r["router_violations"]:
            if not rip_or_stop(run, r):
                return 5
            r = run.drc("DRC after rip-up", stage="grid-rip")
            continue
        before = r["unconnected"]
        run.sh(f"grid round {k}", grid_python() + [os.path.join(HERE, "grid_route.py"), run.path("board.json"),
                                                  run.path("drc.json"), run.path("routes.json"), "--state", state])
        run.py("apply", "apply_routes.py", run.pcb, run.path("routes.json"), "--state", state)
        r = run.drc(f"DRC after grid round {k}", stage="grid")
        stale = stale + 1 if r["unconnected"] >= before else 0
        if stale >= 2:
            break

    if r["status"] == "ok" and a.post:
        run.user("post (final)", a.post)
        r = run.drc("final DRC", stage="final")
    if r["status"] == "ok":
        print(f"done in {time.time() - run.t0:.0f} s: DRC clean")
        return 0
    if r["design_violations"] or r["router_violations"]:
        print(f"stop: violations left: {r['design_violations'] or r['router_violations']}")
        return 5
    run.report()
    print(f"stop: {r['unconnected']} unconnected left, see out/unrouted.json")
    return 3


if __name__ == "__main__":
    sys.exit(main())
