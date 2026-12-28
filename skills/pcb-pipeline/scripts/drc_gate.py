"""Decide what to do after a DRC: done, route again, finish the rest, or stop.

  python3 scripts/drc_gate.py out/drc.json [--dump out/board.json] [--history out/route_history.json]
                              [--stage freerouting|grid] [--pre]

Reads the JSON report of `kicad-cli pcb drc --format json` and prints one JSON line:

  status            ok | unconnected | router_violations | design_violations
  unconnected       number of unconnected items, and the nets they belong to
  router_violations violations that touch copper the router drew (unlocked tracks and vias,
                    from --dump). Another route or rip-up can clear them
  design_violations the rest, counted by type. Rerouting does not fix these: stop and fix the
                    placement, the fixed tracks or the rules
  repeated          nets that were left unconnected in this run and the previous one
                    (--history). Routing again under the same conditions is a waste

With --pre (before routing) only the types that make the router give up silently count:
clearance between fixed items, shorts, solder mask bridges, hole and edge clearance.
Unconnected items are expected there.

Exit status: 0 ok, 3 unconnected only, 4 router violations (maybe with unconnected), 5 design
violations. Plain Python, no pcbnew.
"""

import argparse
import collections
import json
import re
import sys

NET = re.compile(r"\[([^\]]*)\]")
PRE_BLOCKING = {"clearance", "shorting_items", "solder_mask_bridge", "hole_clearance",
                "hole_to_hole", "copper_edge_clearance", "holes_co_located"}
# 配線の途中なら出て当然のもの。仕上がりの判定には使うが、ルータの線なら引き直しで消える
ROUTING_TYPES = {"track_dangling", "via_dangling"}
CODES = {"ok": 0, "unconnected": 3, "router_violations": 4, "design_violations": 5}


def item_net(item: dict) -> str:
    m = NET.search(item.get("description", ""))
    return m.group(1) if m else ""


def router_uuids(dump: dict) -> set:
    """uuids of copper the router may move: tracks and vias that are not locked."""
    return {t["uuid"] for t in dump.get("tracks", []) + dump.get("vias", []) if not t.get("locked")}


def classify(drc: dict, routed: set = frozenset(), pre: bool = False) -> dict:
    unconnected = drc.get("unconnected_items", [])
    nets = sorted({item_net(u["items"][0]) for u in unconnected if u.get("items")})
    router, design = [], collections.Counter()
    for v in drc.get("violations", []):
        kind = v.get("type", "?")
        if pre:
            if kind in PRE_BLOCKING:
                design[kind] += 1
            continue
        if any(i.get("uuid") in routed for i in v.get("items", [])):
            router.append({"type": kind, "uuids": [i["uuid"] for i in v["items"] if i.get("uuid") in routed],
                           "where": [[round(i["pos"]["x"], 3), round(i["pos"]["y"], 3)]
                                     for i in v.get("items", [])],
                           "nets": sorted({item_net(i) for i in v.get("items", [])
                                           if i.get("uuid") in routed} - {""})})
        else:
            design[kind] += 1
    if design:
        status = "design_violations"
    elif router:
        status = "router_violations"
    elif unconnected and not pre:
        status = "unconnected"
    else:
        status = "ok"
    return {"status": status, "unconnected": len(unconnected), "nets": nets,
            "router_violations": router, "design_violations": dict(design)}


def repeated(history: list, nets: list) -> list:
    """Nets left unconnected both now and in the previous attempt."""
    if not history:
        return []
    return sorted(set(history[-1].get("nets", [])) & set(nets))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("drc")
    ap.add_argument("--dump", help="board_dump.py output, to tell the router's copper from fixed copper")
    ap.add_argument("--history", help="JSON list of earlier attempts; this one is appended")
    ap.add_argument("--stage", default="freerouting")
    ap.add_argument("--pre", action="store_true", help="before routing")
    a = ap.parse_args()
    with open(a.drc) as f:
        drc = json.load(f)
    routed = set()
    if a.dump:
        with open(a.dump) as f:
            routed = router_uuids(json.load(f))
    r = classify(drc, routed, a.pre)
    if a.history:
        try:
            with open(a.history) as f:
                hist = json.load(f)
        except (OSError, ValueError):
            hist = []
        r["repeated"] = repeated([h for h in hist if h.get("stage") == a.stage], r["nets"])
        hist.append({"stage": a.stage, "status": r["status"], "unconnected": r["unconnected"],
                     "nets": r["nets"], "router_violations": len(r["router_violations"]),
                     "design_violations": r["design_violations"]})
        with open(a.history, "w") as f:
            json.dump(hist, f, indent=1)
    print(json.dumps(r))
    return CODES[r["status"]]


if __name__ == "__main__":
    sys.exit(main())
