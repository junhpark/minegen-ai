"""Tunnel cross-section profile + excavation-envelope geometry (rules 65–67).

This is the LOW-LEVEL shared module: both the Phase 04 Hybrid-A* feasibility
check and the Phase 06 mesh builder consume it, so the search validates
exactly the geometry the mesh will excavate. It must not import the search
or the mesh builder.

The centerline is the tunnel FLOOR centerline; profile dimensions come
exclusively from ``RampConstraints``; the circular crown radius is DERIVED
from (width, height, wall_height). The engineering profile area is the exact
ANALYTIC circular D-profile area — the tessellated polygon area is reported
separately so nominal excavation volume never depends on ``arch_segments``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from minegen.core.models import DesignConfig, RampConstraints, TunnelProfile

FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True)
class ProfileShape:
    """Closed horseshoe cross-section in local (right, up) coordinates with
    the floor centerline at the origin. Vertex order (K = arch_segments + 3):
    floor_R, wall_R(top), arch interior …, wall_L(top), floor_L (counter-
    clockwise); the closing edge floor_L → floor_R is the floor."""

    points: FloatArray  # (K, 2) local (x=right, y=up), counter-clockwise
    mesh_area: float  # tessellated polygon area (shoelace)
    analytic_area: float  # exact rectangle + circular-segment area (rule 67)
    perimeter_u: FloatArray  # (K+1,) cumulative perimeter fraction incl. seam
    crown_radius: float
    crown_center_y: float
    centroid: FloatArray  # (2,) polygon centroid (cap fan apex, rule 66)

    @property
    def k(self) -> int:
        return int(self.points.shape[0])

    @property
    def tessellation_bias_pct(self) -> float:
        """(mesh − analytic) / analytic × 100 — the inscribed polygon is
        always smaller, so this is ≤ 0 and shrinks ~1/n² with arch_segments."""
        return (self.mesh_area - self.analytic_area) / self.analytic_area * 100.0


def floor_edge_index(shape: ProfileShape) -> int:
    """Index of the profile EDGE that is the floor, read from the polygon
    geometry (edge ``j`` joins points ``j`` and ``j + 1 mod K``): the unique
    edge whose both endpoints lie on the floor line (local up = 0, the floor
    centerline datum). Never a hard-coded index — the horseshoe's vertex
    order is an implementation detail this helper isolates (Phase 20D.1.1)."""
    y = shape.points[:, 1]
    on_floor = np.isclose(y, 0.0, atol=1e-9)
    both = on_floor & np.roll(on_floor, -1)
    idx = np.flatnonzero(both)
    if idx.size != 1:
        raise ValueError(f"profile has {idx.size} floor edges, expected exactly one")
    return int(idx[0])


def wall_edge_indices(shape: ProfileShape) -> tuple[int, int]:
    """The two vertical WALL edges: the edges sharing exactly one vertex with
    the floor edge (the edge before it and the edge after it)."""
    f = floor_edge_index(shape)
    k = shape.k
    return ((f - 1) % k, (f + 1) % k)


#: secondary-development RENDER tessellation relative to the main ramp
#: (Phase 20B closeout v3 §4.F): arch segments halved (floor ≥ 4),
#: subdivision spacing doubled. The engineering polyline vertices are always
#: rings — nothing is dropped. Lives here (not in development_mesh) so the
#: ramp sweep can build a child access's envelope without importing it.
SECONDARY_ARCH_DIVISOR = 2
SECONDARY_ARCH_MIN = 4
SECONDARY_SPACING_FACTOR = 2.0


def secondary_profile(profile: TunnelProfile) -> TunnelProfile:
    """Coarser RENDER tessellation for secondary developments (§4.F); the
    engineering dimensions (from ``RampConstraints``) are untouched."""
    return profile.model_copy(
        update={
            "arch_segments": max(
                SECONDARY_ARCH_MIN, profile.arch_segments // SECONDARY_ARCH_DIVISOR
            ),
            "ring_max_spacing": profile.ring_max_spacing * SECONDARY_SPACING_FACTOR,
        }
    )


def build_profile(ramp: RampConstraints, profile: TunnelProfile) -> ProfileShape:
    width = ramp.tunnel_width
    height = ramp.tunnel_height
    wall_h = profile.wall_height
    if wall_h >= height:
        raise ValueError(
            f"wall_height ({wall_h:g}) must be smaller than tunnel_height ({height:g})"
        )
    a = width / 2.0
    rise = height - wall_h
    crown_radius = (a * a + rise * rise) / (2.0 * rise)
    center_y = height - crown_radius  # arch circle center on the profile axis
    # exact analytic area: wall rectangle + circular segment above the chord
    # at wall height (chord half-length a, central angle 2·asin(a/Rc))
    theta = 2.0 * math.asin(min(1.0, a / crown_radius))
    analytic_area = width * wall_h + crown_radius * crown_radius * (theta - math.sin(theta)) / 2.0
    # arch from wall_R top (a, wall_h) counter-clockwise over the crown
    theta_r = math.atan2(wall_h - center_y, a)
    theta_l = math.atan2(wall_h - center_y, -a)
    n = profile.arch_segments
    if theta_l < theta_r:
        theta_l += 2.0 * math.pi
    thetas = np.linspace(theta_r, theta_l, n + 1)
    arch = np.column_stack(
        [crown_radius * np.cos(thetas), center_y + crown_radius * np.sin(thetas)]
    )
    pts = np.vstack(
        [
            [a, 0.0],  # floor_R
            arch,  # wall_R top … wall_L top (n+1 points)
            [-a, 0.0],  # floor_L
        ]
    )
    # shoelace area (must be positive: counter-clockwise by construction)
    x, y = pts[:, 0], pts[:, 1]
    xn, yn = np.roll(x, -1), np.roll(y, -1)
    mesh_area = 0.5 * float(np.sum(x * yn - xn * y))
    if mesh_area <= 0:
        raise ValueError("profile construction is not counter-clockwise")
    cx = float(np.sum((x + xn) * (x * yn - xn * y)) / (6.0 * mesh_area))
    cy = float(np.sum((y + yn) * (x * yn - xn * y)) / (6.0 * mesh_area))
    edges = np.linalg.norm(np.diff(np.vstack([pts, pts[:1]]), axis=0), axis=1)
    perim = float(edges.sum())
    u = np.concatenate([[0.0], np.cumsum(edges)]) / perim
    return ProfileShape(
        points=pts,
        mesh_area=mesh_area,
        analytic_area=analytic_area,
        perimeter_u=u,
        crown_radius=crown_radius,
        crown_center_y=center_y,
        centroid=np.array([cx, cy]),
    )


def required_clearance(cfg: DesignConfig, ramp: RampConstraints, profile: TunnelProfile) -> float:
    """Centerline clearance that keeps the whole excavation envelope outside
    the orebody exclusion buffer: buffer + the profile's farthest point from
    the floor centerline (half width sideways, full height up). ONE
    definition, shared by the layout-v2 search and the level builder
    (moved here from ``layout.search`` in Phase 20C.2A; the search
    re-exports it unchanged)."""
    return cfg.orebody_exclusion_buffer + math.hypot(ramp.tunnel_width / 2.0, ramp.tunnel_height)


def profile_envelope_reach(ramp: RampConstraints, profile: TunnelProfile) -> float:
    """Maximal distance of any profile vertex from the floor centerline
    (5.0 m for the default 5×5 profile — the crown apex). The 1-Lipschitz
    sufficient-condition margin for isotropic exclusion clearance; the
    direction-aware feasibility check below is the exact contract."""
    shape = build_profile(ramp, profile)
    return float(np.linalg.norm(shape.points, axis=1).max())


def row_norms(rows: FloatArray) -> FloatArray:
    """Euclidean norm of every row of an (N, 3) float64 array, shape (N, 1) —
    the SAME expression ``np.linalg.norm(rows, axis=1, keepdims=True)``
    evaluates internally (``sqrt(add.reduce(x * x, axis))``), so the result is
    bit-identical; only the per-call argument handling of ``linalg.norm`` is
    skipped. That handling dominates when N is 1–4, which is what the junction
    bisection asks for several hundred thousand times per mine."""
    out: FloatArray = np.sqrt(np.add.reduce(rows * rows, axis=1, keepdims=True))
    return out


#: column orders of the cross product: (a_y b_z − a_z b_y, a_z b_x − a_x b_z, a_x b_y − a_y b_x)
_YZX = np.array([1, 2, 0], dtype=np.intp)
_ZXY = np.array([2, 0, 1], dtype=np.intp)


def cross_rows(a: FloatArray, b: FloatArray) -> FloatArray:
    """Row-wise cross product of two (N, 3) float64 arrays — the SAME three
    multiply-then-subtract expressions ``np.cross`` evaluates for 3-vectors
    (no fused multiply-add on either path), so the result is bit-identical;
    ``np.cross`` spends most of a small call re-ordering axes. The result is
    written into a fresh C-contiguous array, as ``np.cross`` returns one: a
    column-permuted temporary is laid out differently in memory, and a later
    ``einsum`` over it then sums in another order (measured: equal values in,
    different last bits out)."""
    out = np.empty((a.shape[0], 3), dtype=np.float64)
    np.multiply(a[:, _YZX], b[:, _ZXY], out=out)
    out -= a[:, _ZXY] * b[:, _YZX]
    return out


def gravity_frames(tangents: FloatArray) -> tuple[FloatArray, FloatArray]:
    """Vectorized rule-26 gravity-aligned frame for N unit tangents:
    ``up = normalize(Z − (Z·t)t)``, ``right = t × up`` — row-for-row equal to
    ``core.coordinates.gravity_aligned_frame`` (tested). Requires non-vertical
    tangents (guaranteed: grade ≤ max_gradient)."""
    t = np.asarray(tangents, dtype=np.float64)
    up = -t[:, 2:3] * t
    up[:, 2] += 1.0
    up = up / row_norms(up)
    return cross_rows(t, up), up


def boundary_points(centers: FloatArray, tangents: FloatArray, shape: ProfileShape) -> FloatArray:
    """Excavation-envelope sample points: the K profile vertices swept to
    every (center, tangent) with the shared gravity-aligned frame →
    ``(N, K, 3)``. This single function feeds BOTH the Phase 04 feasibility
    check and the Phase 06 mesh, so they validate identical geometry."""
    right, up = gravity_frames(tangents)
    x = shape.points[:, 0]
    y = shape.points[:, 1]
    return (
        centers[:, None, :]
        + x[None, :, None] * right[:, None, :]
        + y[None, :, None] * up[:, None, :]
    )
