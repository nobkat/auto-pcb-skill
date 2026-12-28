"""Route the connections the DRC still reports as unconnected, on a grid, keeping the rest.

  python3 scripts/grid_route.py out/board.json out/drc.json out/routes.json [--state out/grid_state.json]

Needs numpy. KiCad's bundled Python has none and is left alone: run this with any other
python3 that has it, e.g. `uv run --with numpy python3 scripts/grid_route.py ...`.
board_dump.py writes the first input, `kicad-cli pcb drc --format json` the second, and
apply_routes.py puts the result on the board.

How it works
  * Obstacles go on a grid (GRID_RES, default 0.05 mm) per routable copper layer, plus one
    for vias. Each one is grown by the clearance of its own net class or of the net being
    routed, whichever is larger, plus half the routed track (or via) width. So the search only
    has to keep the track's centre line on free cells. Widths, clearances and via sizes come
    from the net classes; the edge clearance and layers from the board
  * Fixed: pads, locked tracks and vias, keep-outs, other nets' zones on routable layers
    (except the pours added after routing, auto-pcb-post-*, which are refilled), the edge.
    Soft: everything the router drew. A soft cell can be crossed at a price
  * Each unconnected pair, shortest first, is joined by A* between the two pieces of copper
    it names (the whole connected piece, not just the point the DRC reports). When no path
    exists on free cells, it searches again through soft cells and rips up the nets it
    crossed. Those come back as unconnected in the next round. A net ripped often gets
    expensive to rip again (--state), so the rounds do not chase each other forever
  * Nothing is locked: a later round may rip up what this one drew

Run it in rounds with a DRC in between (route_board.py does): dump, grid_route, apply_routes,
DRC, until nothing is unconnected or a round brings no progress.
"""

import argparse
import heapq
import json
import math
import os
import re
import sys

import numpy as np

RES = float(os.environ.get("GRID_RES", "0.05"))
SLACK = RES * 0.7            # 格子に丸めた分の余裕
VIA_COST = float(os.environ.get("GRID_VIA_COST", "40"))
SOFT_COST = 6.0              # 剥がせる線の上を通る 1 セルあたりの追加コスト
MAX_EXPAND = int(os.environ.get("GRID_MAX_EXPAND", "4000000"))
MARGIN = 15.0                # 探索窓を端点の外接矩形からこれだけ広げる (mm)
POST = "auto-pcb-post-"
NET = re.compile(r"\[([^\]]*)\]")
LAYER = re.compile(r"on ([A-Za-z0-9_.]+\.Cu)")
DIRS = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, 1.4142), (1, -1, 1.4142),
        (-1, 1, 1.4142), (-1, -1, 1.4142)]


# ------------------------------------------------------------------ geometry on the grid
class Grid:
    def __init__(self, bbox):
        self.x0, self.y0 = bbox[0], bbox[1]
        self.W = int(math.ceil((bbox[2] - bbox[0]) / RES)) + 1
        self.H = int(math.ceil((bbox[3] - bbox[1]) / RES)) + 1

    def cell(self, x, y):
        return int(round((x - self.x0) / RES)), int(round((y - self.y0) / RES))

    def xy(self, i, j):
        return self.x0 + i * RES, self.y0 + j * RES

    def window(self, x1, y1, x2, y2):
        a = max(0, int(math.ceil((x1 - self.x0) / RES - 1e-9)))
        b = min(self.W, int(math.floor((x2 - self.x0) / RES + 1e-9)) + 1)
        c = max(0, int(math.ceil((y1 - self.y0) / RES - 1e-9)))
        d = min(self.H, int(math.floor((y2 - self.y0) / RES + 1e-9)) + 1)
        return a, b, c, d

    def capsule(self, ax, ay, bx, by, r):
        """Cells whose centre is within r of segment ab: (window, bool mask) or None."""
        a, b, c, d = self.window(min(ax, bx) - r, min(ay, by) - r, max(ax, bx) + r, max(ay, by) + r)
        if a >= b or c >= d:
            return None
        xs = self.x0 + np.arange(a, b) * RES
        ys = self.y0 + np.arange(c, d) * RES
        X, Y = np.meshgrid(xs, ys)
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        if L2 == 0:
            D2 = (X - ax) ** 2 + (Y - ay) ** 2
        else:
            t = np.clip(((X - ax) * dx + (Y - ay) * dy) / L2, 0.0, 1.0)
            D2 = (X - ax - t * dx) ** 2 + (Y - ay - t * dy) ** 2
        return (a, b, c, d), D2 <= r * r

    def polygon(self, pts, r):
        """Cells inside the polygon or within r of its outline, as a list of (window, mask)."""
        out = []
        if len(pts) < 3:
            return out
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        a, b, c, d = self.window(min(xs), min(ys), max(xs), max(ys))
        if a < b and c < d:
            mask = np.zeros((d - c, b - a), bool)
            cx = self.x0 + np.arange(a, b) * RES
            P = np.array(pts, float)
            Q = np.roll(P, -1, axis=0)
            for row in range(c, d):
                y = self.y0 + row * RES
                cross = (P[:, 1] > y) != (Q[:, 1] > y)
                if not cross.any():
                    continue
                p, q = P[cross], Q[cross]
                xi = np.sort(p[:, 0] + (y - p[:, 1]) * (q[:, 0] - p[:, 0]) / (q[:, 1] - p[:, 1]))
                for k in range(0, len(xi) - 1, 2):
                    mask[row - c] |= (cx >= xi[k]) & (cx <= xi[k + 1])
            out.append(((a, b, c, d), mask))
        if r > 0:
            for i in range(len(pts)):
                m = self.capsule(pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1], r)
                if m:
                    out.append(m)
        return out


class Layers:
    """Obstacle maps for one routing profile (track width, clearance, via size).

    hard[k]: 0 free, n>0 copper of net n (free for n itself), -1 blocked for everyone.
    sa/sb/many: up to two soft nets per cell, more counts as many; cost: price of crossing.
    k indexes the routable layers; the last map is for vias."""

    def __init__(self, grid, nlayers, width, clearance, via):
        self.g, self.n = grid, nlayers
        self.w, self.cl, self.via = width, clearance, via
        shape = (grid.H, grid.W)
        self.hard = [np.zeros(shape, np.int16) for _ in range(nlayers + 1)]
        self.sa = [np.zeros(shape, np.int16) for _ in range(nlayers + 1)]
        self.sb = [np.zeros(shape, np.int16) for _ in range(nlayers + 1)]
        self.many = [np.zeros(shape, bool) for _ in range(nlayers + 1)]
        self.cost = [np.zeros(shape, np.float32) for _ in range(nlayers + 1)]

    def grow(self, k, other_cl):
        own = self.via / 2 if k == self.n else self.w / 2
        return own + max(self.cl, other_cl) + SLACK

    def put(self, k, win_mask, n, soft=False, price=0.0):
        (a, b, c, d), m = win_mask
        if not soft:
            r = self.hard[k][c:d, a:b]
            if n < 0:
                r[m] = -1
            else:
                r[m] = np.where((r[m] == 0) | (r[m] == n), n, -1)
            return
        self.cost[k][c:d, a:b][m] += np.float32(price)
        A, B, Mn = self.sa[k][c:d, a:b], self.sb[k][c:d, a:b], self.many[k][c:d, a:b]
        isA, isB, freeA = (A == n) & m, (B == n) & m, (A == 0) & m
        A[freeA] = n
        toB = m & ~freeA & ~isA & ~isB & (B == 0)
        B[toB] = n
        Mn |= m & ~freeA & ~isA & ~isB & ~toB


# ------------------------------------------------------------------ the board
class Board:
    def __init__(self, dump, state):
        self.d = dump
        self.names = [l["name"] for l in dump["layers"]]
        self.route_layers = [l["name"] for l in dump["layers"] if l["routable"]]
        self.L = {n: i for i, n in enumerate(self.route_layers)}
        self.grid = Grid(dump["outline"]["bbox"])
        self.rules = dump["rules"]
        self.ids = {"": 0}
        self.inv = {0: ""}
        self.state = state
        self.profiles = {}
        self.new = []                      # この回で引いた線
        self.soft = []                     # 剥がせる線とビア (どのネットを剥がすかの判定用)
        self.ripped = set()
        # ベタのあるネット (GND など) の線とビアは剥がさない。ステッチングまで消えてしまう
        self.zone_nets = {z["net"] for z in dump["zones"] if z["net"]}
        self.layer_cost = [1.0 if i in (0, len(self.route_layers) - 1) else 1.3
                           for i in range(len(self.route_layers))]

    def nid(self, net):
        if net not in self.ids:
            self.ids[net] = len(self.ids)
            self.inv[self.ids[net]] = net
        return self.ids[net]

    def cls(self, net):
        c = self.d["nets"].get(net)
        if c:
            return c
        r = self.rules
        return {"width": max(r["width"], 0.15), "clearance": max(r["clearance"], 0.15),
                "via": max(r["via"], 0.5), "drill": max(r["drill"], 0.3)}

    def price(self, net):
        c = self.state.get(net, 0)
        return SOFT_COST * (1 + c * c)

    def via_span(self, v):
        i, j = self.names.index(v["top"]), self.names.index(v["bottom"])
        return [n for n in self.names[min(i, j):max(i, j) + 1] if n in self.L]

    def profile(self, net):
        c = self.cls(net)
        key = (round(c["width"], 4), round(c["clearance"], 4), round(c["via"], 4))
        if key not in self.profiles:
            self.profiles[key] = self.build(*key)
        return self.profiles[key]

    def invalidate(self):
        self.profiles = {}

    # 障害物を塗る -------------------------------------------------------------
    def build(self, width, clearance, via):
        g, n = self.grid, len(self.route_layers)
        m = Layers(g, n, width, clearance, via)
        self.paint_edge(m)
        for k in self.d["keepouts"]:
            if not k["poly"]:
                continue
            for layer in k["layers"]:
                if k["tracks"] and layer in self.L:
                    for wm in g.polygon(k["poly"], m.grow(self.L[layer], 0)):
                        m.put(self.L[layer], wm, -1)
            if k["vias"] and k["layers"]:
                for wm in g.polygon(k["poly"], m.grow(n, 0)):
                    m.put(n, wm, -1)
        for p in self.d["pads"]:
            net = self.nid(p["net"]) if p["net"] else -1
            ocl = self.cls(p["net"])["clearance"] if p["net"] else self.rules["clearance"]
            layers = p["layers"] or self.names
            for layer in layers:
                if layer in self.L:
                    for wm in g.polygon(p["poly"], m.grow(self.L[layer], ocl)):
                        m.put(self.L[layer], wm, net)
            # ビアは穴のある層すべてを貫くので、どの層のパッドもビアの障害物
            grow = m.grow(n, ocl) + (self.rules["hole_clearance"] if p["th"] else 0.0)
            for wm in g.polygon(p["poly"], grow):
                m.put(n, wm, net)
        for z in self.d["zones"]:
            if z["layer"] not in self.L or (z["name"] or "").startswith(POST) or not z["net"]:
                continue
            ocl = self.cls(z["net"])["clearance"]
            for poly in z["filled"]:
                for wm in g.polygon(poly, m.grow(self.L[z["layer"]], ocl)):
                    m.put(self.L[z["layer"]], wm, self.nid(z["net"]))
        for t in self.d["tracks"]:
            soft = not t["locked"] and t["net"] not in self.zone_nets
            if soft and t["net"] in self.ripped:
                continue
            self.paint_track(m, t["net"], t["layer"], t["x1"], t["y1"], t["x2"], t["y2"], t["w"], soft)
        for v in self.d["vias"]:
            soft = not v["locked"] and v["net"] not in self.zone_nets
            if soft and v["net"] in self.ripped:
                continue
            self.paint_via(m, v["net"], v["x"], v["y"], v["d"], self.via_span(v), soft)
        for r in self.new:
            if r["net"] in self.ripped:
                continue
            c = self.cls(r["net"])
            for s in r["segs"]:
                for p, q in zip(s["pts"][:-1], s["pts"][1:]):
                    self.paint_track(m, r["net"], s["layer"], p[0], p[1], q[0], q[1], c["width"], True)
            for x, y in r["vias"]:
                self.paint_via(m, r["net"], x, y, c["via"], self.route_layers, True)
        return m

    def paint_edge(self, m):
        g = self.grid
        e = self.rules["edge_clearance"]
        inside = np.zeros((g.H, g.W), bool)
        for poly in self.d["outline"]["polys"]:
            for (a, b, c, d), mask in g.polygon(poly, 0)[:1]:
                inside[c:d, a:b] ^= mask
        for k in range(m.n + 1):
            m.hard[k][~inside] = -1
            grow = (m.via / 2 if k == m.n else m.w / 2) + e + SLACK
            for poly in self.d["outline"]["polys"]:
                for i in range(len(poly)):
                    wm = g.capsule(poly[i - 1][0], poly[i - 1][1], poly[i][0], poly[i][1], grow)
                    if wm:
                        m.put(k, wm, -1)

    def paint_track(self, m, net, layer, x1, y1, x2, y2, w, soft):
        if layer not in self.L:
            return
        n, k = self.nid(net), self.L[layer]
        ocl = self.cls(net)["clearance"]
        wm = self.grid.capsule(x1, y1, x2, y2, w / 2 + m.grow(k, ocl))
        if wm:
            m.put(k, wm, n, soft, self.price(net))
        wm = self.grid.capsule(x1, y1, x2, y2, w / 2 + m.grow(m.n, ocl))
        if wm:
            m.put(m.n, wm, n, soft, self.price(net))

    def paint_via(self, m, net, x, y, d, span, soft):
        n = self.nid(net)
        ocl = self.cls(net)["clearance"]
        for layer in span:
            k = self.L[layer]
            wm = self.grid.capsule(x, y, x, y, d / 2 + m.grow(k, ocl))
            if wm:
                m.put(k, wm, n, soft, self.price(net))
        hole = max(self.rules["hole_to_hole"], self.rules["hole_clearance"])
        wm = self.grid.capsule(x, y, x, y, d / 2 + max(m.grow(m.n, ocl), m.via / 2 + hole + SLACK))
        if wm:
            m.put(m.n, wm, n, soft, self.price(net))

    def add_soft(self, net, segs, vias, width, via):
        for s in segs:
            for p, q in zip(s["pts"][:-1], s["pts"][1:]):
                self.soft.append(dict(kind="t", net=net, x1=p[0], y1=p[1], x2=q[0], y2=q[1], w=width,
                                      layers=[s["layer"]]))
        for x, y in vias:
            self.soft.append(dict(kind="v", net=net, x=x, y=y, d=via, layers=list(self.route_layers)))

    def collect_soft(self):
        self.soft = []
        for t in self.d["tracks"]:
            if (not t["locked"] and t["net"] not in self.ripped and t["layer"] in self.L
                    and t["net"] not in self.zone_nets):
                self.soft.append(dict(kind="t", net=t["net"], x1=t["x1"], y1=t["y1"], x2=t["x2"], y2=t["y2"],
                                      w=t["w"], layers=[t["layer"]]))
        for v in self.d["vias"]:
            if not v["locked"] and v["net"] not in self.ripped and v["net"] not in self.zone_nets:
                self.soft.append(dict(kind="v", net=v["net"], x=v["x"], y=v["y"], d=v["d"],
                                      layers=self.via_span(v)))
        for r in self.new:
            if r["net"] not in self.ripped:
                c = self.cls(r["net"])
                self.add_soft(r["net"], r["segs"], r["vias"], c["width"], c["via"])

    # 端点の銅 -------------------------------------------------------------------
    def island(self, net, x, y, layers):
        """Points (layer, x, y) on the piece of net copper nearest to (x, y), all of it."""
        objs = []
        for t in self.d["tracks"]:
            if t["net"] == net and t["layer"] in self.L and not (not t["locked"] and net in self.ripped):
                objs.append(("t", t, {t["layer"]}))
        for v in self.d["vias"]:
            if v["net"] == net and not (not v["locked"] and net in self.ripped):
                objs.append(("v", v, set(self.via_span(v))))
        for p in self.d["pads"]:
            if p["net"] == net and p["poly"]:
                xs = [q[0] for q in p["poly"]]
                ys = [q[1] for q in p["poly"]]
                pad = dict(p, box=(min(xs), min(ys), max(xs), max(ys)))
                objs.append(("p", pad, {l for l in (p["layers"] or self.names) if l in self.L}))
        for r in self.new:
            if r["net"] == net and net not in self.ripped:
                w = self.cls(net)["width"]
                for s in r["segs"]:
                    for a, b in zip(s["pts"][:-1], s["pts"][1:]):
                        objs.append(("t", dict(x1=a[0], y1=a[1], x2=b[0], y2=b[1], w=w), {s["layer"]}))
                for vx, vy in r["vias"]:
                    objs.append(("v", dict(x=vx, y=vy, d=self.cls(net)["via"]), set(self.route_layers)))

        def pts(o):
            k, it, _ = o
            if k == "t":
                return [(it["x1"], it["y1"]), (it["x2"], it["y2"])]
            if k == "v":
                return [(it["x"], it["y"])]
            return [(it["x"], it["y"])]

        def touch(o1, o2):
            if not (o1[2] & o2[2]):
                return False
            for (k1, i1, _), (k2, i2, _) in ((o1, o2), (o2, o1)):
                for px, py in pts((k1, i1, None)):
                    if k2 == "t" and seg_dist(px, py, i2) < 0.02 + i2["w"] / 2:
                        return True
                    if k2 == "v" and math.hypot(px - i2["x"], py - i2["y"]) < i2["d"] / 2:
                        return True
                    if k2 == "p":
                        b = i2["box"]
                        if b[0] - 0.01 <= px <= b[2] + 0.01 and b[1] - 0.01 <= py <= b[3] + 0.01:
                            return True
            return False

        best, bd = None, 1e9
        for i, o in enumerate(objs):
            if not (o[2] & set(layers)):
                continue
            for px, py in pts(o):
                dd = math.hypot(px - x, py - y)
                if dd < bd:
                    best, bd = i, dd
        out = [(l, x, y) for l in layers]
        if best is None:
            return out
        seen, stack = {best}, [best]
        while stack:
            i = stack.pop()
            for j, o in enumerate(objs):
                if j not in seen and touch(objs[i], o):
                    seen.add(j)
                    stack.append(j)
        for i in seen:
            for px, py in pts(objs[i]):
                for l in objs[i][2]:
                    out.append((l, px, py))
        return out


def seg_dist(px, py, it):
    vx, vy = it["x2"] - it["x1"], it["y2"] - it["y1"]
    L2 = vx * vx + vy * vy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - it["x1"]) * vx + (py - it["y1"]) * vy) / L2))
    return math.hypot(px - (it["x1"] + t * vx), py - (it["y1"] + t * vy))


# ------------------------------------------------------------------ search
def route(bd, net, a_end, b_end, rip):
    m = bd.profile(net)
    g, n, nl = bd.grid, bd.nid(net), len(bd.route_layers)
    S = bd.island(net, *a_end)
    G = bd.island(net, *b_end)
    allx = [p[1] for p in S + G]
    ally = [p[2] for p in S + G]
    x0, x1, y0, y1 = (*g.window(min(allx) - MARGIN, min(ally) - MARGIN,
                                max(allx) + MARGIN, max(ally) + MARGIN),)
    ww, hh = x1 - x0, y1 - y0
    win = (slice(y0, y1), slice(x0, x1))
    free, pen = [], []
    for k in range(nl + 1):
        h = m.hard[k][win]
        ok = (h == 0) | (h == n)
        A, B = m.sa[k][win], m.sb[k][win]
        clear = ((A == 0) | (A == n)) & ((B == 0) | (B == n)) & ~m.many[k][win]
        if rip:
            free.append(bytearray(ok.astype(np.uint8).tobytes()))
            pen.append(np.where(clear, np.float32(0), m.cost[k][win]).astype(np.float32).ravel().tolist())
        else:
            free.append(bytearray((ok & clear).astype(np.uint8).tobytes()))
            pen.append(None)

    def local(px, py):
        i, j = g.cell(px, py)
        return i - x0, j - y0

    exact, starts, goal = {}, [], set()
    for group, store in ((S, starts), (G, goal)):
        for layer, px, py in group:
            if layer not in bd.L:
                continue
            l = bd.L[layer]
            ci, cj = local(px, py)
            if 0 <= ci < ww and 0 <= cj < hh:
                free[l][cj * ww + ci] = 1
                key = (l, ci, cj)
                exact[key] = (px, py)
                if store is starts:
                    starts.append(key)
                else:
                    goal.add(key)
    gi, gj = local(b_end[0], b_end[1])
    openq, best, prev = [], {}, {}
    for st in starts:
        if st in goal:
            return [], [], set()      # もう繋がっている
        best[st] = 0.0
        heapq.heappush(openq, (0.0, 0.0, st))
    found, count = None, 0
    vfree, vpen = free[nl], pen[nl]
    while openq:
        f, gcost, cur = heapq.heappop(openq)
        if gcost > best.get(cur, 1e18):
            continue
        if cur in goal:
            found = cur
            break
        count += 1
        if count > MAX_EXPAND:
            break
        l, x, y = cur
        fr, pn, lc = free[l], pen[l], bd.layer_cost[l]
        for dx, dy, c in DIRS:
            nx, ny = x + dx, y + dy
            if nx < 0 or ny < 0 or nx >= ww or ny >= hh:
                continue
            idx = ny * ww + nx
            if not fr[idx]:
                continue
            if dx and dy and not (fr[y * ww + nx] and fr[idx - dx]):
                continue
            ng = gcost + c * lc + (pn[idx] if pn is not None else 0.0)
            k = (l, nx, ny)
            if ng < best.get(k, 1e18):
                best[k] = ng
                prev[k] = cur
                ax, ay = abs(nx - gi), abs(ny - gj)
                heapq.heappush(openq, (ng + max(ax, ay) + 0.4142 * min(ax, ay), ng, k))
        idx = y * ww + x
        if vfree[idx]:
            vc = VIA_COST + (vpen[idx] * 3 if vpen is not None else 0.0)
            for nl2 in range(nl):
                if nl2 != l and free[nl2][idx]:
                    ng = gcost + vc
                    k = (nl2, x, y)
                    if ng < best.get(k, 1e18):
                        best[k] = ng
                        prev[k] = cur
                        ax, ay = abs(x - gi), abs(y - gj)
                        heapq.heappush(openq, (ng + max(ax, ay) + 0.4142 * min(ax, ay), ng, k))
    if not found:
        return None
    path = [found]
    while path[-1] in prev:
        path.append(prev[path[-1]])
    path.reverse()
    pts = [(l, g.x0 + (x + x0) * RES, g.y0 + (y + y0) * RES) for l, x, y in path]
    e0, e1 = exact.get(path[0]), exact.get(path[-1])
    if e0:
        pts[0] = (pts[0][0], e0[0], e0[1])
    if e1:
        pts[-1] = (pts[-1][0], e1[0], e1[1])
    ripped = crossed(bd, net, m, pts) if rip else set()
    segs, vias, run = [], [], [pts[0]]
    for a, b in zip(pts[:-1], pts[1:]):
        if a[0] != b[0]:
            if len(run) > 1:
                segs.append(run)
            vias.append((round(a[1], 4), round(a[2], 4)))
            run = [(b[0], a[1], a[2])]
        else:
            run.append(b)
    if len(run) > 1:
        segs.append(run)
    out = []
    for run in segs:                      # 一直線に並ぶ点をまとめる
        keep = [run[0]]
        for i in range(1, len(run) - 1):
            a, b, c = keep[-1], run[i], run[i + 1]
            if abs((b[1] - a[1]) * (c[2] - b[2]) - (b[2] - a[2]) * (c[1] - b[1])) > 1e-9:
                keep.append(b)
        keep.append(run[-1])
        out.append(dict(layer=bd.route_layers[run[0][0]], pts=[(round(p[1], 4), round(p[2], 4)) for p in keep]))
    return out, vias, ripped


def crossed(bd, net, m, pts):
    """Nets whose soft copper is within reach of the new path: they get ripped up."""
    vias = [(pts[i][1], pts[i][2]) for i in range(1, len(pts)) if pts[i][0] != pts[i - 1][0]]
    by_layer = {}
    for l, x, y in pts:
        by_layer.setdefault(bd.route_layers[l], []).append((x, y))
    bx1, by1 = min(p[1] for p in pts) - 1.5, min(p[2] for p in pts) - 1.5
    bx2, by2 = max(p[1] for p in pts) + 1.5, max(p[2] for p in pts) + 1.5
    out = set()
    for it in bd.soft:
        if it["net"] == net or it["net"] in out:
            continue
        ocl = max(bd.cls(it["net"])["clearance"], m.cl) + SLACK
        if it["kind"] == "t":
            if (max(it["x1"], it["x2"]) < bx1 or min(it["x1"], it["x2"]) > bx2
                    or max(it["y1"], it["y2"]) < by1 or min(it["y1"], it["y2"]) > by2):
                continue
            lim = it["w"] / 2 + m.w / 2 + ocl
            limv = it["w"] / 2 + m.via / 2 + ocl
            hit = any(seg_dist(x, y, it) < lim for (x, y) in by_layer.get(it["layers"][0], []))
            hit = hit or any(seg_dist(x, y, it) < limv for (x, y) in vias)
        else:
            if it["x"] < bx1 or it["x"] > bx2 or it["y"] < by1 or it["y"] > by2:
                continue
            lim = it["d"] / 2 + m.w / 2 + ocl
            hit = any(math.hypot(x - it["x"], y - it["y"]) < lim
                      for layer in it["layers"] for (x, y) in by_layer.get(layer, []))
            hit = hit or any(math.hypot(x - it["x"], y - it["y"]) < it["d"] / 2 + m.via / 2 + ocl + 0.1
                             for (x, y) in vias)
        if hit:
            out.add(it["net"])
    return out


def endpoint(bd, item):
    desc = item.get("description", "")
    m = NET.search(desc)
    net = m.group(1) if m else ""
    lm = LAYER.search(desc)
    through = "Via" in desc or "PTH" in desc or not lm
    layers = list(bd.route_layers) if through or lm.group(1) not in bd.L else [lm.group(1)]
    return net, (item["pos"]["x"], item["pos"]["y"], layers)


def run(dump, drc, state, log=print):
    bd = Board(dump, state)
    todo = []
    for u in drc.get("unconnected_items", []):
        if len(u.get("items", [])) < 2:
            continue
        net, a = endpoint(bd, u["items"][0])
        _, b = endpoint(bd, u["items"][1])
        todo.append((net, a, b))
    todo.sort(key=lambda t: math.hypot(t[1][0] - t[2][0], t[1][1] - t[2][1]))
    bd.collect_soft()
    failed = []
    for net, a, b in todo:
        if net in bd.ripped:
            continue                      # 剥がされたネットは次の回に引く
        r = route(bd, net, a, b, False)
        how = ""
        if r is None:
            r = route(bd, net, a, b, True)
            how = " (rip-up)"
        if r is None:
            log("FAILED %-12s (%.2f, %.2f) -> (%.2f, %.2f)" % (net, a[0], a[1], b[0], b[1]))
            failed.append(dict(net=net, a=a[:2], b=b[:2]))
            continue
        segs, vias, ripped = r
        if not segs and not vias:
            continue
        c = bd.cls(net)
        length = sum(math.hypot(q[0] - p[0], q[1] - p[1]) for s in segs for p, q in zip(s["pts"][:-1], s["pts"][1:]))
        bd.new.append(dict(net=net, width=c["width"], via=c["via"], drill=c["drill"], segs=segs, vias=vias))
        log("routed %-12s %6.1f mm, %d via(s), %s%s%s" % (
            net, length, len(vias), "/".join(sorted({s["layer"] for s in segs})), how,
            (" ripped " + ",".join(sorted(ripped))) if ripped else ""))
        if ripped:
            bd.ripped |= ripped
            bd.invalidate()
            bd.collect_soft()
        else:
            for m in bd.profiles.values():
                for s in segs:
                    for p, q in zip(s["pts"][:-1], s["pts"][1:]):
                        bd.paint_track(m, net, s["layer"], p[0], p[1], q[0], q[1], c["width"], True)
                for x, y in vias:
                    bd.paint_via(m, net, x, y, c["via"], bd.route_layers, True)
            bd.add_soft(net, segs, vias, c["width"], c["via"])
    routes = [r for r in bd.new if r["net"] not in bd.ripped]
    return dict(routes=routes, ripped=sorted(bd.ripped), failed=failed)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dump")
    ap.add_argument("drc")
    ap.add_argument("out")
    ap.add_argument("--state", help="JSON of how often each net was ripped up; read and kept by "
                    "apply_routes.py")
    a = ap.parse_args()
    with open(a.dump) as f:
        dump = json.load(f)
    with open(a.drc) as f:
        drc = json.load(f)
    state = {}
    if a.state and os.path.exists(a.state):
        with open(a.state) as f:
            state = json.load(f)
    res = run(dump, drc, state)
    with open(a.out, "w") as f:
        json.dump(res, f)
    print("grid: %d routed, %d failed, ripped: %s" % (len(res["routes"]), len(res["failed"]),
                                                      ", ".join(res["ripped"]) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
