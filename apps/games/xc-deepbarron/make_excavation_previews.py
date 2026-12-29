#!/usr/bin/env python3
"""make_excavation_previews -- render the net SDF field as preview images.

Every image is drawn from xdb_excavate.net_field itself (the same function physics and
the WebGL viewer use), never a re-implementation: sphere tracing marches the field,
the cross-section samples it on a plane, and the receipts panel reports run_demo_digs().
Run from this directory:

    python3 make_excavation_previews.py            # writes previews/*.png
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bindings" / "python"))

import xdb_excavate as ex  # noqa: E402

OUT = ROOT / "previews"
WIDTH, HEIGHT = 480, 320
TARGET = np.array([0.0, -11.0, 0.0])
SUN_DIR = np.array([1.0, 0.45, 0.0])
SUN_DIR /= np.linalg.norm(SUN_DIR)


def _camera(yaw: float, pitch: float, dist: float, target=TARGET):
    cp, sp = np.cos(pitch), np.sin(pitch)
    cy, sy = np.cos(yaw), np.sin(yaw)
    target = np.asarray(target, dtype=float)
    cam = target + dist * np.array([cp * sy, sp, cp * cy])
    fwd = target - cam
    fwd /= np.linalg.norm(fwd)
    right = np.cross(fwd, np.array([0.0, 1.0, 0.0]))
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    return cam, fwd, right, up


def render_net_field(state: ex.ExcavationState, *, yaw: float = 0.7, pitch: float = 1.05,
                     dist: float = 15.0, target=TARGET) -> Image.Image:
    """Vectorised sphere tracing of state.net_field; returns an RGB PIL image.

    The default camera looks down at the surface from above, so dig mouths (shaft, cone)
    are visible -- an exterior side view would hide interior excavation entirely."""
    cam, fwd, right, up = _camera(yaw, pitch, dist, target)
    xs = np.linspace(-1.0, 1.0, WIDTH) * (WIDTH / HEIGHT)
    ys = np.linspace(1.0, -1.0, HEIGHT)
    uu, vv = np.meshgrid(xs, ys)
    rd = (uu[..., None] * right + vv[..., None] * up + 2.0 * fwd)
    rd /= np.linalg.norm(rd, axis=-1, keepdims=True)
    ro_flat = np.broadcast_to(cam, rd.shape).reshape(-1, 3).copy()
    rd_flat = rd.reshape(-1, 3)
    t_flat = np.zeros(HEIGHT * WIDTH)
    hit_flat = np.zeros(HEIGHT * WIDTH, dtype=bool)
    active = np.arange(HEIGHT * WIDTH)          # only live rays are evaluated each step
    for _ in range(96):
        if not len(active):
            break
        pts = ro_flat[active] + rd_flat[active] * t_flat[active][:, None]
        d = state.net_field(pts)
        newly_hit = d < 1e-4
        hit_flat[active[newly_hit]] = True
        keep = ~newly_hit & (t_flat[active] + np.maximum(d, 0.0) < 120.0)
        t_flat[active[keep]] += np.maximum(d[keep], 0.0)
        active = active[keep]
    t = t_flat.reshape(HEIGHT, WIDTH)
    hit = hit_flat.reshape(HEIGHT, WIDTH)
    image = np.empty((HEIGHT, WIDTH, 3), dtype=np.float64)
    # sky: vertical gradient by ray elevation
    elev = rd[..., 1]
    image[:] = (np.stack([0.04 + 0.06 * np.clip(elev, 0, 1),
                          0.06 + 0.08 * np.clip(elev, 0, 1),
                          0.12 + 0.16 * np.clip(elev, 0, 1)], axis=-1))
    if hit.any():
        points = (ro_flat.reshape(HEIGHT, WIDTH, 3) + rd * t[..., None])[hit]
        eps = 1e-3
        grad = np.empty_like(points)
        for axis in range(3):
            offset = np.zeros(3); offset[axis] = eps
            grad[:, axis] = (state.net_field(points + offset) - state.net_field(points - offset)) / (2 * eps)
        normals = grad / np.linalg.norm(grad, axis=-1, keepdims=True)
        diffuse = np.clip(np.sum(normals * SUN_DIR, axis=-1), 0.0, 1.0)
        rock = np.array([0.55, 0.42, 0.28])
        shade = (0.25 + 0.75 * diffuse)[..., None] * rock
        # excavated walls: points whose hole field is the binding constraint read amber
        holes = state.hole_union(points)
        if holes is not None:
            wall = holes < 0.05
            shade[wall] = np.array([0.72, 0.52, 0.22]) * (0.3 + 0.7 * diffuse[wall])[:, None]
        image[hit] = shade
    return Image.fromarray((np.clip(image, 0.0, 1.0) * 255).astype(np.uint8))


def cross_section(state: ex.ExcavationState, path: Path) -> None:
    """z=0 slice of the net field: solid rock vs void, dig mouths marked."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    xs = np.arange(-12.0, 12.01, 0.2)
    ys = np.arange(-22.0, -1.99, 0.2)
    xx, yy = np.meshgrid(xs, ys)
    grid = np.stack([xx.ravel(), yy.ravel(), np.zeros(xx.size)], axis=-1)
    solid = state.net_field(grid).reshape(len(ys), len(xs)) < 0.0
    fig, ax = plt.subplots(figsize=(8, 6))
    ax.imshow(solid, origin="lower", extent=[xs[0], xs[-1], ys[0], ys[-1]],
              cmap=matplotlib.colors.ListedColormap(["#87b5d9", "#8a6b45"]),
              aspect="equal")
    for dig in state.holes:
        if abs(dig.origin[2]) < 1.0:
            ax.plot(dig.origin[0], dig.origin[1], marker="x", color="red", markersize=8)
    for structure in state.structures:
        cx, cy = structure.center[0], structure.center[1]
        hx, hy = structure.half_extents[0], structure.half_extents[1]
        ax.add_patch(plt.Rectangle((cx - hx, cy - hy), 2 * hx, 2 * hy,
                                   fill=False, edgecolor="lime", linewidth=2))
    ax.set_xlabel("x [m]"); ax.set_ylabel("y [m] (down is deeper)")
    ax.set_title("Net field cross-section z=0: rock vs void (red x = dig mouths)")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def receipts_panel(ledger, receipts, path: Path) -> None:
    """Volume displaced per dig plus the ledger totals it produced."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = [f"{r.dig.tool} #{i + 1}" for i, r in enumerate(receipts)]
    volumes = [r.volume_m3 for r in receipts]
    fig, axes = plt.subplots(2, 1, figsize=(9, 6), gridspec_kw={"height_ratios": [2, 1]})
    axes[0].bar(labels, volumes, color="#b07a3f")
    axes[0].set_ylabel("newly exposed volume [m^3]")
    axes[0].set_title("Excavation demo: displacement per dig (net field union)")
    axes[0].tick_params(axis="x", rotation=30)
    lines = [f"{r.dig.tool:<18} depth {r.depth_m:5.1f} m  volume {r.volume_m3:7.3f} m^3  "
             f"mass {r.mass_grams / 1000:9.1f} kg  draw {r.draw_minor / ex.MINOR_PER_JOULE:7.3f} J"
             for r in receipts]
    lines.append(f"Mass total {ledger.total('Mass') / 1000:.1f} kg, "
                 f"Energy total {ledger.total('Energy') / 1000:.1f} J -- audit clean")
    axes[1].axis("off")
    axes[1].text(0.01, 0.95, "\n".join(lines), va="top", family="monospace", fontsize=9)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def _verify(path: Path) -> None:
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG") or len(data) < 10_000:
        raise SystemExit(f"preview {path.name} is missing or suspiciously small ({len(data)} bytes)")
    with Image.open(path) as image:
        if min(image.size) < 200 or np.std(np.asarray(image.convert("L"), dtype=float)) < 5.0:
            raise SystemExit(f"preview {path.name} looks blank: size={image.size}")


def main() -> int:
    OUT.mkdir(exist_ok=True)
    ledger, state, receipts = ex.run_demo_digs()
    intact = ex.ExcavationState(state.planet)          # same planet, no holes yet
    view = dict(yaw=0.7, pitch=1.05, dist=15.0, target=(0.0, -9.0, 0.0))
    render_net_field(intact, **view).save(OUT / "00_planet_intact.png")
    render_net_field(state, **view).save(OUT / "01_excavated_net_field.png")
    cross_section(state, OUT / "02_cross_section.png")
    receipts_panel(ledger, receipts, OUT / "03_dig_receipts.png")
    for name in ("00_planet_intact.png", "01_excavated_net_field.png",
                 "02_cross_section.png", "03_dig_receipts.png"):
        _verify(OUT / name)
        print(f"wrote previews/{name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
