"""Small synthetic boards and DRC reports for the tests. Nothing here comes from a real board."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))


def square(x, y, h):
    return [[x - h, y - h], [x + h, y - h], [x + h, y + h], [x - h, y + h]]


def board(tracks=(), vias=(), pads=None, keepouts=(), zones=(), size=10.0):
    """A size x size mm two-layer board; net A has a pad at each side."""
    if pads is None:
        pads = [
            {"ref": "R1", "num": "1", "net": "A", "layers": ["F.Cu"], "th": False, "npth": False,
             "drill": 0, "x": 1.5, "y": size / 2, "poly": square(1.5, size / 2, 0.3)},
            {"ref": "R2", "num": "1", "net": "A", "layers": ["F.Cu"], "th": False, "npth": False,
             "drill": 0, "x": size - 1.5, "y": size / 2, "poly": square(size - 1.5, size / 2, 0.3)},
        ]
    cls = {"class": "Default", "clearance": 0.15, "width": 0.2, "via": 0.6, "drill": 0.3}
    return {
        "layers": [{"name": "F.Cu", "routable": True}, {"name": "B.Cu", "routable": True}],
        "rules": {"clearance": 0.15, "width": 0.15, "via": 0.5, "drill": 0.3, "hole_clearance": 0.25,
                  "hole_to_hole": 0.25, "edge_clearance": 0.3},
        "nets": {"A": dict(cls), "B": dict(cls), "GND": dict(cls)},
        "pads": pads, "tracks": list(tracks), "vias": list(vias),
        "zones": list(zones), "keepouts": list(keepouts),
        "outline": {"polys": [[[0, 0], [size, 0], [size, size], [0, size]]], "bbox": [0, 0, size, size]},
    }


def track(net, layer, x1, y1, x2, y2, w=0.2, locked=True, uuid=None):
    return {"uuid": uuid or f"t-{net}-{x1}-{y1}-{x2}-{y2}", "net": net, "layer": layer, "x1": x1, "y1": y1,
            "x2": x2, "y2": y2, "w": w, "locked": locked}


def pad_item(ref, num, net, x, y, layer="F.Cu"):
    return {"description": f"Pad {num} [{net}] of {ref} on {layer}", "pos": {"x": x, "y": y}, "uuid": f"p-{ref}-{num}"}


def unconnected(a, b):
    return {"items": [a, b]}
