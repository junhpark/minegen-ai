"""Tunnel mesh: gravity-aligned sweep of the Phase 05 effective centerline
(CLAUDE.md rules 65–67).

The centerline is the tunnel FLOOR centerline. Every ring uses the existing
``core.coordinates.gravity_aligned_frame`` (rule 26); the profile plane is
perpendicular to the 3D tangent, so nominal excavation volume is
``profileArea × 3D length`` with NO grade cosine correction (rule 67).

Phase 06 may linearly subdivide the validated polyline but never smooths,
spline-fits, moves, or otherwise redesigns it (rule 65). The logical mesh
(tube + removable portal/terminal caps) must be manifold, watertight,
non-degenerate and consistently outward-oriented, and the full excavation
envelope is checked against hard spatial exclusions with a portal
profile-burial transition (rule 66). Failures are explicit — invalid
geometry is never persisted silently.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
import numpy.typing as npt

from minegen.core.coordinates import gravity_aligned_frame
from minegen.core.models import RampConstraints, TunnelProfile
from minegen.design.constraints import RejectionReason
from minegen.design.cost_field import DesignCostEvaluator
from minegen.design.progress import StepCallback

if TYPE_CHECKING:
    from minegen.design.junctions import (
        CapCut,
        FloorClip,
    )
from minegen.design.profile import (
    ProfileShape,
    boundary_points,
    build_profile,
    cross_rows,
)

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]

VOLUME_QA_TOLERANCE_PCT = 1.0  # |mesh − nominal| / nominal acceptance (rule 67)


# --------------------------------------------------------------------------- #
# 1. Profile (rule 67: crown radius is derived, dimensions from RampConstraints)
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# 2. Ring sampling (rule 65: linear subdivision only, never redesign)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class RingChain:
    """Ring centers + unit tangents along the whole decline. Segment boundary
    rings are shared (one logical ring, rule 66) and use the Phase 05 shared
    boundary tangent."""

    centers: FloatArray  # (R, 3) on the effective centerline, exactly
    tangents: FloatArray  # (R, 3) unit
    chainage: FloatArray  # (R,) cumulative 3D arc length
    segment_of_interval: IntArray  # (R-1,) segment index owning ring gap i..i+1
    boundary_rings: IntArray  # ring index of each segment boundary (incl. ends)
    max_local_turn_deg: float


def _within(a: FloatArray, b: FloatArray, points: FloatArray, radius: float) -> bool:
    """True when segment a→b passes within ``radius`` of any of ``points``."""
    ab = b - a
    ab2 = float(np.dot(ab, ab))
    if ab2 <= 1e-24:
        return bool(np.min(np.linalg.norm(points - a[None, :], axis=1)) <= radius)
    t = np.clip(((points - a[None, :]) @ ab) / ab2, 0.0, 1.0)
    foot = a[None, :] + t[:, None] * ab[None, :]
    return bool(np.min(np.linalg.norm(points - foot, axis=1)) <= radius)


def _edge_subdivision(
    a: FloatArray,
    b: FloatArray,
    max_spacing: float,
    refine_near: FloatArray | None,
    refine_radius: float,
    refine_spacing: float | None,
) -> list[float]:
    """Interior subdivision fractions of polyline edge a→b (rule 65: linear
    on the polyline). The edge is first split at ``max_spacing``; then ONLY
    the coarse sub-intervals passing within ``refine_radius`` of a
    ``refine_near`` point (Phase 20D.1: the declared junction points) are
    split again at ``refine_spacing``. Fine rings therefore never extend
    farther than one coarse interval (≤ ``max_spacing``) beyond the window —
    the refinement is local to the junction, not to the polyline edge."""
    length = float(np.linalg.norm(b - a))
    n_coarse = max(1, math.ceil(length / max_spacing))  # unchanged pre-20D.1 split
    coarse = [i / n_coarse for i in range(n_coarse + 1)]
    refine = (
        refine_near is not None
        and refine_spacing is not None
        and refine_spacing < max_spacing
        and refine_near.shape[0] > 0
    )
    out: list[float] = []
    for f0, f1 in pairwise(coarse):
        if f0 > 0.0:
            out.append(f0)
        if not refine:
            continue
        assert refine_near is not None and refine_spacing is not None
        p0 = a + f0 * (b - a)
        p1 = a + f1 * (b - a)
        if not _within(p0, p1, refine_near, refine_radius):
            continue
        # ceil with a guard so 2.0000000001 / 0.5 is 4 fine pieces, not 5
        n_fine = max(1, math.ceil(length * (f1 - f0) / refine_spacing - 1e-9))
        out.extend(f0 + (f1 - f0) * (m / n_fine) for m in range(1, n_fine))
    return out


def build_ring_chain(
    segments: list[dict[str, Any]],
    max_spacing: float,
    *,
    refine_near: FloatArray | None = None,
    refine_radius: float = 0.0,
    refine_spacing: float | None = None,
) -> RingChain:
    """Rings on the effective centerlines: every polyline vertex is a ring and
    long edges are split linearly. Consecutive segments share their boundary
    ring. Tangents: boundary rings use the persisted shared boundary tangent;
    interior polyline vertices use the normalized mean of adjacent chord
    directions; subdivision rings use the chord direction. All ring centers
    lie EXACTLY on the validated polyline (rule 65).

    Phase 20D.1: the coarse sub-intervals passing within ``refine_radius``
    of a ``refine_near`` point are subdivided again at ``refine_spacing`` —
    a junction-local resolution change (still linear on the polyline; fine
    rings reach at most one ``max_spacing`` interval beyond the window) so
    junction apertures are resolved at a fraction of the tunnel width."""
    centers: list[FloatArray] = []
    tangents: list[FloatArray] = []
    seg_of_interval: list[int] = []
    boundary_rings = [0]
    for si, seg in enumerate(segments):
        pts = np.asarray(seg["effectiveCenterline"]["points"], dtype=np.float64).reshape(-1, 3)
        t_start = np.asarray(seg["boundaryTangents"]["start"], dtype=np.float64)
        t_end = np.asarray(seg["boundaryTangents"]["end"], dtype=np.float64)
        chords = np.diff(pts, axis=0)
        lens = np.linalg.norm(chords, axis=1)
        dirs = chords / np.maximum(lens, 1e-12)[:, None]
        seg_centers: list[FloatArray] = []
        seg_tangents: list[FloatArray] = []
        for j in range(len(pts) - 1):
            # vertex ring j
            if j == 0:
                tan = t_start
            else:
                tan = dirs[j - 1] + dirs[j]
                tan = tan / max(float(np.linalg.norm(tan)), 1e-12)
            seg_centers.append(pts[j])
            seg_tangents.append(tan)
            # linear subdivision of the edge (rule 65: on the polyline exactly)
            for f in _edge_subdivision(
                pts[j], pts[j + 1], max_spacing, refine_near, refine_radius, refine_spacing
            ):
                seg_centers.append(pts[j] * (1.0 - f) + pts[j + 1] * f)
                seg_tangents.append(dirs[j])
        seg_centers.append(pts[-1])
        seg_tangents.append(t_end)
        if si == 0:
            centers.extend(seg_centers)
            tangents.extend(seg_tangents)
        else:
            # shared boundary ring: the previous segment already emitted it;
            # its tangent is the shared boundary tangent on both sides
            centers.extend(seg_centers[1:])
            tangents.extend(seg_tangents[1:])
        seg_of_interval.extend([si] * (len(seg_centers) - 1))
        boundary_rings.append(len(centers) - 1)
    c = np.asarray(centers)
    t = np.asarray(tangents)
    t = t / np.linalg.norm(t, axis=1, keepdims=True)
    steps = np.linalg.norm(np.diff(c, axis=0), axis=1)
    chainage = np.concatenate([[0.0], np.cumsum(steps)])
    # local turn between consecutive chords (the faceting bound, rule 65)
    d = np.diff(c, axis=0)
    d = d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-12)
    cosines = np.clip(np.einsum("ij,ij->i", d[:-1], d[1:]), -1.0, 1.0)
    max_turn = float(np.degrees(np.arccos(cosines).max())) if len(cosines) else 0.0
    return RingChain(
        centers=c,
        tangents=t,
        chainage=chainage,
        segment_of_interval=np.asarray(seg_of_interval, dtype=np.int64),
        boundary_rings=np.asarray(boundary_rings, dtype=np.int64),
        max_local_turn_deg=max_turn,
    )


# --------------------------------------------------------------------------- #
# 3. Sweep + logical mesh (rule 66)
# --------------------------------------------------------------------------- #


@dataclass
class LogicalMesh:
    """Closed logical topology: tube rings + two cap fan centers. Vertex
    layout: ring r vertex j → r*K + j; then portal cap center, terminal cap
    center. Triangles carry a group id: segment index for tube faces,
    ``n_segments`` = PORTAL_CAP, ``n_segments + 1`` = TERMINAL_CAP."""

    positions: FloatArray  # (R*K + 2, 3)
    triangles: IntArray  # (T, 3)
    tri_group: IntArray  # (T,)
    k: int
    ring_count: int
    n_segments: int


def sweep_rings(chain: RingChain, shape: ProfileShape) -> FloatArray:
    """Profile vertices in world space via the SHARED envelope geometry
    (``design.profile.boundary_points``): the mesh sweeps exactly the
    boundary the Phase 04 feasibility check validated (rules 65–66)."""
    return boundary_points(chain.centers, chain.tangents, shape)


def build_logical_mesh(chain: RingChain, shape: ProfileShape) -> LogicalMesh:
    rings = sweep_rings(chain, shape)
    # cap fan apex at the profile CENTROID (the floor centerline point lies on
    # the closing floor edge and would make the two floor fan tris degenerate)
    f0 = gravity_aligned_frame(chain.tangents[0])
    f1 = gravity_aligned_frame(chain.tangents[-1])
    cap0 = chain.centers[0] + shape.centroid[0] * f0.right + shape.centroid[1] * f0.up
    cap1 = chain.centers[-1] + shape.centroid[0] * f1.right + shape.centroid[1] * f1.up
    return logical_mesh_from_rings(chain, rings, cap0, cap1)


def logical_mesh_from_rings(
    chain: RingChain, rings: FloatArray, cap0: FloatArray, cap1: FloatArray
) -> LogicalMesh:
    """The closed logical topology over ALREADY SWEPT rings ``(R, K, 3)`` and
    the two cap apices (hardening PR-2 H2-SH extraction from
    ``build_logical_mesh`` — same loops, same winding, same group ids, so the
    gravity-aligned path is bit-identical). A sweep whose frame is not the
    rule-26 gravity frame (the vertical shaft barrel, ``design/shaft_mesh.py``)
    supplies its own rings; the ring order must be a right-handed
    ``(right, forward, up)`` frame so the winding below stays outward
    (validated by the signed volume, rule 66)."""
    r, k, _ = rings.shape
    n_seg = int(chain.segment_of_interval.max()) + 1 if r > 1 else 1
    positions = np.vstack([rings.reshape(-1, 3), cap0, cap1])
    portal_center = r * k
    terminal_center = r * k + 1
    tris: list[tuple[int, int, int]] = []
    groups: list[int] = []
    for i in range(r - 1):
        seg = int(chain.segment_of_interval[i])
        base0, base1 = i * k, (i + 1) * k
        for j in range(k):
            jn = (j + 1) % k
            a, b = base0 + j, base0 + jn
            c, d = base1 + j, base1 + jn
            # winding chosen for outward normals (validated by signed volume)
            tris.append((a, c, b))
            groups.append(seg)
            tris.append((b, c, d))
            groups.append(seg)
    # portal cap fan (faces −forward): group n_seg
    for j in range(k):
        jn = (j + 1) % k
        tris.append((portal_center, j, jn))
        groups.append(n_seg)
    # terminal cap fan (faces +forward): group n_seg + 1
    last = (r - 1) * k
    for j in range(k):
        jn = (j + 1) % k
        tris.append((terminal_center, last + jn, last + j))
        groups.append(n_seg + 1)
    return LogicalMesh(
        positions=positions,
        triangles=np.asarray(tris, dtype=np.int64),
        tri_group=np.asarray(groups, dtype=np.int64),
        k=k,
        ring_count=r,
        n_segments=n_seg,
    )


# --------------------------------------------------------------------------- #
# 4. Topology validation + engineering quantities (rules 66–67)
# --------------------------------------------------------------------------- #


@dataclass
class TopologyReport:
    manifold: bool = False
    watertight: bool = False
    degenerate_triangles: int = 0
    outward_orientation: bool = False
    signed_volume: float = 0.0
    surface_area_total: float = 0.0
    surface_area_tube: float = 0.0
    problems: list[str] = field(default_factory=list)


def validate_topology(mesh: LogicalMesh, cap_groups: tuple[int, int]) -> TopologyReport:
    rep = TopologyReport()
    tris = mesh.triangles
    pos = mesh.positions
    # manifold + watertight: every undirected edge in exactly 2 triangles,
    # every directed edge exactly once (consistent orientation)
    directed: dict[tuple[int, int], int] = {}
    undirected: dict[tuple[int, int], int] = {}
    for a, b, c in tris:
        for u, v in ((a, b), (b, c), (c, a)):
            directed[(int(u), int(v))] = directed.get((int(u), int(v)), 0) + 1
            key = (int(min(u, v)), int(max(u, v)))
            undirected[key] = undirected.get(key, 0) + 1
    bad_dir = sum(1 for n in directed.values() if n != 1)
    bad_und = sum(1 for n in undirected.values() if n != 2)
    rep.manifold = bad_dir == 0
    rep.watertight = bad_und == 0
    if bad_dir:
        rep.problems.append(f"{bad_dir} directed edges with inconsistent orientation")
    if bad_und:
        rep.problems.append(f"{bad_und} undirected edges not shared by exactly 2 faces")
    v0 = pos[tris[:, 0]]
    v1 = pos[tris[:, 1]]
    v2 = pos[tris[:, 2]]
    cross = np.cross(v1 - v0, v2 - v0)
    areas = 0.5 * np.linalg.norm(cross, axis=1)
    rep.degenerate_triangles = int((areas < 1e-9).sum())
    if rep.degenerate_triangles:
        rep.problems.append(f"{rep.degenerate_triangles} degenerate triangles")
    rep.signed_volume = float(np.einsum("ij,ij->i", v0, np.cross(v1, v2)).sum() / 6.0)
    rep.outward_orientation = rep.signed_volume > 0.0
    if not rep.outward_orientation:
        rep.problems.append(f"signed volume {rep.signed_volume:.3f} not positive")
    rep.surface_area_total = float(areas.sum())
    is_cap = np.isin(mesh.tri_group, cap_groups)
    rep.surface_area_tube = float(areas[~is_cap].sum())
    return rep


@dataclass
class EnvelopeReport:
    violations: int = 0
    reason_counts: dict[str, int] = field(default_factory=dict)
    burial_ring: int = -1  # first ring with the full profile below terrain


HARD_ENVELOPE_REASONS = (
    RejectionReason.OUTSIDE_WORLD,
    RejectionReason.INSIDE_OREBODY,
    RejectionReason.OREBODY_BUFFER,
    RejectionReason.RESTRICTED_ZONE,
)


def validate_envelope(evaluator: DesignCostEvaluator, mesh: LogicalMesh) -> EnvelopeReport:
    """Excavation envelope against hard spatial exclusions (rule 66). The
    portal profile-burial transition mirrors rule 52: terrain intersection is
    permitted only until the complete profile first becomes buried; afterwards
    any above-terrain profile point is a violation. ``minimum_surface_cover``
    is a centerline constraint and is NOT re-applied to the roof."""
    rep = EnvelopeReport()
    r, k = mesh.ring_count, mesh.k
    pts = mesh.positions[: r * k]
    ev = evaluator.evaluate_points(pts)
    # a portal roof above terrain usually also exceeds the world TOP; that is
    # the same portal case, so OUTSIDE_WORLD caused only by z > grid top is
    # governed by the burial transition rather than counted as a hard
    # violation. XY exits and below-bottom exits stay hard.
    gmin, gmax = np.asarray(evaluator.grid_min), np.asarray(evaluator.grid_max)
    xy_in = np.all((pts[:, :2] >= gmin[:2]) & (pts[:, :2] <= gmax[:2]), axis=1)
    above_top_only = xy_in & (pts[:, 2] > gmax[2])
    above = np.zeros(r * k, dtype=bool)
    hard = np.zeros(r * k, dtype=bool)
    for i in range(r * k):
        for reason in ev.rejection_reasons[i]:
            if reason is RejectionReason.ABOVE_TERRAIN:
                above[i] = True
            elif reason is RejectionReason.OUTSIDE_WORLD and above_top_only[i]:
                above[i] = True  # portal-roof case: burial transition governs
            elif reason in HARD_ENVELOPE_REASONS:
                hard[i] = True
                rep.reason_counts[reason.value] = rep.reason_counts.get(reason.value, 0) + 1
    rep.violations = int(hard.sum())
    ring_above = above.reshape(r, k).any(axis=1)
    buried = np.nonzero(~ring_above)[0]
    rep.burial_ring = int(buried[0]) if buried.size else -1
    if rep.burial_ring >= 0:
        breakthrough = int(ring_above[rep.burial_ring :].sum())
        if breakthrough:
            # count above-terrain PROFILE POINTS after burial
            pts_after = int(above.reshape(r, k)[rep.burial_ring :].sum())
            rep.violations += pts_after
            rep.reason_counts[RejectionReason.ABOVE_TERRAIN.value] = pts_after
    return rep


# --------------------------------------------------------------------------- #
# 5. Render mesh: crease-split vertices, geometry-based normals, UV (rule 66)
# --------------------------------------------------------------------------- #


@dataclass
class RenderPrimitive:
    name: str
    extras: dict[str, Any]
    indices: npt.NDArray[np.uint32]


@dataclass
class RenderMesh:
    positions: npt.NDArray[np.float32]  # (N, 3)
    normals: npt.NDArray[np.float32]  # (N, 3)
    uvs: npt.NDArray[np.float32]  # (N, 2)
    primitives: list[RenderPrimitive]
    #: closedness of the EMITTED primitives (what the GLB contains): false
    #: whenever a typed junction aperture (Phase 20D.1) removed a quad
    geometrically_closed: bool
    render_vertex_count: int
    #: closedness of the sweep BEFORE the apertures (the weld QA of the
    #: base tube); equals ``geometrically_closed`` when nothing was omitted
    base_sweep_geometrically_closed: bool = True
    #: Phase 20D.1.2 (additive): straddling child floor quads clipped at the
    #: parent boundary and the replacement triangles emitted for them
    clipped_floor_quads: int = 0
    replacement_triangles: int = 0
    #: Phase 20D.2 (additive): end-cap fan triangles omitted / clipped where
    #: a declared junction's child occupies the cap, and their replacements
    cap_omitted_triangles: int = 0
    cap_clipped_triangles: int = 0
    cap_replacement_triangles: int = 0
    #: Phase 20D.2.1 (additive): triangles EMITTED as a child mouth cap on the
    #: rock-facing part of an OPEN end ring (kept fans + clip remainders), the
    #: clipped fans among them and the remainder triangles
    mouth_cap_triangles: int = 0
    mouth_cap_clipped_triangles: int = 0
    mouth_cap_replacement_triangles: int = 0


def _profile_groups(
    shape: ProfileShape, crease_angle_deg: float
) -> tuple[IntArray, npt.NDArray[np.bool_]]:
    """Smoothing group per profile EDGE and crease flag per profile VERTEX.
    Vertex 0 is always split: it carries the UV seam (u=0 vs u=1)."""
    pts = shape.points
    k = shape.k
    closed = np.vstack([pts, pts[:1]])
    dirs = np.diff(closed, axis=0)
    dirs = dirs / np.linalg.norm(dirs, axis=1, keepdims=True)
    cos_crease = math.cos(math.radians(crease_angle_deg))
    crease = np.zeros(k, dtype=bool)
    for j in range(k):
        d_prev = dirs[(j - 1) % k]
        d_next = dirs[j]
        crease[j] = float(np.dot(d_prev, d_next)) < cos_crease
    crease[0] = True  # forced UV seam
    groups = np.zeros(k, dtype=np.int64)
    g = 0
    for j in range(k):
        if j > 0 and crease[j]:
            g += 1
        groups[j] = g
    return groups, crease


def cap_fan_corners(ring: FloatArray, apex: FloatArray, start: bool) -> FloatArray:
    """The K fan triangles of one end cap, (K, 3, 3), in the EMITTED winding
    of ``build_render_mesh`` (apex first): the start cap winds
    (apex, j, j+1), the end cap (apex, j+1, j) — one authority for every
    consumer that clips a cap (Phase 20D.2)."""
    k = int(ring.shape[0])
    j = np.arange(k)
    jn = (j + 1) % k
    a = np.broadcast_to(apex, (k, 3))
    if start:
        return np.stack([a, ring[j], ring[jn]], axis=1)
    return np.stack([a, ring[jn], ring[j]], axis=1)


def build_render_mesh(
    mesh: LogicalMesh,
    chain: RingChain,
    shape: ProfileShape,
    crease_angle_deg: float,
    segments_meta: list[dict[str, Any]],
    *,
    caps: tuple[bool, bool] = (True, True),
    quad_mask: npt.NDArray[np.bool_] | None = None,
    floor_clips: Mapping[tuple[int, int], FloorClip] | None = None,
    cap_cuts: Mapping[str, CapCut] | None = None,
    mouth_caps: Mapping[str, CapCut] | None = None,
) -> RenderMesh:
    """Render-vertex split of the logical tube + caps. ``caps`` selects which
    end caps are emitted ((portal, terminal); the Phase 06 ramp keeps both, an
    OPEN development endpoint — closeout v3 §4.B — emits none and leaves the
    ring boundary open). Normals come from the
    ACTUAL generated triangle geometry: per-triangle geometric normals are
    angle-weighted into each render vertex, so curved sweeps get true surface
    normals; crease splits keep the floor/wall (and any non-tangent
    wall–crown) edges hard. UV: u = perimeter fraction, v = 3D chainage in
    meters.

    Phase 20D.1 ``quad_mask`` ((R−1, K) booleans, True = omit) drops whole
    tube quads at declared junctions. Omitted quads still contribute to the
    vertex normals. ``geometrically_closed`` describes the EMITTED
    primitives — open wherever an aperture was cut — while
    ``base_sweep_geometrically_closed`` is the weld QA of the sweep before
    the cut (a declared aperture is not a weld defect, but it is not
    "closed" either). The per-interval emission order is unchanged, so every
    SEGMENT primitive carries the exact ``ringIntervalIndexOffsets`` a viewer
    needs to cut the tube at a ring when intervals no longer share one index
    count.

    Phase 20D.1.2 ``floor_clips`` ((interval, edge) → ``FloorClip``) replaces
    a straddling CHILD floor quad's two triangles by the fan-triangulated
    outside-parent remainder, emitted at the quad's place in the interval
    order with NEW render vertices (UV / chainage from the clip's bilinear
    parameters; normals from the replacement triangles). Absent by default:
    every pre-existing caller is bit-for-bit unaffected. A clipped interval
    may emit more indices than the nominal ``6 × K``, so ``indexStride`` is
    raised to the segment's actual maximum interval count — still a valid
    upper bound, while ``ringIntervalIndexOffsets`` stay the exact authority.
    ``omittedTriangles`` keeps its meaning (original sweep triangles not
    emitted as-is: whole omissions AND clipped originals); the additive
    ``clippedQuads`` / ``replacementTriangles`` extras account for the
    remainder geometry.

    Phase 20D.2 ``cap_cuts`` (``"start"`` / ``"end"`` → ``CapCut``) omits or
    clips the fan triangles of an end cap that a declared junction's child
    occupies (a crosscut station on a drift extremity): omitted fans are not
    emitted, clipped fans are replaced by their outside-child remainder with
    NEW cap vertices (UV interpolated barycentrically from the fan corners).
    Absent by default; the base-sweep closedness QA always judges the
    UNCUT fans.

    Phase 20D.2.1 ``mouth_caps`` (``"start"`` / ``"end"`` → ``CapCut`` from
    ``cut_mouth_cap``) emits, on an OPEN end (``caps`` False there), the
    child's mouth cap: the fan triangles of that end ring OUTSIDE the parent
    excavation (kept whole or clipped remainders), as a cap primitive of the
    same role with ``junctionMouthCap = True``. The OPEN end stays open into
    the parent, ``caps`` semantics and both closedness QA values are
    unchanged (a mouth cap is never part of the base-sweep QA). Absent by
    default: every pre-existing caller is bit-for-bit unaffected."""
    r, k = mesh.ring_count, mesh.k
    if quad_mask is not None and quad_mask.shape != (r - 1, k):
        raise ValueError(f"quad_mask shape {quad_mask.shape} != {(r - 1, k)}")
    clips: dict[tuple[int, int], FloorClip] = dict(floor_clips) if floor_clips else {}
    for (ci, cj), entry in clips.items():
        if not (0 <= ci < r - 1 and 0 <= cj < k):
            raise ValueError(f"floor clip ({ci}, {cj}) outside the quad grid {(r - 1, k)}")
        if quad_mask is not None and quad_mask[ci, cj]:
            raise ValueError(f"floor clip ({ci}, {cj}) on an omitted quad")
        if entry.interval != ci or entry.edge != cj:
            raise ValueError(
                f"floor clip key ({ci}, {cj}) != clip ({entry.interval}, {entry.edge})"
            )
    n_clip_vertices = int(
        sum(int(p.shape[0]) for c in clips.values() for p in (*c.polygons, *c.sills))
    )
    mouths_by_end: dict[str, CapCut] = dict(mouth_caps) if mouth_caps else {}
    for end_key, mouth_cut in mouths_by_end.items():
        if end_key not in ("start", "end"):
            raise ValueError(f"mouth cap key {end_key!r} is not 'start' / 'end'")
        if caps[0 if end_key == "start" else 1]:
            raise ValueError(f"mouth cap on the CAP end {end_key!r} (only an OPEN end has a mouth)")
        if mouth_cut.omit.shape != (k,):
            raise ValueError(f"mouth cap {end_key!r} omit shape {mouth_cut.omit.shape} != {(k,)}")
    cuts_by_end: dict[str, CapCut] = dict(cap_cuts) if cap_cuts else {}
    for end_key, end_cut in cuts_by_end.items():
        if end_key not in ("start", "end"):
            raise ValueError(f"cap cut key {end_key!r} is not 'start' / 'end'")
        if end_cut.omit.shape != (k,):
            raise ValueError(f"cap cut omit shape {end_cut.omit.shape} != {(k,)}")
        for fan_index, fan_clip in end_cut.clips.items():
            if not (0 <= fan_index < k) or fan_clip.triangle != fan_index:
                raise ValueError(f"cap clip {fan_index} outside the fan of {k} triangles")
            if end_cut.omit[fan_index]:
                raise ValueError(f"cap clip {fan_index} on an omitted fan triangle")
    n_cap_clip_vertices = int(
        sum(
            int(p.shape[0])
            for c in cuts_by_end.values()
            for cl in c.clips.values()
            for p in cl.polygons
        )
    )
    # Phase 20D.2.1: a mouth cap owns its ring + apex vertices and its clip
    # remainder vertices exactly like an emitted end cap
    n_mouth_vertices = int(
        sum(
            (k + 1) + sum(int(p.shape[0]) for cl in c.clips.values() for p in cl.polygons)
            for c in mouths_by_end.values()
        )
    )
    ring_pos = mesh.positions[: r * k].reshape(r, k, 3)
    _edge_group, crease = _profile_groups(shape, crease_angle_deg)

    # render vertex ids: per ring, per profile vertex, side A (start corner of
    # edge j) and side B (end corner of edge j-1); merged when not a crease
    n_split = int(crease.sum())
    per_ring = k + n_split  # each crease adds one duplicate
    vid_a = np.zeros((r, k), dtype=np.int64)
    vid_b = np.zeros((r, k), dtype=np.int64)
    positions = np.zeros(
        (
            r * per_ring
            + n_clip_vertices
            + n_cap_clip_vertices
            + n_mouth_vertices
            + (int(caps[0]) + int(caps[1])) * (k + 1),
            3,
        )
    )
    uvs = np.zeros((positions.shape[0], 2))
    cursor = 0
    for i in range(r):
        v = chain.chainage[i]
        for j in range(k):
            if crease[j]:
                vid_b[i, j] = cursor
                positions[cursor] = ring_pos[i, j]
                # side B ends edge j-1: at the seam vertex 0 this is u = 1.0
                uvs[cursor] = (shape.perimeter_u[k] if j == 0 else shape.perimeter_u[j], v)
                cursor += 1
                vid_a[i, j] = cursor
                positions[cursor] = ring_pos[i, j]
                uvs[cursor] = (shape.perimeter_u[j], v)
                cursor += 1
            else:
                vid_a[i, j] = cursor
                vid_b[i, j] = cursor
                positions[cursor] = ring_pos[i, j]
                uvs[cursor] = (shape.perimeter_u[j], v)
                cursor += 1

    # tube triangles per segment, normals accumulated angle-weighted (over
    # the FULL sweep — an omitted junction quad still shapes its neighbours'
    # normals, so the aperture rim shades like the surface it was cut from)
    normals = np.zeros_like(positions)
    seg_tris: list[list[tuple[int, int, int]]] = [[] for _ in segments_meta]
    all_tris: list[tuple[int, int, int]] = []
    replacement_tris: list[tuple[int, int, int]] = []
    interval_counts = np.zeros(r - 1, dtype=np.int64)
    interval_omitted = np.zeros(r - 1, dtype=np.int64)  # original triangles not emitted
    interval_clipped = np.zeros(r - 1, dtype=np.int64)  # clipped floor quads
    interval_replacement = np.zeros(r - 1, dtype=np.int64)  # replacement triangles
    omitted_tris = 0
    for i in range(r - 1):
        seg = int(chain.segment_of_interval[i])
        for j in range(k):
            jn = (j + 1) % k
            a = vid_a[i, j]
            b = vid_b[i, jn]
            c = vid_a[i + 1, j]
            d = vid_b[i + 1, jn]
            quad = ((a, c, b), (b, c, d))
            all_tris.extend(quad)
            if quad_mask is not None and quad_mask[i, j]:
                omitted_tris += 2
                interval_omitted[i] += 2
                continue
            clip = clips.get((i, j))
            if clip is not None:
                # Phase 20D.1.2: the quad's outside-parent remainder, in the
                # quad's own orientation, at the quad's place in the order
                omitted_tris += 2
                interval_omitted[i] += 2
                interval_clipped[i] += 1
                u0 = float(shape.perimeter_u[j])
                u1 = float(shape.perimeter_u[k] if jn == 0 else shape.perimeter_u[jn])
                v0 = float(chain.chainage[i])
                v1 = float(chain.chainage[i + 1])
                # hardening PR-2: the sill strips closing the floor seam are
                # emitted with the remainder, at the quad's place in the order
                for poly, par in zip(
                    (*clip.polygons, *clip.sills), (*clip.params, *clip.sill_params), strict=True
                ):
                    base = cursor
                    for q in range(int(poly.shape[0])):
                        positions[cursor] = poly[q]
                        uvs[cursor] = (
                            u0 + float(par[q, 1]) * (u1 - u0),
                            v0 + float(par[q, 0]) * (v1 - v0),
                        )
                        cursor += 1
                    for fan in range(1, int(poly.shape[0]) - 1):
                        tri = (base, base + fan, base + fan + 1)
                        seg_tris[seg].append(tri)
                        replacement_tris.append(tri)
                        interval_counts[i] += 3
                        interval_replacement[i] += 1
                continue
            seg_tris[seg].extend(quad)
            interval_counts[i] += 6
    _accumulate_normals(positions, normals, all_tris)
    _accumulate_normals(positions, normals, replacement_tris)

    # caps: own flat-shaded vertices (removable primitives, rule 66)
    cap_prims: list[RenderPrimitive] = []
    full_cap_prims: list[RenderPrimitive] = []  # uncut fans, base-sweep QA only
    cap_omitted = cap_clipped = cap_replacement = 0
    mouth_emitted = mouth_clipped = mouth_replacement = 0
    for cap_name, ring_i, apex_logical, wanted in (
        ("PORTAL_CAP", 0, r * k, caps[0]),
        ("TERMINAL_CAP", r - 1, r * k + 1, caps[1]),
    ):
        end_key = "start" if cap_name == "PORTAL_CAP" else "end"
        mouth = mouths_by_end.get(end_key)
        if not wanted and mouth is None:
            continue
        # a CAP end applies its (parent) cap cut; an OPEN end emits ONLY the
        # child mouth cap outside the parent (Phase 20D.2.1) — same fan, same
        # winding, same clip emission
        cut = cuts_by_end.get(end_key) if wanted else mouth
        omit_n = clip_n = rep_n = 0
        base = cursor
        for j in range(k):
            positions[cursor] = ring_pos[ring_i, j]
            uvs[cursor] = (
                shape.points[j, 0] / (2.0 * abs(shape.points[0, 0])) + 0.5,
                shape.points[j, 1] / max(shape.points[:, 1].max(), 1e-9),
            )
            cursor += 1
        apex = cursor
        positions[cursor] = mesh.positions[apex_logical]
        uvs[cursor] = (0.5, shape.centroid[1] / max(shape.points[:, 1].max(), 1e-9))
        cursor += 1
        tris_c: list[tuple[int, int, int]] = []
        full_c: list[tuple[int, int, int]] = []
        for j in range(k):
            jn = (j + 1) % k
            # winding: one authority with ``cap_fan_corners`` (apex first)
            tri = (
                (apex, base + j, base + jn)
                if cap_name == "PORTAL_CAP"
                else (apex, base + jn, base + j)
            )
            full_c.append(tri)
            if cut is not None and cut.omit[j]:
                omit_n += 1
                continue
            cap_clip = cut.clips.get(j) if cut is not None else None
            if cap_clip is not None:
                # Phase 20D.2: the fan triangle's outside-child remainder,
                # new cap vertices, UV from the fan corners' UVs
                clip_n += 1
                corner_uv = np.stack([uvs[tri[0]], uvs[tri[1]], uvs[tri[2]]])
                for poly, bary in zip(cap_clip.polygons, cap_clip.bary, strict=True):
                    b0 = cursor
                    for q in range(int(poly.shape[0])):
                        positions[cursor] = poly[q]
                        uvs[cursor] = bary[q] @ corner_uv
                        cursor += 1
                    for fan in range(1, int(poly.shape[0]) - 1):
                        tris_c.append((b0, b0 + fan, b0 + fan + 1))
                        rep_n += 1
                continue
            tris_c.append(tri)
        # normals: the ORIGINAL cap vertices from the full (uncut) fan — an
        # omitted fan triangle still shapes its neighbours, exactly as an
        # omitted tube quad does — and the new clip vertices from their own
        # replacement fans (a flat cap: one normal either way)
        _accumulate_normals(positions, normals, full_c)
        _accumulate_normals(
            positions, normals, [tri_c for tri_c in tris_c if tri_c[0] >= base + k + 1]
        )
        cap_extras: dict[str, Any] = {"role": cap_name}
        if wanted:
            cap_omitted += omit_n
            cap_clipped += clip_n
            cap_replacement += rep_n
            if cut is not None:
                cap_extras["omittedTriangles"] = cut.omitted_triangles
                cap_extras["clippedTriangles"] = cut.clipped_triangles
                cap_extras["replacementTriangles"] = cut.replacement_triangles
        else:
            assert mouth is not None
            mouth_emitted += len(tris_c)
            mouth_clipped += clip_n
            mouth_replacement += rep_n
            cap_extras["junctionMouthCap"] = True
            cap_extras["junctionNodeId"] = mouth.junction.node_id
            cap_extras["keptTriangles"] = k - omit_n - clip_n
            cap_extras["clippedTriangles"] = clip_n
            cap_extras["replacementTriangles"] = rep_n
        cap_prims.append(
            RenderPrimitive(
                name=cap_name,
                extras=cap_extras,
                indices=np.asarray(tris_c, dtype=np.uint32).ravel(),
            )
        )
        if wanted:
            full_cap_prims.append(
                RenderPrimitive(
                    name=cap_name,
                    extras={"role": cap_name},
                    indices=np.asarray(full_c, dtype=np.uint32).ravel(),
                )
            )

    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    normals = normals / np.maximum(lengths, 1e-12)

    # Phase 20B.2-F progressive-reveal metadata (visualization only): the
    # tube triangles of a segment are emitted ring interval by ring interval
    # in chainage order (loop above), so the first ``m × indexStride``
    # indices are exactly the first ``m`` intervals. ``ringChainageFractions``
    # (one per ring, 0 → 1 along the segment's 3-D chainage) lets a viewer cut
    # the excavation at the last COMPLETED ring for a chainage progress
    # fraction without touching geometry (rule 31 partial DEVELOPING render).
    nominal_stride = 6 * k  # 2 triangles × 3 indices per profile edge per interval
    prims = []
    for s, meta in enumerate(segments_meta):
        b0, b1 = int(chain.boundary_rings[s]), int(chain.boundary_rings[s + 1])
        # Phase 20D.1.2: a clipped interval may exceed the nominal count; the
        # stride stays a valid upper bound of every interval delta
        stride = max(nominal_stride, int(interval_counts[b0:b1].max()) if b1 > b0 else 0)
        span = float(chain.chainage[b1] - chain.chainage[b0])
        fractions = (
            (chain.chainage[b0 : b1 + 1] - chain.chainage[b0]) / span
            if span > 1e-12
            else np.linspace(0.0, 1.0, b1 - b0 + 1)
        )
        indices = np.asarray(seg_tris[s], dtype=np.uint32).ravel()
        # exact per-interval prefix sums (Phase 20D.1): equal to m × stride
        # for an uncut segment; a junction aperture shortens its intervals
        offsets = np.concatenate([[0], np.cumsum(interval_counts[b0:b1])])
        assert indices.shape[0] == int(offsets[-1]) <= (b1 - b0) * stride
        prims.append(
            RenderPrimitive(
                name=str(meta.get("segmentId") or meta.get("levelId")),
                extras={
                    "role": "SEGMENT",
                    "segmentId": (meta.get("segmentId") or meta.get("levelId")),
                    "effectiveSource": meta["effectiveSource"],
                    "indexStride": stride,
                    # Phase 20D.1.2 (additive): the uncut per-interval count
                    # (6 × K); ``indexStride`` may exceed it once a clipped
                    # interval emits replacement triangles
                    "nominalIndexStride": nominal_stride,
                    "ringIntervalCount": b1 - b0,
                    "ringChainageFractions": [round(float(f), 6) for f in fractions],
                    "ringIntervalIndexOffsets": [int(v) for v in offsets],
                    "omittedTriangles": int(interval_omitted[b0:b1].sum()),
                    # Phase 20D.1.2 (additive): straddling child floor quads
                    # re-emitted as their outside-parent remainder
                    "clippedQuads": int(interval_clipped[b0:b1].sum()),
                    "replacementTriangles": int(interval_replacement[b0:b1].sum()),
                },
                indices=indices,
            )
        )
    prims += cap_prims

    # closedness of the EMITTED mesh (the public contract: what the GLB holds)
    closed = all(caps) and _geometrically_closed(positions[:cursor], prims)
    # weld QA of the base sweep: the full tube before the declared junction
    # apertures were cut (a visualization cut is not a weld defect)
    if (quad_mask is not None and omitted_tris) or cap_omitted or cap_clipped:
        full_prims = [
            RenderPrimitive(
                name="_full", extras={}, indices=np.asarray(all_tris, dtype=np.uint32).ravel()
            ),
            *full_cap_prims,
        ]
        base_closed = all(caps) and _geometrically_closed(positions[:cursor], full_prims)
    else:
        base_closed = closed
    return RenderMesh(
        positions=positions[:cursor].astype(np.float32),
        normals=normals[:cursor].astype(np.float32),
        uvs=uvs[:cursor].astype(np.float32),
        primitives=prims,
        geometrically_closed=closed,
        render_vertex_count=cursor,
        base_sweep_geometrically_closed=base_closed,
        clipped_floor_quads=int(interval_clipped.sum()),
        replacement_triangles=int(interval_replacement.sum()),
        cap_omitted_triangles=int(cap_omitted),
        cap_clipped_triangles=int(cap_clipped),
        cap_replacement_triangles=int(cap_replacement),
        mouth_cap_triangles=int(mouth_emitted),
        mouth_cap_clipped_triangles=int(mouth_clipped),
        mouth_cap_replacement_triangles=int(mouth_replacement),
    )


def _accumulate_normal(
    positions: FloatArray, normals: FloatArray, tri: tuple[int, int, int]
) -> None:
    """Angle-weighted geometric normal of ONE triangle added to its three
    render vertices. The REFERENCE definition: ``_accumulate_normals`` is the
    batch form the sweep calls and is tested bit-for-bit against this."""
    a, b, c = tri
    va, vb, vc = positions[a], positions[b], positions[c]
    n = np.cross(vb - va, vc - va)
    norm = float(np.linalg.norm(n))
    if norm < 1e-12:
        return
    n = n / norm
    for idx, p, q in ((a, vb, vc), (b, vc, va), (c, va, vb)):
        e1 = p - positions[idx]
        e2 = q - positions[idx]
        denom = float(np.linalg.norm(e1) * np.linalg.norm(e2))
        angle = math.acos(max(-1.0, min(1.0, float(np.dot(e1, e2)) / max(denom, 1e-12))))
        normals[idx] += n * angle


def _row_dots(a: FloatArray, b: FloatArray) -> FloatArray:
    """Row-wise dot of two C-contiguous (M, 3) float64 arrays as the stacked
    ``row @ column`` product. numpy evaluates each stacked product with the
    SAME dot kernel the 1-D ``np.dot(e1, e2)`` and ``np.linalg.norm(n)``
    (= ``sqrt(n.dot(n))``) of the scalar reference use, so every value is
    bit-identical. ``einsum("ij,ij->i")`` and ``(a * b).sum(axis=1)`` are NOT:
    they associate the three products differently and differ in the last bit
    for a third of random rows (measured), which would change emitted
    normals."""
    a = np.ascontiguousarray(a, dtype=np.float64)
    b = np.ascontiguousarray(b, dtype=np.float64)
    out: FloatArray = np.matmul(a[:, None, :], b[:, :, None])[:, 0, 0]
    return out


def _accumulate_normals(
    positions: FloatArray, normals: FloatArray, tris: Sequence[tuple[int, int, int]]
) -> None:
    """``_accumulate_normal`` for a whole list of triangles: the same values
    accumulated in the same order (triangle by triangle, corners a, b, c), so
    ``normals`` ends bit-identical to the one-at-a-time loop. Per-triangle
    arithmetic is elementwise (IEEE-exact in any batch size), the dot products
    go through ``_row_dots``, ``acos`` stays ``math.acos`` on the reference's
    own clamp expression, and ``np.add.at`` adds unbuffered in index order.
    The default mine emits ~840,000 triangles; one numpy round trip per
    triangle was a third of the development-mesh build."""
    if len(tris) == 0:
        return
    t = np.asarray(tris, dtype=np.intp).reshape(-1, 3)
    va, vb, vc = positions[t[:, 0]], positions[t[:, 1]], positions[t[:, 2]]
    n = cross_rows(vb - va, vc - va)
    norm = np.sqrt(_row_dots(n, n))
    keep = ~(norm < 1e-12)
    if not bool(keep.all()):
        t, va, vb, vc, n, norm = t[keep], va[keep], vb[keep], vc[keep], n[keep], norm[keep]
        if t.shape[0] == 0:
            return
    n = n / norm[:, None]
    contrib = np.empty((t.shape[0], 3, 3), dtype=np.float64)
    for corner, (o, p, q) in enumerate(((va, vb, vc), (vb, vc, va), (vc, va, vb))):
        e1 = p - o
        e2 = q - o
        denom = np.sqrt(_row_dots(e1, e1)) * np.sqrt(_row_dots(e2, e2))
        ratio = _row_dots(e1, e2) / np.maximum(denom, 1e-12)
        angle = np.array(
            [math.acos(max(-1.0, min(1.0, x))) for x in ratio.tolist()], dtype=np.float64
        )
        contrib[:, corner, :] = n * angle[:, None]
    np.add.at(normals, t.ravel(), contrib.reshape(-1, 3))


def _geometrically_closed(positions: FloatArray, prims: list[RenderPrimitive]) -> bool:
    """Position-weld closedness of the render mesh (rule 66): after welding
    identical positions, every edge must bound exactly two faces."""
    key = np.round(positions * 1e6).astype(np.int64)
    weld: dict[tuple[int, int, int], int] = {}
    remap = np.zeros(len(positions), dtype=np.int64)
    for i, kx in enumerate(map(tuple, key)):
        remap[i] = weld.setdefault(kx, len(weld))
    edges: dict[tuple[int, int], int] = {}
    for prim in prims:
        tris = prim.indices.reshape(-1, 3)
        for a, b, c in tris:
            for u, v in ((a, b), (b, c), (c, a)):
                wu, wv = int(remap[u]), int(remap[v])
                keye = (min(wu, wv), max(wu, wv))
                edges[keye] = edges.get(keye, 0) + 1
    return all(n == 2 for n in edges.values())


# --------------------------------------------------------------------------- #
# 6. Orchestration (rules 65–67)
# --------------------------------------------------------------------------- #


class RingTurnError(ValueError):
    """The ring chain's local turn exceeds ``ringMaxTurnDeg`` (the builder
    reports it as a typed FAILED result; the exporter as a typed failure)."""

    def __init__(self, message: str, max_local_turn_deg: float) -> None:
        super().__init__(message)
        self.max_local_turn_deg = max_local_turn_deg


@dataclass
class RampSweep:
    """The base logical sweep of the Effective Ramp — the SAME objects
    ``TunnelMeshBuilder.build`` continues from (Phase 23A extraction: pure,
    behaviour-preserving; the render mesh, QA and GLB stay in the builder)."""

    shape: ProfileShape
    junctions: list[Any]
    refine: FloatArray | None
    chain: RingChain
    mesh: LogicalMesh


def ramp_logical_sweep(
    smoothed_payload: dict[str, Any],
    accesses_payload: dict[str, Any] | None,
    ramp: RampConstraints,
    profile: TunnelProfile,
) -> RampSweep:
    """Profile → declared RAMP_ACCESS junctions → junction-refined ring chain
    → closed logical mesh, from the persisted Effective Ramp and its
    co-published level accesses. Raises ``RingTurnError`` exactly where the
    builder used to fail."""
    from minegen.design.junctions import (
        JUNCTION_RING_SPACING_FRACTION,
        JUNCTION_WINDOW_WIDTHS,
        find_junctions,
    )

    segments = smoothed_payload["segments"]
    shape = build_profile(ramp, profile)
    width = float(ramp.tunnel_width)
    junctions = find_junctions(smoothed_payload, accesses_payload, None)
    refine = np.asarray([j.point for j in junctions], dtype=np.float64) if junctions else None
    chain = build_ring_chain(
        segments,
        profile.ring_max_spacing,
        refine_near=refine,
        refine_radius=JUNCTION_WINDOW_WIDTHS * width,
        refine_spacing=JUNCTION_RING_SPACING_FRACTION * width,
    )
    if chain.max_local_turn_deg > profile.ring_max_turn_deg + 1e-9:
        raise RingTurnError(
            f"local turn {chain.max_local_turn_deg:.2f}° exceeds "
            f"ringMaxTurnDeg {profile.ring_max_turn_deg:g}°",
            chain.max_local_turn_deg,
        )
    return RampSweep(shape, junctions, refine, chain, build_logical_mesh(chain, shape))


@dataclass
class TunnelMeshResult:
    status: str  # SUCCESS | FAILED
    report: dict[str, Any]
    glb: bytes | None


#: the steps of one ramp mesh job, in order (acceptance A1); PUBLISH — the
#: input recheck and the publication of the files — is the service's
MESH_STEPS: tuple[str, ...] = ("SWEEP", "JUNCTIONS", "RENDER", "GLB", "PUBLISH")


class TunnelMeshBuilder:
    """Builds the excavation mesh from the Phase 05 artifact (rule 64/65).

    Phase 20D.1: given the level-access artifact the ramp is co-published
    with, the RAMP_ACCESS turnouts are opened in the ramp's RENDER mesh (the
    parent side of the typed junction union, ``design/junctions.py``); the
    logical mesh, its QA and the centerline stay exactly as before."""

    def __init__(
        self,
        evaluator: DesignCostEvaluator,
        ramp: RampConstraints,
        profile: TunnelProfile,
    ) -> None:
        self.ev = evaluator
        self.ramp = ramp
        self.profile = profile

    def build(
        self,
        smoothed_payload: dict[str, Any],
        on_progress: StepCallback | None = None,
        *,
        accesses_payload: dict[str, Any] | None = None,
    ) -> TunnelMeshResult:
        from minegen.design.glb_writer import write_glb
        from minegen.design.junctions import (
            JUNCTION_RING_SPACING_FRACTION,
            JUNCTION_WINDOW_WIDTHS,
            PARENT_EXTENSION_MAX_WIDTHS,
            JunctionClipConflictError,
            TubeEnvelope,
            cut_cap,
            cut_tube,
            junction_report,
            merge_cap_cut,
            merge_parent_cut,
        )
        from minegen.design.profile import secondary_profile

        def progress(step: str, done: int = 0, total: int = 0, label: str = "") -> None:
            if on_progress is not None:
                on_progress(step, done, total, label)

        if smoothed_payload.get("status") == "FAILED":
            return self._failed("Phase 05 artifact status is FAILED", {})
        segments = smoothed_payload["segments"]
        if not segments:
            return self._failed("Phase 05 artifact has no segments", {})
        # the sweep of the whole centerline is one vectorized pass: a step
        # that cannot be counted
        progress("SWEEP")
        width = float(self.ramp.tunnel_width)
        try:
            sweep = ramp_logical_sweep(smoothed_payload, accesses_payload, self.ramp, self.profile)
        except RingTurnError as err:
            return self._failed(str(err), {"maxLocalTurnDeg": err.max_local_turn_deg})
        shape, junctions, refine, chain, mesh = (
            sweep.shape,
            sweep.junctions,
            sweep.refine,
            sweep.chain,
            sweep.mesh,
        )
        cap_groups = (mesh.n_segments, mesh.n_segments + 1)
        topo = validate_topology(mesh, cap_groups)
        envelope = validate_envelope(self.ev, mesh)

        length_3d = float(chain.chainage[-1])
        # rule 67 (blocker 2): engineering nominal volume uses the EXACT
        # analytic D-profile area — invariant under arch_segments; the
        # tessellated mesh area is reported separately
        nominal = shape.analytic_area * length_3d
        volume_diff_pct = (
            abs(topo.signed_volume - nominal) / nominal * 100.0 if nominal > 0 else None
        )
        junction_gap = 0.0  # boundary rings are shared by construction (rule 66)

        problems = list(topo.problems)
        if envelope.violations:
            reasons = ", ".join(f"{k} x{v}" for k, v in sorted(envelope.reason_counts.items()))
            problems.append(f"{envelope.violations} envelope violations ({reasons})")
        if volume_diff_pct is not None and volume_diff_pct > VOLUME_QA_TOLERANCE_PCT:
            problems.append(
                f"mesh/nominal volume difference {volume_diff_pct:.2f}% exceeds "
                f"{VOLUME_QA_TOLERANCE_PCT:g}%"
            )

        segments_meta = [
            {
                "levelId": s.get("levelId"),
                "segmentId": s.get("segmentId") or s.get("levelId"),
                "effectiveSource": s["effectiveSource"],
            }
            for s in segments
        ]
        report: dict[str, Any] = {
            "length3d": length_3d,
            "analyticProfileArea": shape.analytic_area,
            "meshProfileArea": shape.mesh_area,
            "tessellationBiasPct": shape.tessellation_bias_pct,
            "crownRadius": shape.crown_radius,
            "profileEnvelopeReach": float(np.linalg.norm(shape.points, axis=1).max()),
            "nominalExcavationVolume": nominal,
            "meshEnclosedVolume": topo.signed_volume,
            "volumeDifferencePct": volume_diff_pct,
            "excavationSurfaceArea": topo.surface_area_tube,
            "closedMeshSurfaceArea": topo.surface_area_total,
            "ringCount": mesh.ring_count,
            "logicalVertexCount": int(mesh.positions.shape[0]),
            "renderVertexCount": 0,
            "triangleCount": int(mesh.triangles.shape[0]),
            "watertight": topo.watertight,
            "manifold": topo.manifold,
            "geometricallyClosed": False,
            "baseSweepGeometricallyClosed": False,
            "degenerateTriangles": topo.degenerate_triangles,
            "outwardOrientation": topo.outward_orientation,
            "junctionGapMax": junction_gap,
            "maxLocalTurnDeg": chain.max_local_turn_deg,
            "envelopeViolations": envelope.violations,
            "envelopeReasonCounts": envelope.reason_counts,
            "burialRing": envelope.burial_ring,
            "selfIntersectionCheck": "NOT_IMPLEMENTED",  # technical debt (rule 66 note)
            "segments": [
                {
                    "segmentId": (meta.get("segmentId") or meta.get("levelId")),
                    "effectiveSource": meta["effectiveSource"],
                    "ringIntervals": int((chain.segment_of_interval == s).sum()),
                }
                for s, meta in enumerate(segments_meta)
            ],
        }
        if problems:
            report["status"] = "FAILED"
            report["failureReason"] = "; ".join(problems)
            return TunnelMeshResult(status="FAILED", report=report, glb=None)

        # Phase 20D.1: open the turnouts — the ramp is the PARENT of every
        # level access; each access is swept as an envelope only (its own
        # mesh lives in the development artifact) at the secondary
        # tessellation it is rendered with
        quad_mask = np.zeros((mesh.ring_count - 1, mesh.k), dtype=bool)
        parent_clips: dict[tuple[int, int], FloorClip] = {}
        ramp_cap_cuts: dict[str, CapCut] = {}
        cuts = []
        if junctions:
            child_shape = build_profile(self.ramp, secondary_profile(self.profile))
            ramp_env = TubeEnvelope.build(chain.centers, chain.tangents, shape)
            ramp_rings = mesh.positions[: mesh.ring_count * mesh.k].reshape(
                mesh.ring_count, mesh.k, 3
            )
            assert accesses_payload is not None
            by_level = {
                str(a["levelId"]): a
                for a in accesses_payload.get("accesses", [])
                if a.get("status") == "OK" and a.get("centerline")
            }
            for index, j in enumerate(junctions):
                progress("JUNCTIONS", index, len(junctions), j.node_id)
                access = by_level[j.level_id]
                child_chain = build_ring_chain(
                    [_envelope_segment(access["centerline"]["points"])],
                    secondary_profile(self.profile).ring_max_spacing,
                    refine_near=refine,
                    refine_radius=JUNCTION_WINDOW_WIDTHS * width,
                    refine_spacing=JUNCTION_RING_SPACING_FRACTION * width,
                )
                child_env = TubeEnvelope.build(
                    child_chain.centers, child_chain.tangents, child_shape
                )
                cut = cut_tube(ramp_env, ramp_rings, child_env, j, "PARENT", width)
                # hardening PR-5: the exact parent clip's remainders reach the
                # render; two turnouts sharing a ramp quad re-clip it
                merge_parent_cut(cut, quad_mask, parent_clips, width)
                cuts.append(cut)
                # hardening PR-5: the ramp's PORTAL / TERMINAL cap is a parent
                # surface like a drift's end cap — a ramp ending inside a
                # turnout's body (the TABULAR fixture's L04: 1.9 m after the
                # junction) stood its whole terminal cap across the access.
                # Same judgement as the ramp quads (``cut_cap``, PARENT side)
                # for every cap within the parent-extension bound.
                ramp_ends: tuple[tuple[Literal["start", "end"], int, int], ...] = (
                    ("start", 0, mesh.ring_count * mesh.k),
                    ("end", mesh.ring_count - 1, mesh.ring_count * mesh.k + 1),
                )
                for end_key, ring_i, apex_i in ramp_ends:
                    center = chain.centers[ring_i]
                    if (
                        float(np.linalg.norm(center - j.point))
                        > PARENT_EXTENSION_MAX_WIDTHS * width
                    ):
                        continue
                    corners = cap_fan_corners(
                        ramp_rings[ring_i], mesh.positions[apex_i], end_key == "start"
                    )
                    cap_cut = cut_cap(corners, child_env, j, end_key, width)
                    if cap_cut.empty:
                        continue
                    try:
                        ramp_cap_cuts[end_key] = merge_cap_cut(
                            ramp_cap_cuts.get(end_key), cap_cut, "RAMP"
                        )
                    except JunctionClipConflictError as exc:
                        report["status"] = "FAILED"
                        report["failureReason"] = f"JUNCTION_CLIP_CONFLICT: {exc}"
                        return TunnelMeshResult(status="FAILED", report=report, glb=None)
        progress("RENDER")
        render = build_render_mesh(
            mesh,
            chain,
            shape,
            self.profile.crease_angle_deg,
            segments_meta,
            quad_mask=quad_mask if junctions else None,
            floor_clips=parent_clips if parent_clips else None,
            cap_cuts=ramp_cap_cuts if ramp_cap_cuts else None,
        )
        report["junctions"] = junction_report(junctions, cuts, list(ramp_cap_cuts.values()))
        report["renderVertexCount"] = render.render_vertex_count
        # public contract: geometricallyClosed describes the EMITTED render
        # mesh (open once a typed junction aperture exists);
        # baseSweepGeometricallyClosed is the weld QA of the sweep before the
        # apertures. Success = the base sweep is closed AND the emitted
        # closedness agrees with the apertures actually cut.
        report["geometricallyClosed"] = render.geometrically_closed
        report["baseSweepGeometricallyClosed"] = render.base_sweep_geometrically_closed
        removed = int(report["junctions"]["removedTriangles"])
        if not render.base_sweep_geometrically_closed:
            report["status"] = "FAILED"
            report["failureReason"] = "base sweep is not geometrically closed after weld"
            return TunnelMeshResult(status="FAILED", report=report, glb=None)
        if render.geometrically_closed != (removed == 0):
            report["status"] = "FAILED"
            report["failureReason"] = (
                "render mesh closedness disagrees with the typed junction apertures "
                f"(geometricallyClosed={render.geometrically_closed}, removedTriangles={removed})"
            )
            return TunnelMeshResult(status="FAILED", report=report, glb=None)
        progress("GLB")
        glb = write_glb(render)
        report["status"] = "SUCCESS"
        report["failureReason"] = None
        return TunnelMeshResult(status="SUCCESS", report=report, glb=glb)

    def _failed(self, reason: str, extra: dict[str, Any]) -> TunnelMeshResult:
        report = {"status": "FAILED", "failureReason": reason, **extra}
        return TunnelMeshResult(status="FAILED", report=report, glb=None)


def _envelope_segment(points: list[float]) -> dict[str, Any]:
    """A single Phase 06 segment dict for an ENVELOPE-only sweep of a child
    centerline (tangents from its own chords; no artifact is re-shaped)."""
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    d0 = pts[1] - pts[0]
    d1 = pts[-1] - pts[-2]
    d0 = d0 / max(float(np.linalg.norm(d0)), 1e-12)
    d1 = d1 / max(float(np.linalg.norm(d1)), 1e-12)
    return {
        "effectiveCenterline": {"points": pts.ravel().tolist(), "pointCount": int(pts.shape[0])},
        "boundaryTangents": {"start": d0.tolist(), "end": d1.tolist()},
    }
