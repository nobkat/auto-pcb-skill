"""Write a board's copper, keep-outs and design rules to JSON, for the scripts that run
without pcbnew (drc_gate.py, unrouted_report.py, grid_route.py).

  $(scripts/kicad_python.sh) scripts/board_dump.py board.kicad_pcb out/board.json

Everything is in mm, in the board's own coordinates. Net classes come from the .kicad_pro
next to the board; custom rules (.kicad_dru) are not read.

  layers     copper layers top to bottom; "routable" is false for power (plane) layers
  rules      board minimums: clearance, track width, via, hole and edge clearance
  nets       net -> {class, clearance, width, via, drill}
  pads       ref, num, net, copper layers, through-hole, outline polygon
  tracks     uuid, net, layer, ends, width, locked
  vias       uuid, net, position, diameter, drill, top/bottom layer, locked
  zones      copper zones: name, net, layer, filled polygons (empty until filled)
  keepouts   rule areas: name, layers, which items they forbid, outline
  outline    board outline polygons and their bounding box
"""

import json
import os
import sys

import pcbnew

T = pcbnew.ToMM


def chain(c) -> list:
    return [[round(T(c.CPoint(i).x), 4), round(T(c.CPoint(i).y), 4)] for i in range(c.PointCount())]


def polys(sps) -> list:
    return [chain(sps.Outline(i)) for i in range(sps.OutlineCount())]


def main(pcb_path: str, out_path: str) -> int:
    b = pcbnew.LoadBoard(pcb_path)
    ds = b.GetDesignSettings()
    ns = ds.m_NetSettings
    copper = list(b.GetEnabledLayers().CuStack())
    name = b.GetLayerName
    layers = [{"name": name(l), "routable": b.GetLayerType(l) != pcbnew.LT_POWER} for l in copper]

    nets = {}
    for n in b.GetNetInfo().NetsByName().values():
        nn = n.GetNetname()
        if not nn:
            continue
        nc = ns.GetEffectiveNetClass(nn)
        nets[nn] = {"class": nc.GetName(), "clearance": T(nc.GetClearance()),
                    "width": T(nc.GetTrackWidth()), "via": T(nc.GetViaDiameter()),
                    "drill": T(nc.GetViaDrill())}

    pads = []
    for fp in b.GetFootprints():
        for p in fp.Pads():
            on = [l for l in copper if p.IsOnLayer(l)]
            if not on and p.GetAttribute() != pcbnew.PAD_ATTRIB_NPTH:
                continue
            th = p.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH)
            ly = on[0] if on else copper[0]
            outline = polys(p.GetEffectivePolygon(ly, pcbnew.ERROR_INSIDE))
            c = p.GetPosition()
            drill = T(min(p.GetDrillSize().x, p.GetDrillSize().y)) if th else 0.0
            pads.append({"ref": fp.GetReference(), "num": p.GetNumber(), "net": p.GetNetname(),
                         "layers": [name(l) for l in on], "th": th, "npth":
                         p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH, "drill": drill,
                         "x": T(c.x), "y": T(c.y), "poly": outline[0] if outline else []})

    tracks, vias = [], []
    for t in b.GetTracks():
        if t.GetClass() == "PCB_VIA":
            c = t.GetPosition()
            vias.append({"uuid": t.m_Uuid.AsString(), "net": t.GetNetname(), "x": T(c.x), "y": T(c.y),
                         "d": T(t.GetWidth(t.TopLayer())), "drill": T(t.GetDrillValue()),
                         "top": name(t.TopLayer()), "bottom": name(t.BottomLayer()),
                         "locked": bool(t.IsLocked())})
        elif t.GetClass() == "PCB_TRACK":
            s, e = t.GetStart(), t.GetEnd()
            tracks.append({"uuid": t.m_Uuid.AsString(), "net": t.GetNetname(), "layer": name(t.GetLayer()),
                           "x1": T(s.x), "y1": T(s.y), "x2": T(e.x), "y2": T(e.y), "w": T(t.GetWidth()),
                           "locked": bool(t.IsLocked())})

    zones, keepouts = [], []
    for z in b.Zones():
        zl = [l for l in copper if z.IsOnLayer(l)]
        if z.GetIsRuleArea():
            keepouts.append({"name": z.GetZoneName(), "layers": [name(l) for l in zl],
                             "tracks": bool(z.GetDoNotAllowTracks()), "vias": bool(z.GetDoNotAllowVias()),
                             "pads": bool(z.GetDoNotAllowPads()),
                             "poly": polys(z.Outline())[0] if z.Outline().OutlineCount() else []})
            continue
        for l in zl:
            filled = polys(z.GetFilledPolysList(l)) if z.HasFilledPolysForLayer(l) else []
            zones.append({"name": z.GetZoneName(), "net": z.GetNetname(), "layer": name(l),
                          "filled": filled})

    ol = pcbnew.SHAPE_POLY_SET()
    b.GetBoardPolygonOutlines(ol, True)
    outline = polys(ol)
    bb = b.GetBoardEdgesBoundingBox()
    data = {
        "board": os.path.abspath(pcb_path),
        "layers": layers,
        "rules": {"clearance": T(ds.m_MinClearance), "width": T(ds.m_TrackMinWidth),
                  "via": T(ds.m_ViasMinSize), "drill": T(ds.m_MinThroughDrill),
                  "hole_clearance": T(ds.m_HoleClearance), "hole_to_hole": T(ds.m_HoleToHoleMin),
                  "edge_clearance": T(ds.m_CopperEdgeClearance)},
        "nets": nets, "pads": pads, "tracks": tracks, "vias": vias,
        "zones": zones, "keepouts": keepouts,
        "outline": {"polys": outline,
                    "bbox": [T(bb.GetLeft()), T(bb.GetTop()), T(bb.GetRight()), T(bb.GetBottom())]},
    }
    with open(out_path, "w") as f:
        json.dump(data, f)
    print(f"dumped {len(pads)} pads, {len(tracks)} tracks, {len(vias)} vias, {len(zones)} zone layers, "
          f"{len(keepouts)} keep-outs -> {out_path}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        raise SystemExit(2)
    code = main(sys.argv[1], sys.argv[2])
    sys.stdout.flush()
    os._exit(code)
