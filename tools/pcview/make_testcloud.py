"""Synthetic 2-storey building scan for testing pcview."""
import numpy as np, laspy, math, sys

rng = np.random.default_rng(7)
D = 900.0  # points per m^2 on surfaces

def plane_xz(x0, x1, y, z0, z1, thick=0.0):
    n = int(abs(x1 - x0) * abs(z1 - z0) * D)
    x = rng.uniform(x0, x1, n); z = rng.uniform(z0, z1, n)
    yy = np.full(n, y) + rng.normal(0, 0.004, n) + (rng.uniform(-thick/2, thick/2, n) if thick else 0)
    return np.column_stack([x, yy, z])

def plane_yz(y0, y1, x, z0, z1, thick=0.0):
    n = int(abs(y1 - y0) * abs(z1 - z0) * D)
    y = rng.uniform(y0, y1, n); z = rng.uniform(z0, z1, n)
    xx = np.full(n, x) + rng.normal(0, 0.004, n) + (rng.uniform(-thick/2, thick/2, n) if thick else 0)
    return np.column_stack([xx, y, z])

def plane_xy(x0, x1, y0, y1, z):
    n = int(abs(x1 - x0) * abs(y1 - y0) * D)
    x = rng.uniform(x0, x1, n); y = rng.uniform(y0, y1, n)
    return np.column_stack([x, y, np.full(n, z) + rng.normal(0, 0.004, n)])

def wall_x(x0, x1, y, z0, z1, openings=()):
    """Wall running along X at position y, with door/window openings in x."""
    parts = []
    segs = [(x0, x1)]
    for (a, b, za, zb) in openings:
        new = []
        for (s, e) in segs:
            if b <= s or a >= e:
                new.append((s, e)); continue
            if s < a: new.append((s, a))
            if b < e: new.append((b, e))
            # strip above/below the opening
            if za > z0: parts.append(plane_xz(max(s, a), min(e, b), y, z0, za))
            if zb < z1: parts.append(plane_xz(max(s, a), min(e, b), y, zb, z1))
        segs = new
    for (s, e) in segs:
        parts.append(plane_xz(s, e, y, z0, z1))
    return parts

def wall_y(y0, y1, x, z0, z1, openings=()):
    parts = []
    segs = [(y0, y1)]
    for (a, b, za, zb) in openings:
        new = []
        for (s, e) in segs:
            if b <= s or a >= e:
                new.append((s, e)); continue
            if s < a: new.append((s, a))
            if b < e: new.append((b, e))
            if za > z0: parts.append(plane_yz(max(s, a), min(e, b), x, z0, za))
            if zb < z1: parts.append(plane_yz(max(s, a), min(e, b), x, zb, z1))
        segs = new
    for (s, e) in segs:
        parts.append(plane_yz(s, e, x, z0, z1))
    return parts

P = []
W, L = 14.0, 10.0          # building footprint
for floor, z0 in ((0, 0.0), (1, 3.0)):
    zt = z0 + 2.8
    P.append(plane_xy(0, W, 0, L, z0))                       # slab
    P.append(plane_xy(0, W, 0, L, zt))                       # ceiling
    # outer walls, with windows
    win = [(2, 3.4, z0 + 0.9, z0 + 2.2), (6, 7.4, z0 + 0.9, z0 + 2.2), (10, 11.4, z0 + 0.9, z0 + 2.2)]
    P += wall_x(0, W, 0.0, z0, zt, win)
    P += wall_x(0, W, L, z0, zt, win)
    P += wall_y(0, L, 0.0, z0, zt, [(2, 3.4, z0 + 0.9, z0 + 2.2), (6.5, 7.9, z0 + 0.9, z0 + 2.2)])
    P += wall_y(0, L, W, z0, zt, [(3, 4.4, z0 + 0.9, z0 + 2.2)])
    # interior walls with doors (door = opening from floor to 2.1 m)
    P += wall_y(0, L, 5.0, z0, zt, [(3.0, 4.0, z0, z0 + 2.1)])
    P += wall_y(0, L, 9.5, z0, zt, [(6.0, 7.0, z0, z0 + 2.1)])
    P += wall_x(5.0, 9.5, 5.5, z0, zt, [(6.5, 7.5, z0, z0 + 2.1)])
    if floor == 0:
        P += wall_x(0, 5.0, 6.5, z0, zt, [(1.5, 2.5, z0, z0 + 2.1)])
    # furniture: tables / boxes
    for (cx, cy, w, d, h) in ((2.5, 2.0, 1.6, 0.9, 0.75), (7.0, 2.5, 2.0, 1.0, 0.75),
                              (11.5, 7.5, 1.2, 0.8, 0.9), (6.0, 8.0, 1.4, 1.4, 0.45)):
        P.append(plane_xy(cx - w/2, cx + w/2, cy - d/2, cy + d/2, z0 + h))
        P += wall_x(cx - w/2, cx + w/2, cy - d/2, z0, z0 + h)
        P += wall_x(cx - w/2, cx + w/2, cy + d/2, z0, z0 + h)
# staircase opening region: a few sloped points
n = 60000
t = rng.uniform(0, 1, n)
P.append(np.column_stack([rng.uniform(10.2, 12.2, n), 0.5 + t * 3.0, 0.05 + t * 2.95]))

pts = np.vstack(P)
# clutter / scanner noise
n = 200000
pts = np.vstack([pts, np.column_stack([rng.uniform(0, W, n), rng.uniform(0, L, n),
                                       rng.uniform(0, 5.8, n)])[rng.random(n) < 0.25]])

# rotate 23 deg and move to a survey-like origin
ang = math.radians(23.0)
c, s = math.cos(ang), math.sin(ang)
x, y = pts[:, 0], pts[:, 1]
pts[:, 0], pts[:, 1] = x * c - y * s + 2657400.0, x * s + y * c + 1245600.0
pts[:, 2] += 412.5

hdr = laspy.LasHeader(point_format=3, version="1.2")
hdr.offsets = pts.min(axis=0); hdr.scales = [0.001, 0.001, 0.001]
las = laspy.LasData(hdr)
las.x, las.y, las.z = pts[:, 0], pts[:, 1], pts[:, 2]
las.write(sys.argv[1])
print(f"{len(pts):,} points -> {sys.argv[1]}")
