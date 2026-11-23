"""Where the trolley may drive: a grid over the course with keep-out areas.

Built from course.js. Each 3 m cell is free, or blocked with a reason:
outside the course, or on/near a green, tee box, bunker or water (with the
buffers below). Used to refuse goals the trolley must never be sent to, to
snap named targets ("next tee") to a legal spot beside them, and by the mock
trolley to plan a path around the blocked ground.

If server/terrain.json is present (from tools/build_terrain.py) it adds trees,
steep ground and buildings/walls/fences, and makes sloping ground costlier.
Areas drawn by hand in the course builder (course.json "nogo", copied into
course.js) are blocked whatever is under them, cart paths included.

Routes are planned on the grid, then every stretch that runs along a cart
path is replaced by the mapped path itself (PathNet), so the cart follows the
OpenStreetMap line exactly, not a 3 m staircase beside it.
"""
import base64
import heapq
import json
import math
import os
from array import array

CELL_M = 3.0
BUFFERS_M = {"green": 3.0, "tee": 1.0, "bunker": 1.0, "water": 5.0}
CODES = {"green": 2, "tee": 3, "bunker": 4, "water": 5, "tree": 6, "steep": 7, "structure": 8, "road": 10, "nogo": 11}
REASONS = {1: "outside the course", 2: "on or too close to a green", 3: "on a tee box",
           4: "in or too close to a bunker", 5: "in or too close to water", 6: "under trees",
           7: "on ground too steep for the trolley", 8: "on or too close to a building, wall or fence",
           9: "in a spot the trolley can't drive to from the rest of the course",
           10: "on or too close to a road or parking lot", 11: "in an area marked off-limits for the cart"}
# Planning cost per meter by ground type. The cart uses the hole's own cart
# path where it can (the mapped line, then the band beside it); where there's
# none it drives up the middle of the hole's fairway (along the hole line),
# then anywhere on the fairway. Rough is the last choice, and so is another
# hole's path (it leads the cart down the wrong hole). Without a hole (a live
# trolley command) every path counts as the cart's own.
# COST_CENTRE stays above COST_PATH (a path always wins) but well under
# COST_FAIRWAY, so a hole without a path is driven up its middle, not across it.
COST_LINE, COST_PATH, COST_CENTRE, COST_FAIRWAY, COST_ROUGH = 1.0, 1.25, 1.4, 2.2, 3.5
COST_OTHER_HOLE = 2.0   # times the path cost, on a path that belongs to another hole
OWN_M = 50.0            # a path belongs to the nearest hole line within this; farther, to every hole
CENTRE_M = 6.0          # "up the middle": within this of the hole line
JOIN_M = 6.0            # a mapped path that stops this close to another is joined to it
# a grid point this close to a mapped path is on it: must reach the edge of the
# path band (one cell beside the line, so a cell centre up to ~6 m away), or a
# run that ends on the band's edge isn't swapped for the mapped line
SNAP_M = 7.0
# Free ground right beside blocked ground costs this much more, and straightened
# shortcuts don't run along it, so routes keep a cell's margin where they can
# (GPS is good to a few meters). Cart paths are exempt.
COST_NEAR = 2.0
# Grade limits (percent). Placeholders until Mark says what the trolley can climb:
# steeper than STEEP_PCT is blocked; above SLOPE_COST_PCT each meter costs more,
# up to double at STEEP_PCT.
STEEP_PCT, SLOPE_COST_PCT = 20, 8
TERRAIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "terrain.json")


class KeepOut:
    def __init__(self, course, cell=CELL_M, terrain=TERRAIN):
        outline = course["outline"] or [p for h in course["holes"] for p in h["line"]]
        self.lat0 = sum(p[0] for p in outline) / len(outline)
        self.lon0 = sum(p[1] for p in outline) / len(outline)
        self.kx = 111320 * math.cos(math.radians(self.lat0))
        self.ky = 110540
        ring = [self.xy(p) for p in outline]
        pad = 10
        self.x0 = min(p[0] for p in ring) - pad
        self.y0 = min(p[1] for p in ring) - pad
        self.c = cell
        self.w = int((max(p[0] for p in ring) + pad - self.x0) / cell) + 1
        self.h = int((max(p[1] for p in ring) + pad - self.y0) / cell) + 1
        self.code = bytearray([1]) * (self.w * self.h)   # 1 = outside until filled
        self.path = bytearray(self.w * self.h)           # 1 = on/next to a cart path
        self.line = bytearray(self.w * self.h)           # 1 = on a cart path's mapped line
        self.owner = bytearray(self.w * self.h)          # hole a path cell belongs to (owners())
        self.centre = bytearray(self.w * self.h)         # hole whose middle line this is (owners())
        self.fairway = bytearray(self.w * self.h)        # 1 = fairway

        self._fill(ring, 0, only_free=False)             # inside the course boundary
        for f in course["features"]:
            if f["layer"] == "fairway" and f["kind"] == "poly":
                for rg in f["rings"]:
                    self._fill([self.xy(p) for p in rg], 1, only_free=False, grid=self.fairway)
            if f["layer"] in CODES and f["kind"] == "poly":
                code, r = CODES[f["layer"]], BUFFERS_M[f["layer"]]
                for rg in f["rings"]:
                    pts = [self.xy(p) for p in rg]
                    self._fill(pts, code)
                    self._buffer(pts, code, r)
            elif f["layer"] == "cartpath" and f["kind"] == "line":
                pts = [self.xy(p) for p in f["pts"]]
                self._buffer(pts, 1, cell, grid=self.path)
                self._buffer(pts, 1, 0, grid=self.line)
        for z in course.get("nogo", []):
            self._fill([self.xy(p) for p in z["pts"]], CODES["nogo"], only_free=False)
        # the recorded cart route is ground a cart has driven: treat it as a path
        # (skipping jumps where the GPS lost the cart)
        track = [self.xy(p) for p in course.get("track", [])]
        for qa, qb in zip(track, track[1:]):
            if math.hypot(qb[0] - qa[0], qb[1] - qa[1]) < 30:
                self._buffer([qa, qb], 1, cell, grid=self.path)
                self._buffer([qa, qb], 1, 0, grid=self.line)
        # a mapped cart path is where carts drive: over water it's a bridge, and
        # paths run right beside greens and tees; only hand-drawn keep-out
        # areas and the course boundary close one
        for k in range(self.w * self.h):
            if self.line[k] and self.code[k] in (CODES["green"], CODES["tee"], CODES["bunker"], CODES["water"]):
                self.code[k] = 0

        self.net = PathNet(self, course)
        self.slope = bytearray(self.w * self.h)          # grade in percent
        self.terrain = bool(terrain) and self._load_terrain(terrain)
        self._block_pockets()
        self.near = bytearray(self.w * self.h)           # 1 = free, off-path, next to blocked ground
        for k in range(self.w * self.h):
            if self.code[k] == 0 and not self.path[k]:
                i, j = k % self.w, k // self.w
                self.near[k] = any(not (0 <= i + di < self.w and 0 <= j + dj < self.h)
                                   or self.code[(j + dj) * self.w + i + di]
                                   for di in (-1, 0, 1) for dj in (-1, 0, 1))

    def _block_pockets(self):
        """Block free cells not connected to the largest free area, so any goal
        that passes check() can actually be driven to."""
        W, n = self.w, self.w * self.h
        label = array("i", [0]) * n
        sizes = [0]
        for s in range(n):
            if self.code[s] != 0 or label[s]:
                continue
            sizes.append(0)
            lab = len(sizes) - 1
            label[s] = lab
            stack = [s]
            while stack:
                k = stack.pop()
                sizes[lab] += 1
                i, j = k % W, k // W
                # 4-neighbors: plan() never squeezes diagonally between blocked cells
                for ni, nj in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                    if 0 <= ni < W and 0 <= nj < self.h:
                        nk = nj * W + ni
                        if self.code[nk] == 0 and not label[nk]:
                            label[nk] = lab
                            stack.append(nk)
        main = max(range(1, len(sizes)), key=sizes.__getitem__, default=0)
        for k in range(n):
            if label[k] and label[k] != main:
                self.code[k] = 9

    def grid_key(self):
        """What a terrain file must match to line up with this grid."""
        return {"lat0": round(self.lat0, 7), "lon0": round(self.lon0, 7), "x0": round(self.x0, 2),
                "y0": round(self.y0, 2), "w": self.w, "h": self.h, "cell": self.c}

    def _load_terrain(self, path):
        if not os.path.exists(path):
            return False
        with open(path, encoding="utf-8") as f:
            t = json.load(f)
        if t["grid"] != self.grid_key():
            print(f"keepout: {path} was built for a different course.js; ignoring it "
                  "(rerun tools/build_terrain.py)")
            return False
        block, slope = base64.b64decode(t["block"]), base64.b64decode(t["slope_pct"])
        # cart paths stay open: they're built for carts, and a 3 m slope cell
        # beside a path picks up the bank next to it (slope still adds cost)
        for k in range(self.w * self.h):
            if self.code[k] == 0 and not self.path[k]:
                self.code[k] = block[k] or (CODES["steep"] if slope[k] > STEEP_PCT else 0)
        self.slope = bytearray(slope)
        return True

    # ---- coordinates -------------------------------------------------------------
    def xy(self, p):
        return ((p[1] - self.lon0) * self.kx, (p[0] - self.lat0) * self.ky)

    def latlon(self, q):
        return (round(self.lat0 + q[1] / self.ky, 7), round(self.lon0 + q[0] / self.kx, 7))

    def _cell(self, q):
        i, j = int((q[0] - self.x0) / self.c), int((q[1] - self.y0) / self.c)
        return (i, j) if 0 <= i < self.w and 0 <= j < self.h else None

    def _center(self, i, j):
        return (self.x0 + (i + 0.5) * self.c, self.y0 + (j + 0.5) * self.c)

    def _code_at(self, q):
        cl = self._cell(q)
        return 1 if cl is None else self.code[cl[1] * self.w + cl[0]]

    # ---- rasterizing ---------------------------------------------------------------
    def _fill(self, ring, code, only_free=True, grid=None):
        """Scanline-fill a polygon ring."""
        grid = self.code if grid is None else grid
        n = len(ring)
        ys = [p[1] for p in ring]
        j0 = max(int((min(ys) - self.y0) / self.c), 0)
        j1 = min(int((max(ys) - self.y0) / self.c) + 1, self.h - 1)
        for j in range(j0, j1 + 1):
            yc = self.y0 + (j + 0.5) * self.c
            xs = []
            for k in range(n):
                (xa, ya), (xb, yb) = ring[k], ring[(k + 1) % n]
                if (ya <= yc < yb) or (yb <= yc < ya):
                    xs.append(xa + (yc - ya) * (xb - xa) / (yb - ya))
            xs.sort()
            for a, b in zip(xs[0::2], xs[1::2]):
                i0 = max(math.ceil((a - self.x0) / self.c - 0.5), 0)
                i1 = min(math.floor((b - self.x0) / self.c - 0.5), self.w - 1)
                row = j * self.w
                for i in range(i0, i1 + 1):
                    if not only_free or grid[row + i] == 0:
                        grid[row + i] = code

    def _buffer(self, pts, code, r, grid=None):
        """Mark every free cell within r meters of the polyline/ring edges."""
        grid = self.code if grid is None else grid
        only_free = grid is self.code
        rc = int(math.ceil(r / self.c))
        reach2 = (r + self.c * 0.5) ** 2
        disk = [(di, dj) for di in range(-rc, rc + 1) for dj in range(-rc, rc + 1)
                if (di * di + dj * dj) * self.c * self.c <= reach2]
        for (xa, ya), (xb, yb) in zip(pts, pts[1:] + pts[:1] if grid is self.code else pts[1:]):
            steps = max(1, int(math.hypot(xb - xa, yb - ya) / (self.c / 2)))
            for s in range(steps + 1):
                cl = self._cell((xa + (xb - xa) * s / steps, ya + (yb - ya) * s / steps))
                if cl is None:
                    continue
                for di, dj in disk:
                    i, j = cl[0] + di, cl[1] + dj
                    if 0 <= i < self.w and 0 <= j < self.h:
                        k = j * self.w + i
                        if not only_free or grid[k] == 0:
                            grid[k] = code

    # ---- queries --------------------------------------------------------------------
    def check(self, p):
        """(True, None) if the trolley may be sent to lat/lon p, else (False, reason)."""
        code = self._code_at(self.xy(p))
        return (True, None) if code == 0 else (False, REASONS[code])

    def nearest_free(self, p, max_m=25.0, off_fairway=False):
        """Closest legal spot to lat/lon p, within max_m meters, or None.
        off_fairway: also skip fairway cells (for parking where people hit)."""
        q = self.xy(p)
        cl = self._cell(q)
        if cl is None:
            return None
        best = None
        for ring_r in range(int(max_m / self.c) + 1):
            for i in range(cl[0] - ring_r, cl[0] + ring_r + 1):
                for j in (cl[1] - ring_r, cl[1] + ring_r) if ring_r else (cl[1],):
                    best = self._closer(best, q, i, j, off_fairway)
            for j in range(cl[1] - ring_r + 1, cl[1] + ring_r):
                for i in (cl[0] - ring_r, cl[0] + ring_r) if ring_r else ():
                    best = self._closer(best, q, i, j, off_fairway)
            if best:
                return self.latlon(best[1])
        return None

    def _closer(self, best, q, i, j, off_fairway=False):
        if (0 <= i < self.w and 0 <= j < self.h and self.code[j * self.w + i] == 0
                and not (off_fairway and self.fairway[j * self.w + i])):
            c = self._center(i, j)
            d = math.hypot(c[0] - q[0], c[1] - q[1])
            if best is None or d < best[0]:
                return (d, c)
        return best

    def cells_on(self, qa, qb):
        """Every grid cell the straight line between two x/y points touches
        (grid traversal; through an exact corner, both side cells count too)."""
        x0, y0 = (qa[0] - self.x0) / self.c, (qa[1] - self.y0) / self.c
        x1, y1 = (qb[0] - self.x0) / self.c, (qb[1] - self.y0) / self.c
        i, j, i1, j1 = math.floor(x0), math.floor(y0), math.floor(x1), math.floor(y1)
        dx, dy = x1 - x0, y1 - y0
        si, sj = (1 if dx > 0 else -1), (1 if dy > 0 else -1)
        tdx = abs(1 / dx) if dx else math.inf
        tdy = abs(1 / dy) if dy else math.inf
        tx = ((i + 1 - x0) if dx > 0 else (x0 - i)) * tdx if dx else math.inf
        ty = ((j + 1 - y0) if dy > 0 else (y0 - j)) * tdy if dy else math.inf
        yield i, j
        for _ in range(abs(i1 - i) + abs(j1 - j)):
            if (i, j) == (i1, j1):
                return
            if abs(tx - ty) < 1e-9:
                yield i + si, j
                yield i, j + sj
                i, j, tx, ty = i + si, j + sj, tx + tdx, ty + tdy
            elif tx < ty:
                i, tx = i + si, tx + tdx
            else:
                j, ty = j + sj, ty + tdy
            yield i, j

    def clear(self, qa, qb, avoid_fairway=False, avoid_near=False, within=None, own=None):
        """True if the straight line between two x/y points crosses only free
        cells (and, if asked, no fairway / no cells beside blocked ground /
        only cells of one kind, "path" or "centre": see _kind_at)."""
        for i, j in self.cells_on(qa, qb):
            if not (0 <= i < self.w and 0 <= j < self.h):
                return False
            k = j * self.w + i
            if self.code[k] != 0 or (avoid_fairway and self.fairway[k]) \
                    or (within and self._kind_at(k, own) != within) \
                    or (not within and avoid_near and self.near[k]):
                return False
        return True

    def plan(self, a, b, holes=None, max_expand=400000):
        """Path from lat/lon a to lat/lon b around the keep-out areas (A* on the
        grid, then straightened). holes: the hole numbers the drive is for, so
        it keeps to their paths and fairways (call owners() first). Returns a
        list of lat/lon points, or None."""
        own = set(holes) if holes else None
        qa, qb = self.xy(a), self.xy(b)
        # the trolley may be parked inside a buffer (e.g. beside a tee): start from the nearest free cell
        sa = self.nearest_free(a, 15)
        ca, cb = self._cell(self.xy(sa)) if sa else None, self._cell(qb)
        if ca is None or cb is None or self.code[cb[1] * self.w + cb[0]] != 0:
            return None
        W, start, goal = self.w, ca[1] * self.w + ca[0], cb[1] * self.w + cb[0]
        g = array("d", [math.inf]) * (W * self.h)
        came = array("i", [-1]) * (W * self.h)
        g[start] = 0.0
        gx, gy = cb
        heap = [(0.0, 0.0, start)]
        moves = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
                 (1, 1, 1.4142), (1, -1, 1.4142), (-1, 1, 1.4142), (-1, -1, 1.4142)]
        slope_cost = [1.0 + max(0, s - SLOPE_COST_PCT) / (STEEP_PCT - SLOPE_COST_PCT) for s in range(256)]
        expanded = 0
        while heap:
            f, gk, k = heapq.heappop(heap)
            if k == goal:
                break
            if gk > g[k] + 1e-6:
                continue  # stale entry: a cheaper way here was already found
            expanded += 1
            if expanded > max_expand:
                return None
            i, j = k % W, k // W
            for di, dj, step in moves:
                ni, nj = i + di, j + dj
                if not (0 <= ni < W and 0 <= nj < self.h):
                    continue
                nk = nj * W + ni
                if self.code[nk] != 0:
                    continue
                if di and dj and (self.code[j * W + ni] or self.code[nj * W + i]):
                    continue  # no squeezing diagonally past a blocked corner
                if self.path[nk]:  # the cart has to use a path whatever its grade
                    cost = COST_LINE if self.line[nk] else COST_PATH
                    if own is not None and self.owner[nk] and self.owner[nk] not in own:
                        cost *= COST_OTHER_HOLE
                else:  # off the path, slopes cost more
                    cost = (COST_CENTRE if own is not None and self.centre[nk] in own else
                            COST_FAIRWAY if self.fairway[nk] else
                            COST_ROUGH * (COST_NEAR if self.near[nk] else 1.0)) * slope_cost[self.slope[nk]]
                ng = gk + step * cost
                if ng < g[nk]:
                    g[nk] = ng
                    came[nk] = k
                    heapq.heappush(heap, (ng + math.hypot(ni - gx, nj - gy), ng, nk))
        else:
            return None
        if came[goal] == -1 and goal != start:
            return None
        cells = [goal]
        while cells[-1] != start:
            cells.append(came[cells[-1]])
        pts = [qa] + [self._center(k % W, k // W) for k in reversed(cells)] + [qb]
        # straighten: keep only the corners the trolley actually needs, but never
        # shortcut off a cart path or the middle of the fairway the planned path
        # follows, or along the edge of blocked ground (the grid path itself may,
        # where it must)
        kind = [self._kind(q, own) for q in pts]
        out, i = [pts[0]], 0
        while i < len(pts) - 1:
            if kind[i] == "path":
                # along a cart path: the mapped line itself, between where the
                # grid path joins and leaves it
                j = i
                while j + 1 < len(pts) and kind[j + 1] == "path":
                    j += 1
                grid_m = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts[i:j], pts[i + 1:j + 1]))
                line = self.net.route(pts[i], pts[j], own) if j > i else None
                if line and _length(line) <= 1.5 * grid_m + 20:
                    out += line
                    if j == len(pts) - 1:
                        out.append(pts[j])
                    i = j
                    continue
            j = i + 1
            # a shortcut stays on the path, or up the middle of the fairway, if
            # that's where it was; elsewhere it may cross any free ground
            while j + 1 < len(pts) and kind[i] == kind[j + 1] \
                    and self.clear(pts[i], pts[j + 1], avoid_near=True, within=kind[i], own=own):
                j += 1
            out.append(pts[j])
            i = j
        clean = [out[0]]
        for q in out[1:]:
            if math.hypot(q[0] - clean[-1][0], q[1] - clean[-1][1]) > 0.3:
                clean.append(q)
        return [self.latlon(q) for q in clean]

    def _kind_at(self, k, own):
        if self.path[k]:
            return "path"
        if own is not None and self.centre[k] in own:
            return "centre"
        return None

    def _kind(self, q, own):
        cl = self._cell(q)
        return self._kind_at(cl[1] * self.w + cl[0], own) if cl else None

    def owners(self, holes):
        """Which hole each cart path cell belongs to (self.owner: hole number,
        0 = every hole) and each hole's middle line (self.centre), for plan()
        with holes. holes: course.js holes. Takes a few seconds, so only when asked."""
        n = self.w * self.h
        best = array("d", [OWN_M]) * n
        self.owner = bytearray(n)
        self.centre = bytearray(n)
        pad = OWN_M + self.c
        for h in holes:
            line = [self.xy(p) for p in h["line"]]
            i0 = max(int((min(q[0] for q in line) - pad - self.x0) / self.c), 0)
            i1 = min(int((max(q[0] for q in line) + pad - self.x0) / self.c), self.w - 1)
            j0 = max(int((min(q[1] for q in line) - pad - self.y0) / self.c), 0)
            j1 = min(int((max(q[1] for q in line) + pad - self.y0) / self.c), self.h - 1)
            for j in range(j0, j1 + 1):
                for i in range(i0, i1 + 1):
                    k = j * self.w + i
                    if self.code[k] != 0:
                        continue
                    d = _seg_dist(self._center(i, j), line)
                    if d <= CENTRE_M and not self.centre[k]:
                        self.centre[k] = h["no"]
                    if self.path[k] and d < best[k]:
                        best[k] = d
                        self.owner[k] = h["no"]
        self.net.owners(holes)
        return self

    def nearest_own_path(self, p, hole, max_m):
        """Closest spot on a mapped cart path of hole (a number or a tuple of
        them; paths of every hole count too) to lat/lon p, within max_m."""
        holes = hole if isinstance(hole, tuple) else (hole,)
        q = self.net.nearest(self.xy(p), max_m, own=set(holes))
        if q:
            return self.latlon(q)
        q = self.xy(p)
        cl = self._cell(q)
        if cl is None:
            return None
        r = int(max_m / self.c)
        best = None
        for j in range(max(cl[1] - r, 0), min(cl[1] + r, self.h - 1) + 1):
            for i in range(max(cl[0] - r, 0), min(cl[0] + r, self.w - 1) + 1):
                k = j * self.w + i
                if self.code[k] == 0 and self.line[k] and self.owner[k] in (0,) + holes:
                    c = self._center(i, j)
                    d = math.hypot(c[0] - q[0], c[1] - q[1])
                    if d <= max_m and (best is None or d < best[0]):
                        best = (d, c)
        return self.latlon(best[1]) if best else None

    def length_m(self, pts):
        q = [self.xy(p) for p in pts]
        return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(q, q[1:]))


def _seg_dist(q, line):
    """Meters from x/y point q to an x/y polyline."""
    best = math.inf
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = 0.0 if not (dx or dy) else max(0.0, min(1.0, ((q[0] - ax) * dx + (q[1] - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(q[0] - ax - t * dx, q[1] - ay - t * dy))
    return best


def _length(pts):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))


def _project(q, a, b):
    """(distance, t, point) from x/y q to segment a-b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = dx * dx + dy * dy
    t = 0.0 if not L else max(0.0, min(1.0, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / L))
    p = (a[0] + t * dx, a[1] + t * dy)
    return math.hypot(q[0] - p[0], q[1] - p[1]), t, p


class PathNet:
    """The mapped cart paths (course.js "cartpath" lines) as a graph in the
    KeepOut's x/y meters. OSM paths share a node where they meet; a path that
    stops within JOIN_M of another is joined to it. A stretch crossing a
    hand-drawn keep-out area is left out."""

    def __init__(self, k, course):
        self.k = k
        self.xy, self.adj, self._ids = [], {}, {}
        for f in course["features"]:
            if f["layer"] == "cartpath" and f["kind"] == "line":
                ids = [self._node(p) for p in f["pts"]]
                for u, v in zip(ids, ids[1:]):
                    self._link(u, v)
        self._join_ends()
        self.owner = {}  # (u, v) with u < v -> hole number, 0 = every hole (owners())

    def _node(self, p):
        key = (round(p[0], 7), round(p[1], 7))
        if key not in self._ids:
            self._ids[key] = len(self.xy)
            self.xy.append(self.k.xy(p))
            self.adj[self._ids[key]] = {}
        return self._ids[key]

    def _link(self, u, v):
        if u == v or self._blocked(self.xy[u], self.xy[v]):
            return
        d = math.hypot(self.xy[u][0] - self.xy[v][0], self.xy[u][1] - self.xy[v][1])
        self.adj[u][v] = self.adj[v][u] = d

    def _blocked(self, a, b):
        return any(0 <= i < self.k.w and 0 <= j < self.k.h and self.k.code[j * self.k.w + i] == CODES["nogo"]
                   for i, j in self.k.cells_on(a, b))

    def edges(self):
        return [(u, v) for u in self.adj for v in self.adj[u] if u < v]

    def _join_ends(self):
        for e in [n for n in self.adj if len(self.adj[n]) == 1]:
            near = self._nearest_edge(self.xy[e], JOIN_M, skip=e)
            if not near:
                continue
            _, u, v, t, p = near
            if t < 0.05 or t > 0.95:  # next to a node: join to it
                self._link(e, u if t < 0.5 else v)
            else:                     # mid-segment: split it there
                w = len(self.xy)
                self.xy.append(p)
                self.adj[w] = {}
                del self.adj[u][v], self.adj[v][u]
                self._link(u, w)
                self._link(w, v)
                self._link(e, w)

    def _nearest_edge(self, q, max_m, skip=None, own=None, free=False):
        best = None
        for u, v in self.edges():
            if skip in (u, v) or (skip is not None and skip in self.adj[u] or skip in self.adj[v]):
                continue
            if own is not None and self.owner.get((u, v)) and self.owner[(u, v)] not in own:
                continue
            d, t, p = _project(q, self.xy[u], self.xy[v])
            if d <= max_m and (best is None or d < best[0]) and not (free and self.k._code_at(p)):
                best = (d, u, v, t, p)
        return best

    def nearest(self, q, max_m, own=None):
        """Closest point on a path (of the holes in own, or any) to x/y q, within
        max_m, where the cart may stop (not in a keep-out buffer)."""
        near = self._nearest_edge(q, max_m, own=own, free=True)
        return near[4] if near else None

    def owners(self, holes):
        lines = [(h["no"], [self.k.xy(p) for p in h["line"]]) for h in holes]
        for u, v in self.edges():
            m = ((self.xy[u][0] + self.xy[v][0]) / 2, (self.xy[u][1] + self.xy[v][1]) / 2)
            d, no = min(((_seg_dist(m, line), no) for no, line in lines), default=(math.inf, 0))
            self.owner[(u, v)] = no if d < OWN_M else 0

    def _cost(self, u, v, own):
        no = self.owner.get((min(u, v), max(u, v)), 0)
        return self.adj[u][v] * (COST_OTHER_HOLE if own and no and no not in own else 1.0)

    def route(self, qa, qb, own=None):
        """The mapped path from where x/y qa meets it to where qb does (both
        within SNAP_M of a path), as x/y points, or None."""
        a = self._nearest_edge(qa, SNAP_M)
        b = self._nearest_edge(qb, SNAP_M)
        if not a or not b:
            return None
        _, au, av, at, ap = a
        _, bu, bv, bt, bp = b
        if {au, av} == {bu, bv}:  # same stretch of path
            return [ap, bp]
        start, goal = -1, -2
        nbr = {start: {au: at * self.adj[au][av], av: (1 - at) * self.adj[au][av]}}
        ends = {bu: (1 - bt) * self.adj[bu][bv], bv: bt * self.adj[bu][bv]}
        dist, came, heap = {start: 0.0}, {}, [(0.0, start)]
        while heap:
            d, n = heapq.heappop(heap)
            if n == goal:
                break
            if d > dist.get(n, math.inf):
                continue
            steps = nbr[start] if n == start else {m: self._cost(n, m, own) for m in self.adj[n]}
            if n in ends:
                steps = {**steps, goal: ends[n]}
            for m, c in steps.items():
                if d + c < dist.get(m, math.inf):
                    dist[m], came[m] = d + c, n
                    heapq.heappush(heap, (d + c, m))
        if goal not in came:
            return None
        nodes, n = [], came[goal]
        while n != start:
            nodes.append(n)
            n = came[n]
        return [ap] + [self.xy[n] for n in reversed(nodes)] + [bp]

