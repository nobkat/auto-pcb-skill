"""Put grid_route.py's result on the board: rip up the nets it names, add the new tracks and
vias, refill the zones.

  $(scripts/kicad_python.sh) scripts/apply_routes.py board.kicad_pcb out/routes.json [--state out/grid_state.json]

Only unlocked copper of a ripped net is removed; fixed tracks stay. New tracks and vias take
the net's width and via size from routes.json (its net class) and are left unlocked, so a
later round may rip them up again. --state counts how often each net was ripped; grid_route.py
makes those nets dearer to rip next time. The board is saved in place.
"""

import argparse
import json
import os
import sys

import pcbnew


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("pcb")
    ap.add_argument("routes")
    ap.add_argument("--state")
    a = ap.parse_args()
    mm = pcbnew.FromMM
    b = pcbnew.LoadBoard(a.pcb)
    with open(a.routes) as f:
        data = json.load(f)
    state = {}
    if a.state and os.path.exists(a.state):
        with open(a.state) as f:
            state = json.load(f)
    rip = set(data.get("ripped", []))
    dead = [t for t in b.GetTracks() if t.GetNetname() in rip and not t.IsLocked()]
    for t in dead:
        b.Remove(t)
    for n in rip:
        state[n] = state.get(n, 0) + 1
    if a.state:
        with open(a.state, "w") as f:
            json.dump(state, f)
    copper = list(b.GetEnabledLayers().CuStack())
    layer = {b.GetLayerName(l): l for l in copper}
    added = 0
    for r in data.get("routes", []):
        net = b.FindNet(r["net"])
        if net is None:
            print(f"warning: no net {r['net']} on the board", file=sys.stderr)
            continue
        for s in r["segs"]:
            for p, q in zip(s["pts"][:-1], s["pts"][1:]):
                t = pcbnew.PCB_TRACK(b)
                t.SetStart(pcbnew.VECTOR2I(mm(p[0]), mm(p[1])))
                t.SetEnd(pcbnew.VECTOR2I(mm(q[0]), mm(q[1])))
                t.SetWidth(mm(r["width"]))
                t.SetLayer(layer[s["layer"]])
                t.SetNet(net)
                b.Add(t)
                added += 1
        for x, y in r["vias"]:
            v = pcbnew.PCB_VIA(b)
            v.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y)))
            v.SetDrill(mm(r["drill"]))
            v.SetWidth(mm(r["via"]))
            v.SetLayerPair(copper[0], copper[-1])
            v.SetNet(net)
            b.Add(v)
            added += 1
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    b.Save(a.pcb)
    print(f"ripped {len(dead)} item(s) of {len(rip)} net(s), added {added} track/via object(s)")
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
