#!/usr/bin/env python3
"""pcview - make point clouds readable for (AI) agents.

Renders floor plans ("Grundriss"), vertical sections ("Schnitt") and overview
sheets from large point clouds, and writes a JSON sidecar for every image that
contains the exact pixel <-> world transform, so an agent can look at the PNG
*and* convert what it sees back into real coordinates.

Everything is streamed in chunks: clouds far larger than RAM are fine.

Subcommands
-----------
  info      statistics, storey/floor detection, suggested cut heights
  overview  one contact sheet: plan + 2 elevations + height histogram
  plan      horizontal slice rendered top-down (floor plan)
  section   vertical slice along an axis or an arbitrary line
  slices    a grid of horizontal slices at increasing heights

Supported inputs: .las .laz (laspy), .ply (plyfile), .xyz .txt .csv .pts .asc
(whitespace/comma separated).  Anything else (.e57, .pcd, .bin, ...) can be
converted first with the installed CloudCompare CLI -- see convert_with_cc().
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys

import numpy as np

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator

CHUNK = 4_000_000


# --------------------------------------------------------------------------
# readers
# --------------------------------------------------------------------------

def _ext(path):
    return os.path.splitext(path)[1].lower()


def iter_xyz(path, stride=1, chunk=CHUNK):
    """Yield (N, 3) float64 arrays of XYZ, in chunks, optionally strided."""
    e = _ext(path)
    if e in (".las", ".laz"):
        import laspy
        with laspy.open(path) as f:
            for pts in f.chunk_iterator(chunk):
                xyz = np.column_stack(
                    (np.asarray(pts.x), np.asarray(pts.y), np.asarray(pts.z))
                )
                yield xyz[::stride] if stride > 1 else xyz
    elif e == ".ply":
        from plyfile import PlyData
        ply = PlyData.read(path)
        v = ply["vertex"].data
        xyz = np.column_stack(
            (np.asarray(v["x"]), np.asarray(v["y"]), np.asarray(v["z"]))
        ).astype(np.float64)
        for i in range(0, len(xyz), chunk):
            block = xyz[i:i + chunk]
            yield block[::stride] if stride > 1 else block
    elif e in (".xyz", ".txt", ".csv", ".pts", ".asc"):
        yield from _iter_text(path, stride, chunk)
    else:
        raise SystemExit(
            f"Unsupported format '{e}'. Convert it first, e.g.:\n"
            f"  CloudCompare -SILENT -O {path} -C_EXPORT_FMT LAS -SAVE_CLOUDS\n"
            f"(or use pcview's convert_with_cc helper)"
        )


def _iter_text(path, stride, chunk):
    lines_per_block = min(chunk, 1_000_000)
    with open(path, "r", errors="replace") as fh:
        first = fh.readline()
        # skip a header line / PTS count line if it is not numeric
        try:
            probe = np.fromstring(first.replace(",", " "), sep=" ")
            head_ok = probe.size >= 3
        except Exception:
            head_ok = False
        buf = [first] if head_ok else []
        for line in fh:
            buf.append(line)
            if len(buf) >= lines_per_block:
                arr = _parse_block(buf)
                if arr is not None:
                    yield arr[::stride] if stride > 1 else arr
                buf = []
        if buf:
            arr = _parse_block(buf)
            if arr is not None:
                yield arr[::stride] if stride > 1 else arr


def _parse_block(lines):
    txt = "".join(lines).replace(",", " ").replace(";", " ")
    vals = np.fromstring(txt, sep=" ")
    ncol = len(np.fromstring(lines[0].replace(",", " ").replace(";", " "), sep=" "))
    if ncol < 3 or vals.size < 3:
        return None
    usable = (vals.size // ncol) * ncol
    return vals[:usable].reshape(-1, ncol)[:, :3].astype(np.float64)


def convert_with_cc(path, outdir, fmt="LAS"):
    """Convert any CloudCompare-readable file (e57, pcd, bin, ...) via the CLI."""
    exe = shutil.which("CloudCompare") or shutil.which("cloudcompare.CloudCompare")
    if not exe:
        raise SystemExit("CloudCompare CLI not found in PATH")
    os.makedirs(outdir, exist_ok=True)
    cmd = [exe, "-SILENT", "-AUTO_SAVE", "OFF", "-O", path,
           "-C_EXPORT_FMT", fmt, "-SAVE_CLOUDS",
           "FILE", os.path.join(outdir, os.path.basename(path) + "." + fmt.lower())]
    subprocess.run(cmd, check=True)
    return os.path.join(outdir, os.path.basename(path) + "." + fmt.lower())


# --------------------------------------------------------------------------
# scanning / statistics
# --------------------------------------------------------------------------

def scan(path, stride=1, zbin=0.05, sample_cap=300_000):
    """One streaming pass: bbox, count, z-histogram and a random-ish sample."""
    n = 0
    lo = np.array([np.inf] * 3)
    hi = np.array([-np.inf] * 3)
    zs = []
    sample = []
    for xyz in iter_xyz(path, stride=stride):
        if xyz.size == 0:
            continue
        n += len(xyz)
        lo = np.minimum(lo, xyz.min(axis=0))
        hi = np.maximum(hi, xyz.max(axis=0))
        zs.append(xyz[:, 2].astype(np.float32))
        if sum(len(s) for s in sample) < sample_cap:
            step = max(1, len(xyz) // 50_000)
            sample.append(xyz[::step])
    if n == 0:
        raise SystemExit(f"no points read from {path}")
    z = np.concatenate(zs)
    edges = np.arange(lo[2], hi[2] + zbin, zbin)
    if len(edges) < 2:
        edges = np.array([lo[2], hi[2] + 1e-6])
    hist, edges = np.histogram(z, bins=edges)
    return {
        "n_points": int(n),
        "bbox_min": lo.tolist(),
        "bbox_max": hi.tolist(),
        "size": (hi - lo).tolist(),
        "z_hist": hist,
        "z_edges": edges,
        "sample": np.concatenate(sample) if sample else np.empty((0, 3)),
    }


def detect_levels(hist, edges, min_gap_m=2.0, rel=0.25):
    """Floor/ceiling candidates = strong peaks in the height histogram."""
    if hist.max() == 0:
        return []
    centers = 0.5 * (edges[:-1] + edges[1:])
    binw = float(edges[1] - edges[0])
    thr = hist.max() * rel
    gap = max(1, int(round(min_gap_m / binw)))
    order = np.argsort(hist)[::-1]
    peaks = []
    for i in order:
        if hist[i] < thr:
            break
        if all(abs(i - j) >= gap for j in peaks):
            peaks.append(int(i))
    peaks.sort()
    return [{"z": float(centers[i]), "points": int(hist[i])} for i in peaks]


def storeys(levels, z_top=None, min_height=2.0):
    """Pair up floor levels into storeys with a suggested cut height.

    A level with no usable headroom above it (the roof / topmost ceiling) is
    not a storey.
    """
    out = []
    for k, lv in enumerate(levels):
        nxt = levels[k + 1]["z"] if k + 1 < len(levels) else None
        if nxt is not None and nxt - lv["z"] < min_height:
            continue
        if nxt is None and z_top is not None and z_top - lv["z"] < min_height:
            continue                      # topmost ceiling, not a floor
        out.append({
            "index": len(out),
            "floor_z": round(lv["z"], 3),
            "next_level_z": round(nxt, 3) if nxt is not None else None,
            "suggested_cut_z": round(lv["z"] + 1.2, 3),
        })
    return out


def principal_angle(sample_xy, step_deg=1.0):
    """Rotation (deg) that makes the footprint axis-aligned (min-area box)."""
    if len(sample_xy) < 100:
        return 0.0
    pts = sample_xy - sample_xy.mean(axis=0)
    if len(pts) > 100_000:
        pts = pts[:: len(pts) // 100_000]
    best, best_area = 0.0, np.inf
    for a in np.arange(0.0, 90.0, step_deg):
        r = math.radians(a)
        c, s = math.cos(r), math.sin(r)
        u = pts[:, 0] * c + pts[:, 1] * s
        v = -pts[:, 0] * s + pts[:, 1] * c
        area = (u.max() - u.min()) * (v.max() - v.min())
        if area < best_area:
            best_area, best = area, float(a)
    return best


# --------------------------------------------------------------------------
# rasterising
# --------------------------------------------------------------------------

class Frame:
    """Local drawing frame: rotate XY around a centre, then shift to a local
    origin, so every command shares one small, readable coordinate system.

    world -> local :  u = (x-cx)*cos(a) + (y-cy)*sin(a) + cx - u0
                      v = -(x-cx)*sin(a) + (y-cy)*cos(a) + cy - v0
    """

    def __init__(self, ang=0.0, cx=0.0, cy=0.0, u0=0.0, v0=0.0):
        self.ang, self.cx, self.cy, self.u0, self.v0 = ang, cx, cy, u0, v0

    def apply(self, x, y):
        if self.ang:
            r = math.radians(self.ang)
            c, s = math.cos(r), math.sin(r)
            dx, dy = x - self.cx, y - self.cy
            u = self.cx + dx * c + dy * s
            v = self.cy - dx * s + dy * c
        else:
            u, v = x, y
        return u - self.u0, v - self.v0

    def inverse(self, u, v):
        x, y = u + self.u0, v + self.v0
        if self.ang:
            r = math.radians(-self.ang)
            c, s = math.cos(r), math.sin(r)
            dx, dy = x - self.cx, y - self.cy
            x = self.cx + dx * c + dy * s
            y = self.cy - dx * s + dy * c
        return x, y

    def to_dict(self):
        ox, oy = self.inverse(0.0, 0.0)
        return {
            "rotation_deg": round(self.ang, 4),
            "rotation_centre_world": [round(self.cx, 4), round(self.cy, 4)],
            "local_origin_offset": [round(self.u0, 4), round(self.v0, 4)],
            "local_origin_in_world": [round(ox, 4), round(oy, 4)],
            "local_to_world": ("undo the shift (add local_origin_offset), then "
                               "rotate by +rotation_deg around "
                               "rotation_centre_world"),
        }


class Raster:
    """2D accumulator: point count and max height per cell."""

    def __init__(self, umin, umax, vmin, vmax, res, max_cells=40_000_000):
        nu = max(1, int(math.ceil((umax - umin) / res)))
        nv = max(1, int(math.ceil((vmax - vmin) / res)))
        while nu * nv > max_cells:
            res *= 1.5
            nu = max(1, int(math.ceil((umax - umin) / res)))
            nv = max(1, int(math.ceil((vmax - vmin) / res)))
        self.res, self.nu, self.nv = res, nu, nv
        self.umin, self.vmin = umin, vmin
        self.umax, self.vmax = umin + nu * res, vmin + nv * res
        self.count = np.zeros((nv, nu), dtype=np.int32)
        self.hmax = np.full((nv, nu), -np.inf, dtype=np.float32)

    def add(self, u, v, h=None):
        iu = ((u - self.umin) / self.res).astype(np.int64)
        iv = ((v - self.vmin) / self.res).astype(np.int64)
        ok = (iu >= 0) & (iu < self.nu) & (iv >= 0) & (iv < self.nv)
        iu, iv = iu[ok], iv[ok]
        if iu.size == 0:
            return
        np.add.at(self.count, (iv, iu), 1)
        if h is not None:
            np.maximum.at(self.hmax, (iv, iu), h[ok].astype(np.float32))

    @property
    def extent(self):
        return [self.umin, self.umax, self.vmin, self.vmax]

    def image(self, mode="density", clip=99.5, min_pts=1):
        if mode == "height":
            img = np.where(self.count > 0, self.hmax, np.nan)
            return img, "height"
        if mode == "binary":
            return (self.count >= min_pts).astype(np.float32), "binary"
        c = self.count.astype(np.float32)
        nz = c[c > 0]
        vmax = np.percentile(nz, clip) if nz.size else 1.0
        img = np.log1p(np.minimum(c, max(vmax, 1.0)))
        return img, "density"


# --------------------------------------------------------------------------
# drawing
# --------------------------------------------------------------------------

def nice_step(span):
    for s in (0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000):
        if span / s <= 12:
            return s
    return 2000


def draw_raster(ax, ras, mode, title, xlabel, ylabel, clip=99.5, min_pts=1,
                grid=True):
    img, kind = ras.image(mode=mode, clip=clip, min_pts=min_pts)
    cmap = {"density": "gray_r", "binary": "gray_r", "height": "viridis"}[kind]
    im = ax.imshow(img, origin="lower", extent=ras.extent, cmap=cmap,
                   interpolation="nearest", aspect="equal")
    ax.set_title(title, fontsize=9)
    ax.set_xlabel(xlabel, fontsize=8)
    ax.set_ylabel(ylabel, fontsize=8)
    ax.tick_params(labelsize=7)
    if grid:
        sx = nice_step(ras.umax - ras.umin)
        sy = nice_step(ras.vmax - ras.vmin)
        ax.xaxis.set_major_locator(MultipleLocator(sx))
        ax.yaxis.set_major_locator(MultipleLocator(sy))
        ax.grid(True, color="tab:red", alpha=0.25, linewidth=0.5)
    return im


def sidecar(out_png, ras, meta):
    """JSON next to the image: how to go from pixels back to the world."""
    doc = dict(meta)
    doc["image"] = os.path.basename(out_png)
    doc["raster"] = {
        "width_px": ras.nu,
        "height_px": ras.nv,
        "resolution_m_per_px": ras.res,
        "extent_world": {"umin": ras.umin, "umax": ras.umax,
                         "vmin": ras.vmin, "vmax": ras.vmax},
        "pixel_to_world": ("u = umin + (col + 0.5) * res ; "
                           "v = vmin + (row + 0.5) * res   "
                           "(row 0 = bottom, origin='lower')"),
        "occupied_cells": int((ras.count > 0).sum()),
        "max_points_per_cell": int(ras.count.max()),
    }
    path = os.path.splitext(out_png)[0] + ".json"
    with open(path, "w") as fh:
        json.dump(doc, fh, indent=2)
    return path


def save(fig, out_png, dpi=150):
    os.makedirs(os.path.dirname(os.path.abspath(out_png)) or ".", exist_ok=True)
    fig.savefig(out_png, dpi=dpi, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------

def cmd_convert(a):
    out = convert_with_cc(a.file, a.outdir, a.fmt)
    print(json.dumps({"converted": out, "format": a.fmt}, indent=2))


def prepare(a):
    """One strided pass -> statistics, drawing frame, storeys."""
    st = scan(a.file, stride=max(getattr(a, "stride", 1), 10))
    lo, hi = st["bbox_min"], st["bbox_max"]
    cx, cy = (lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0
    ang = (principal_angle(st["sample"][:, :2])
           if getattr(a, "auto_rotate", False) else getattr(a, "rotate", 0.0))
    frame = Frame(ang, cx, cy)
    u, v = frame.apply(st["sample"][:, 0], st["sample"][:, 1])
    if not getattr(a, "world_coords", False):
        frame.u0 = math.floor(float(u.min()) * 10) / 10.0
        frame.v0 = math.floor(float(v.min()) * 10) / 10.0
        u, v = u - frame.u0, v - frame.v0
    st["local_min"] = [float(u.min()), float(v.min()), lo[2]]
    st["local_max"] = [float(u.max()), float(v.max()), hi[2]]
    levels = detect_levels(st["z_hist"], st["z_edges"])
    st["levels"] = levels
    st["storeys"] = storeys(levels, z_top=hi[2])
    return st, frame


def slab_from_args(a, st):
    """Decide which horizontal slab to cut for a plan."""
    if a.zmin is not None and a.zmax is not None:
        return a.zmin, a.zmax, "explicit --zmin/--zmax"
    if a.at is not None:
        return a.at - a.thick / 2, a.at + a.thick / 2, f"explicit --at {a.at}"
    sts = st["storeys"]
    if not sts:
        return st["bbox_min"][2], st["bbox_max"][2], "full height (no storey found)"
    idx = max(0, min(a.level, len(sts) - 1))
    cut = sts[idx]["suggested_cut_z"]
    return (cut - a.thick / 2, cut + a.thick / 2,
            f"auto storey {idx} (floor z={sts[idx]['floor_z']}, cut z={cut})")


def cmd_info(a):
    st, frame = prepare(a)
    size = st["size"]
    doc = {
        "file": a.file,
        "n_points_read": st["n_points"],
        "stride_used": max(a.stride, 10),
        "bbox_min_world": [round(v, 3) for v in st["bbox_min"]],
        "bbox_max_world": [round(v, 3) for v in st["bbox_max"]],
        "size_xyz_m": [round(v, 3) for v in size],
        "unit_hint": ("probably metres" if max(size[:2]) < 2000 else
                      "check units - extent is large (mm? survey CRS?)"),
        "principal_angle_deg": round(frame.ang, 2),
        "frame": frame.to_dict(),
        "local_extent": {"min": [round(v, 3) for v in st["local_min"]],
                         "max": [round(v, 3) for v in st["local_max"]]},
        "levels_detected_z": [round(l["z"], 3) for l in st["levels"]],
        "storeys": st["storeys"],
        "next_steps": [
            f"pcview overview {a.file} -o overview.png --auto-rotate",
            f"pcview plan {a.file} -o plan0.png --auto-rotate --level 0",
            f"pcview section {a.file} -o sec.png --auto-rotate --axis y "
            f"--at {round((st['local_min'][1] + st['local_max'][1]) / 2, 2)}",
        ],
    }
    print(json.dumps(doc, indent=2))
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(doc, fh, indent=2)
    return doc


def _slab_raster(a, zmin, zmax, frame, bbox=None):
    """Two streaming passes: extent in the local frame, then the raster."""
    if bbox:
        lo_u, lo_v, hi_u, hi_v = bbox
    else:
        lo_u = lo_v = np.inf
        hi_u = hi_v = -np.inf
        for xyz in iter_xyz(a.file, stride=max(a.stride, 10)):
            m = (xyz[:, 2] >= zmin) & (xyz[:, 2] <= zmax)
            if not m.any():
                continue
            u, v = frame.apply(xyz[m, 0], xyz[m, 1])
            lo_u, hi_u = min(lo_u, u.min()), max(hi_u, u.max())
            lo_v, hi_v = min(lo_v, v.min()), max(hi_v, v.max())
        if not np.isfinite(lo_u):
            raise SystemExit(f"no points in slab z = [{zmin:.3f}, {zmax:.3f}]")
    ras = Raster(lo_u, hi_u, lo_v, hi_v, a.res)
    for xyz in iter_xyz(a.file, stride=a.stride):
        m = (xyz[:, 2] >= zmin) & (xyz[:, 2] <= zmax)
        if not m.any():
            continue
        u, v = frame.apply(xyz[m, 0], xyz[m, 1])
        ras.add(u, v, xyz[m, 2])
    return ras


def write_raw(a, ras):
    """Axis-free image of the raster itself: 1 px = 1 cell, for vectorising."""
    if not getattr(a, "raw", False):
        return None
    img, kind = ras.image(mode=a.mode, clip=a.clip, min_pts=a.min_pts)
    out = os.path.splitext(a.out)[0] + ".raw.png"
    arr = np.flipud(img)
    if kind != "height":
        arr = arr / (arr.max() or 1.0)
        arr = 1.0 - arr                      # points black, empty white
    plt.imsave(out, arr, cmap="gray", vmin=np.nanmin(arr), vmax=np.nanmax(arr))
    return out


def cmd_plan(a):
    st, frame = prepare(a)
    zmin, zmax, src = slab_from_args(a, st)
    ras = _slab_raster(a, zmin, zmax, frame, tuple(a.bbox) if a.bbox else None)
    fig, ax = plt.subplots(figsize=(a.figsize, a.figsize))
    lbl = "local" if not a.world_coords else "world"
    draw_raster(ax, ras, a.mode,
                f"GRUNDRISS / plan  |  {os.path.basename(a.file)}\n"
                f"slab z = {zmin:.2f} .. {zmax:.2f} m  ({src})"
                + (f"  |  rotated {frame.ang:.1f} deg" if frame.ang else ""),
                f"X [m] ({lbl})", f"Y [m] ({lbl})",
                clip=a.clip, min_pts=a.min_pts)
    save(fig, a.out, a.dpi)
    raw = write_raw(a, ras)
    meta = {"command": "plan", "file": a.file,
            "slab_z": [round(zmin, 3), round(zmax, 3)], "slab_source": src,
            "frame": frame.to_dict(), "mode": a.mode, "stride": a.stride,
            "storeys": st["storeys"]}
    js = sidecar(a.out, ras, meta)
    print(json.dumps({"png": a.out, "raw_png": raw, "json": js,
                      "res_m_per_px": ras.res, "size_px": [ras.nu, ras.nv],
                      **meta}, indent=2))


def cmd_section(a):
    st, frame = prepare(a)
    lo, hi = st["local_min"], st["local_max"]
    half = a.thick / 2.0

    if a.line:
        u1, v1, u2, v2 = a.line
        du, dv = u2 - u1, v2 - v1
        L = math.hypot(du, dv)
        if L == 0:
            raise SystemExit("--line has zero length")
        ex, ey = du / L, dv / L
        label = f"line ({u1:.2f},{v1:.2f}) -> ({u2:.2f},{v2:.2f})"

        def project(xyz):
            u, v = frame.apply(xyz[:, 0], xyz[:, 1])
            pu, pv = u - u1, v - v1
            sdist = pu * ex + pv * ey
            tdist = -pu * ey + pv * ex
            m = (np.abs(tdist) <= half) & (sdist >= 0) & (sdist <= L)
            return sdist[m], xyz[m, 2]
        umin, umax = 0.0, L
    else:
        at = a.at
        if at is None:
            at = (lo[1] + hi[1]) / 2 if a.axis == "y" else (lo[0] + hi[0]) / 2
        label = f"{a.axis} = {at:.2f} m (local frame)"
        if a.axis == "y":        # cut perpendicular to Y -> looking along +Y
            def project(xyz):
                u, v = frame.apply(xyz[:, 0], xyz[:, 1])
                m = np.abs(v - at) <= half
                return u[m], xyz[m, 2]
            umin, umax = lo[0], hi[0]
        else:                    # cut perpendicular to X -> looking along +X
            def project(xyz):
                u, v = frame.apply(xyz[:, 0], xyz[:, 1])
                m = np.abs(u - at) <= half
                return v[m], xyz[m, 2]
            umin, umax = lo[1], hi[1]

    ras = Raster(umin, umax, lo[2], hi[2], a.res)
    total = 0
    for xyz in iter_xyz(a.file, stride=a.stride):
        u, z = project(xyz)
        if u.size:
            total += int(u.size)
            ras.add(u, z)
    if total == 0:
        raise SystemExit(f"no points within {a.thick} m of {label}")

    h = a.figsize * (ras.vmax - ras.vmin) / max(ras.umax - ras.umin, 1e-6)
    fig, ax = plt.subplots(figsize=(a.figsize, max(2.0, min(h + 1.2, a.figsize))))
    draw_raster(ax, ras, a.mode,
                f"SCHNITT / section  |  {os.path.basename(a.file)}\n"
                f"{label}   thickness {a.thick:.2f} m   ({total:,} pts)"
                + (f"   |  frame rotated {frame.ang:.1f} deg" if frame.ang else ""),
                "distance along section [m]", "Z [m]",
                clip=a.clip, min_pts=a.min_pts)
    save(fig, a.out, a.dpi)
    raw = write_raw(a, ras)
    meta = {"command": "section", "file": a.file, "cut": label,
            "thickness_m": a.thick, "points_in_slab": total,
            "frame": frame.to_dict(), "mode": a.mode, "stride": a.stride}
    js = sidecar(a.out, ras, meta)
    print(json.dumps({"png": a.out, "raw_png": raw, "json": js,
                      "res_m_per_px": ras.res, **meta}, indent=2))


def cmd_slices(a):
    st, frame = prepare(a)
    lo, hi = st["bbox_min"], st["bbox_max"]
    zs = np.linspace(lo[2], hi[2], a.n + 1)
    cols = min(4, a.n)
    rows = int(math.ceil(a.n / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(4.4 * cols, 4.4 * rows))
    axes = np.atleast_1d(axes).ravel()
    infos = []
    for i in range(a.n):
        zmin, zmax = float(zs[i]), float(zs[i + 1])
        try:
            ras = _slab_raster(a, zmin, zmax, frame)
        except SystemExit:
            axes[i].set_visible(False)
            continue
        draw_raster(axes[i], ras, a.mode, f"z = {zmin:.2f} .. {zmax:.2f} m",
                    "X [m]", "Y [m]", clip=a.clip, min_pts=a.min_pts)
        infos.append({"slice": i, "z": [round(zmin, 3), round(zmax, 3)],
                      "occupied_cells": int((ras.count > 0).sum())})
    for j in range(a.n, len(axes)):
        axes[j].set_visible(False)
    fig.suptitle(f"horizontal slices  |  {os.path.basename(a.file)}", fontsize=11)
    save(fig, a.out, a.dpi)
    doc = {"png": a.out, "slices": infos, "frame": frame.to_dict(),
           "storeys": st["storeys"]}
    with open(os.path.splitext(a.out)[0] + ".json", "w") as fh:
        json.dump(doc, fh, indent=2)
    print(json.dumps(doc, indent=2))


def cmd_overview(a):
    st, frame = prepare(a)
    lo, hi = st["bbox_min"], st["bbox_max"]
    llo, lhi = st["local_min"], st["local_max"]
    sts = st["storeys"]

    # panel 1: the most informative single view = plan slab of the first storey
    if sts:
        cut = sts[0]["suggested_cut_z"]
        zmin, zmax = cut - 0.1, cut + 0.1
        plan_title = f"plan, slab z = {zmin:.2f} .. {zmax:.2f} m (storey 0)"
    else:
        zmin, zmax = lo[2], hi[2]
        plan_title = "top view (all points, no storey detected)"
    top = _slab_raster(a, zmin, zmax, frame)

    front = Raster(llo[0], lhi[0], lo[2], hi[2], a.res)   # looking along +Y
    side = Raster(llo[1], lhi[1], lo[2], hi[2], a.res)    # looking along +X
    for xyz in iter_xyz(a.file, stride=a.stride):
        u, v = frame.apply(xyz[:, 0], xyz[:, 1])
        front.add(u, xyz[:, 2])
        side.add(v, xyz[:, 2])

    fig = plt.figure(figsize=(14, 10))
    gs = fig.add_gridspec(2, 2, height_ratios=[1.45, 1])
    draw_raster(fig.add_subplot(gs[0, 0]), top, a.mode, plan_title,
                "X [m] (local)", "Y [m] (local)", clip=a.clip)
    draw_raster(fig.add_subplot(gs[0, 1]), front, a.mode,
                "projection of ALL points, looking along +Y",
                "X [m] (local)", "Z [m]", clip=a.clip)
    draw_raster(fig.add_subplot(gs[1, 0]), side, a.mode,
                "projection of ALL points, looking along +X",
                "Y [m] (local)", "Z [m]", clip=a.clip)

    ax4 = fig.add_subplot(gs[1, 1])
    centers = 0.5 * (st["z_edges"][:-1] + st["z_edges"][1:])
    ax4.barh(centers, st["z_hist"],
             height=float(st["z_edges"][1] - st["z_edges"][0]), color="0.4")
    for lv in st["levels"]:
        ax4.axhline(lv["z"], color="tab:blue", lw=1)
    for stt in sts:
        ax4.axhline(stt["suggested_cut_z"], color="tab:red", lw=1, ls="--")
        ax4.text(ax4.get_xlim()[1], stt["suggested_cut_z"],
                 f" storey {stt['index']}: cut {stt['suggested_cut_z']:.2f}",
                 color="tab:red", fontsize=7, va="center")
    ax4.set_title("height histogram - blue = level, red dashed = suggested cut",
                  fontsize=9)
    ax4.set_xlabel("points", fontsize=8)
    ax4.set_ylabel("Z [m]", fontsize=8)
    ax4.tick_params(labelsize=7)

    fig.suptitle(
        f"{os.path.basename(a.file)}   |   {st['n_points']:,} pts scanned   |   "
        f"{hi[0]-lo[0]:.1f} x {hi[1]-lo[1]:.1f} x {hi[2]-lo[2]:.1f} m   |   "
        f"{len(sts)} storey(s)"
        + (f"   |   frame rotated {frame.ang:.1f} deg" if frame.ang else ""),
        fontsize=11)
    save(fig, a.out, a.dpi)
    doc = {"png": a.out, "n_points_scanned": st["n_points"],
           "bbox_min_world": [round(v, 3) for v in lo],
           "bbox_max_world": [round(v, 3) for v in hi],
           "local_extent": {"min": [round(v, 3) for v in llo],
                            "max": [round(v, 3) for v in lhi]},
           "storeys": sts, "frame": frame.to_dict()}
    with open(os.path.splitext(a.out)[0] + ".json", "w") as fh:
        json.dump(doc, fh, indent=2)
    print(json.dumps(doc, indent=2))


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def common(p, default_out):
    p.add_argument("file")
    p.add_argument("-o", "--out", default=default_out)
    p.add_argument("--res", type=float, default=0.02,
                   help="raster resolution in metres per pixel (default 0.02)")
    p.add_argument("--stride", type=int, default=1,
                   help="use every Nth point (speed/preview)")
    p.add_argument("--mode", choices=["density", "binary", "height"],
                   default="density")
    p.add_argument("--clip", type=float, default=99.5,
                   help="percentile clip for density rendering")
    p.add_argument("--min-pts", type=int, default=1,
                   help="binary mode: cells with >= N points become black")
    p.add_argument("--dpi", type=int, default=150)
    p.add_argument("--figsize", type=float, default=11.0)
    p.add_argument("--rotate", type=float, default=0.0,
                   help="rotate XY by this angle (deg) around the centre")
    p.add_argument("--auto-rotate", action="store_true",
                   help="auto axis-align the footprint (min-area box)")
    p.add_argument("--world-coords", action="store_true",
                   help="label axes in original world coordinates instead of "
                        "a local origin at the cloud corner")
    p.add_argument("--raw", action="store_true",
                   help="additionally write <out>.raw.png: the bare raster, "
                        "1 px = 1 cell, no axes (for vectorising)")
    return p


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="pcview", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("info", help="statistics, storeys, suggested cut heights")
    p.add_argument("file")
    p.add_argument("--stride", type=int, default=10)
    p.add_argument("--rotate", type=float, default=0.0)
    p.add_argument("--auto-rotate", action="store_true")
    p.add_argument("--world-coords", action="store_true")
    p.add_argument("--json", default=None)
    p.set_defaults(func=cmd_info)

    p = common(sub.add_parser("overview", help="contact sheet"), "overview.png")
    p.set_defaults(func=cmd_overview)

    p = common(sub.add_parser("plan", help="floor plan from a horizontal slab"),
               "plan.png")
    p.add_argument("--zmin", type=float, default=None)
    p.add_argument("--zmax", type=float, default=None)
    p.add_argument("--level", type=int, default=0,
                   help="storey index when zmin/zmax are not given")
    p.add_argument("--at", type=float, default=None,
                   help="cut height Z; slab becomes at +/- thick/2")
    p.add_argument("--thick", type=float, default=0.20,
                   help="slab thickness for the auto cut (default 0.20 m)")
    p.add_argument("--bbox", type=float, nargs=4, default=None,
                   metavar=("XMIN", "YMIN", "XMAX", "YMAX"),
                   help="crop/zoom to this window (rotated frame)")
    p.set_defaults(func=cmd_plan)

    p = common(sub.add_parser("section", help="vertical section"), "section.png")
    p.add_argument("--axis", choices=["x", "y"], default="y",
                   help="cut perpendicular to this axis")
    p.add_argument("--at", type=float, default=None,
                   help="coordinate of the cut in the LOCAL frame "
                        "(default: centre)")
    p.add_argument("--line", type=float, nargs=4, default=None,
                   metavar=("U1", "V1", "U2", "V2"),
                   help="arbitrary section line in LOCAL coordinates, "
                        "instead of --axis/--at")
    p.add_argument("--thick", type=float, default=0.20)
    p.set_defaults(func=cmd_section)

    p = sub.add_parser("convert",
                       help="convert e57/pcd/bin/... to LAS via CloudCompare CLI")
    p.add_argument("file")
    p.add_argument("--outdir", default="converted")
    p.add_argument("--fmt", default="LAS")
    p.set_defaults(func=cmd_convert)

    p = common(sub.add_parser("slices", help="stack of horizontal slices"),
               "slices.png")
    p.add_argument("--n", type=int, default=8)
    p.add_argument("--bbox", type=float, nargs=4, default=None)
    p.set_defaults(func=cmd_slices)

    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main() and 0)
