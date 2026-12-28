"""Show where and why connections are left: one entry per unconnected item of the DRC.

  python3 scripts/unrouted_report.py out/drc.json out/board.json [out/unrouted.json]

out/board.json is written by board_dump.py from the same board the DRC ran on. For each
unconnected pair it gives:

  net, class, width, clearance
  ends      what each end is (pad ref and number, track, via), position, copper layers
  blockers  copper of other nets and keep-outs within reach of the straight line between the
            ends, per layer, nearest first. "fixed" means locked or a pad: rerouting cannot move it
  escape    per end: on how many of 8 directions a track can leave the end on each layer,
            looking only at fixed obstacles (pads, locked copper, keep-outs, other nets' zones)
  verdict   "enclosed": an end cannot get out on any layer it is on, past fixed copper alone.
            Rerouting does not help; move parts, loosen the class or add a fixed escape.
            "congested": the way is blocked mostly by the router's own copper. Ripping up the
            neighbourhood (grid_route.py) or another route can clear it.
            This is a heuristic on straight lines and fixed copper; read the blockers.

Plain Python, no pcbnew. Prints a short text summary and writes the JSON.
"""

import json
import math
import re
import sys

NET = re.compile(r"\[([^\]]*)\]")
LAYER = re.compile(r"on ([A-Za-z0-9_.]+\.Cu)(?: - ([A-Za-z0-9_.]+\.Cu))?")
PAD = re.compile(r"Pad (\S+) \[[^\]]*\] of (\S+)")
DIRS = [(math.cos(k * math.pi / 4), math.sin(k * math.pi / 4)) for k in range(8)]


def seg_dist(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def seg_seg_dist(a, b, c, d) -> float:
    """Shortest distance between segments ab and cd (0 when they cross)."""
    def cross(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
    d1, d2, d3, d4 = cross(c, d, a), cross(c, d, b), cross(a, b, c), cross(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 and d2 and d3 and d4:
        return 0.0
    return min(seg_dist(*a, *c, *d), seg_dist(*b, *c, *d), seg_dist(*c, *a, *b), seg_dist(*d, *a, *b))


def in_poly(x, y, pts) -> bool:
    inside, j = False, len(pts) - 1
    for i in range(len(pts)):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def poly_seg_dist(pts, a, b) -> float:
    if not pts:
        return 1e9
    if in_poly(a[0], a[1], pts) or in_poly(b[0], b[1], pts):
        return 0.0
    return min(seg_seg_dist(a, b, pts[i - 1], pts[i]) for i in range(len(pts)))


def copper_layers(dump) -> list:
    return [l["name"] for l in dump["layers"]]


def routable(dump) -> list:
    return [l["name"] for l in dump["layers"] if l["routable"]]


def via_layers(dump, v) -> list:
    names = copper_layers(dump)
    i, j = names.index(v["top"]), names.index(v["bottom"])
    return names[min(i, j):max(i, j) + 1]


def obstacles(dump):
    """Every piece of copper or keep-out as (kind, net, layers, fixed, geometry, label)."""
    allc = copper_layers(dump)
    for p in dump["pads"]:
        yield ("pad", p["net"], p["layers"] or allc, True, ("poly", p["poly"]),
               f"{p['ref']}.{p['num']}")
    for t in dump["tracks"]:
        yield ("track", t["net"], [t["layer"]], t["locked"],
               ("seg", (t["x1"], t["y1"]), (t["x2"], t["y2"]), t["w"] / 2), "")
    for v in dump["vias"]:
        yield ("via", v["net"], via_layers(dump, v), v["locked"], ("seg", (v["x"], v["y"]), (v["x"], v["y"]),
                                                                    v["d"] / 2), "")
    for z in dump["zones"]:
        for poly in z["filled"]:
            yield ("zone", z["net"], [z["layer"]], True, ("poly", poly), z["name"])
    for k in dump["keepouts"]:
        if k["tracks"] or k["vias"]:
            yield ("keepout", "", k["layers"], True, ("poly", k["poly"]), k["name"])


def dist_to(geom, a, b) -> float:
    if geom[0] == "seg":
        return max(0.0, seg_seg_dist(a, b, geom[1], geom[2]) - geom[3])
    return poly_seg_dist(geom[1], a, b)


def parse_end(item, dump) -> dict:
    desc = item.get("description", "")
    x, y = item["pos"]["x"], item["pos"]["y"]
    m = LAYER.search(desc)
    layers = []
    if m:
        names = copper_layers(dump)
        if m.group(2) and m.group(1) in names and m.group(2) in names:
            i, j = names.index(m.group(1)), names.index(m.group(2))
            layers = names[min(i, j):max(i, j) + 1]
        else:
            layers = [m.group(1)]
    end = {"what": desc.split(",")[0], "x": round(x, 3), "y": round(y, 3), "layers": layers}
    p = PAD.search(desc)
    if p:
        end["pad"] = f"{p.group(2)}.{p.group(1)}"
        if "PTH" in desc or not layers:
            end["layers"] = copper_layers(dump)
    return end


def escape(dump, net, end, reach, fixed_only=True) -> dict:
    """Free directions (of 8) per layer from an end, past fixed obstacles within `reach`."""
    out = {}
    obs = [o for o in obstacles(dump) if o[1] != net and (o[3] or not fixed_only)]
    for layer in end["layers"]:
        if layer not in routable(dump):
            continue
        here = [o for o in obs if layer in o[2]]
        free = 0
        for dx, dy in DIRS:
            a = (end["x"] + dx * 0.4, end["y"] + dy * 0.4)
            b = (end["x"] + dx * (0.4 + reach), end["y"] + dy * (0.4 + reach))
            if all(dist_to(o[4], a, b) > 0 for o in here):
                free += 1
        out[layer] = free
    return out


def report(drc: dict, dump: dict, top: int = 8) -> list:
    entries = []
    all_obs = list(obstacles(dump))
    for u in drc.get("unconnected_items", []):
        items = u.get("items", [])
        if len(items) < 2:
            continue
        m = NET.search(items[0].get("description", ""))
        net = m.group(1) if m else ""
        cls = dump["nets"].get(net, {})
        w, cl = cls.get("width", dump["rules"]["width"]), cls.get("clearance", dump["rules"]["clearance"])
        ends = [parse_end(i, dump) for i in items[:2]]
        a, b = (ends[0]["x"], ends[0]["y"]), (ends[1]["x"], ends[1]["y"])
        reach = w / 2 + cl
        blockers = {}
        for kind, onet, layers, fixed, geom, label in all_obs:
            if onet == net and kind != "keepout":
                continue
            d = dist_to(geom, a, b)
            if d > reach:
                continue
            for layer in layers:
                if layer in routable(dump):
                    blockers.setdefault(layer, []).append(
                        {"kind": kind, "net": onet, "fixed": fixed, "gap": round(d, 3),
                         **({"label": label} if label else {})})
        for layer in blockers:
            blockers[layer].sort(key=lambda o: o["gap"])
        esc = [escape(dump, net, e, max(1.0, 4 * reach)) for e in ends]
        enclosed = any(e and all(v == 0 for v in e.values()) for e in esc)
        router_share = [sum(1 for o in bl if not o["fixed"]) for bl in blockers.values()]
        verdict = "enclosed" if enclosed else ("congested" if blockers else "open")
        entries.append({
            "net": net, "class": cls.get("class"), "width": w, "clearance": cl,
            "length": round(math.hypot(b[0] - a[0], b[1] - a[1]), 2),
            "ends": ends, "escape": esc, "verdict": verdict,
            "router_copper_in_way": sum(router_share),
            "blockers": {k: {"count": len(v), "fixed": sum(1 for o in v if o["fixed"]), "nearest": v[:top]}
                         for k, v in blockers.items()},
        })
    return entries


def text(entries) -> str:
    lines = [f"{len(entries)} unconnected"]
    for e in entries:
        ends = " -> ".join(f"{x.get('pad', x['what'])} ({x['x']:.2f}, {x['y']:.2f}) {'/'.join(x['layers'])}"
                           for x in e["ends"])
        lines.append(f"  {e['net']} [{e['class']}] {e['length']} mm, {e['verdict']}: {ends}")
        for i, esc in enumerate(e["escape"]):
            if esc:
                lines.append(f"    end {i + 1} free directions: " + ", ".join(f"{k} {v}/8" for k, v in esc.items()))
        for layer, bl in e["blockers"].items():
            names = ", ".join(f"{o['kind']} {o.get('label') or o['net']}{'' if o['fixed'] else ' (router)'}"
                              for o in bl["nearest"][:4])
            lines.append(f"    {layer}: {bl['count']} in the way ({bl['fixed']} fixed): {names}")
    return "\n".join(lines)


def main(argv) -> int:
    if len(argv) not in (3, 4):
        print(__doc__, file=sys.stderr)
        return 2
    with open(argv[1]) as f:
        drc = json.load(f)
    with open(argv[2]) as f:
        dump = json.load(f)
    entries = report(drc, dump)
    print(text(entries))
    if len(argv) == 4:
        with open(argv[3], "w") as f:
            json.dump(entries, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
