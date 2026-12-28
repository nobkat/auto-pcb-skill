"""Copper of other nets, for checking where a through via may go. No pcbnew: plain numbers in mm.

A through via touches every copper layer, so every track, via and pad of another net counts,
whatever its layer. The check is by distance (segment to point, rectangle to point), not by
sampling points, so a thin track that runs between sample points is still seen.
"""

import math


def seg_point_dist(ax, ay, bx, by, px, py) -> float:
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    cx, cy = ax + t * dx, ay + t * dy
    return math.hypot(px - cx, py - cy)


def rect_dist(r, x, y) -> float:
    dx = max(r[0] - x, 0.0, x - r[2])
    dy = max(r[1] - y, 0.0, y - r[3])
    return math.hypot(dx, dy)


class Obstacles:
    """Tracks, vias and pads, bucketed on a square grid so a lookup only sees what is near."""

    def __init__(self, cell: float = 2.0):
        self.cell = cell
        self.buckets = {}
        self.count = 0

    def _add(self, item, x0, y0, x1, y1):
        c = self.cell
        for i in range(int(math.floor(x0 / c)), int(math.floor(x1 / c)) + 1):
            for j in range(int(math.floor(y0 / c)), int(math.floor(y1 / c)) + 1):
                self.buckets.setdefault((i, j), []).append(item)
        self.count += 1

    def segment(self, net, ax, ay, bx, by, half_width, layer=""):
        self._add(("seg", net, layer, ax, ay, bx, by, half_width),
                  min(ax, bx) - half_width, min(ay, by) - half_width,
                  max(ax, bx) + half_width, max(ay, by) + half_width)

    def circle(self, net, x, y, r, layer="*"):
        self._add(("circle", net, layer, x, y, r), x - r, y - r, x + r, y + r)

    def rect(self, net, x0, y0, x1, y1, layer="*"):
        self._add(("rect", net, layer, x0, y0, x1, y1), x0, y0, x1, y1)

    @staticmethod
    def gap(item, x, y) -> float:
        """Distance from (x, y) to the copper edge of the item. Negative inside it."""
        kind = item[0]
        if kind == "seg":
            _, _, _, ax, ay, bx, by, hw = item
            return seg_point_dist(ax, ay, bx, by, x, y) - hw
        if kind == "circle":
            _, _, _, cx, cy, r = item
            return math.hypot(x - cx, y - cy) - r
        _, _, _, x0, y0, x1, y1 = item
        return rect_dist((x0, y0, x1, y1), x, y)

    def nearby(self, x, y, reach):
        c = self.cell
        seen = set()
        for i in range(int(math.floor((x - reach) / c)), int(math.floor((x + reach) / c)) + 1):
            for j in range(int(math.floor((y - reach) / c)), int(math.floor((y + reach) / c)) + 1):
                for item in self.buckets.get((i, j), ()):
                    if id(item) not in seen:
                        seen.add(id(item))
                        yield item

    def blocker(self, net, x, y, r, clearance):
        """The first item of another net closer than r + clearance to (x, y), or None."""
        need = r + clearance
        for item in self.nearby(x, y, need):
            if item[1] != net and self.gap(item, x, y) < need - 1e-9:
                return item
        return None

    def via_fits(self, net, x, y, r, clearance) -> bool:
        return self.blocker(net, x, y, r, clearance) is None
