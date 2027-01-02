"""Mesh-generation speed (hardening PR-9) — the fast paths are the SAME arithmetic.

The excavation meshes were slow for one reason: numpy was called once per
triangle (render normals) and once per bisection step with one or two points
(junction clip), so call overhead — not arithmetic — was most of a build. The
fix removes overhead only. Every changed function must return the bits it
returned before, because the GLB bytes are the artifact revision and the
junction clip compares signed distances against a tolerance surface.

This module holds the ORACLES — the pre-change formulations, verbatim — and
compares bit for bit. It is a guard for the future as much as a proof of the
change: two forms that look equal are not (``einsum("ij,ij->i")`` and
``(a * b).sum(axis=1)`` differ from the 1-D ``dot`` in the last bit for about
a third of random rows, and an array with equal VALUES but another memory
layout makes a later ``einsum`` sum in another order), so a numpy upgrade
that changed one of the relied-on identities fails HERE, by name, instead of
moving a mesh by one float32 ulp.
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from minegen.core.models import RampConstraints, TunnelProfile
from minegen.design.junctions import TubeEnvelope
from minegen.design.profile import build_profile, cross_rows, gravity_frames, row_norms
from minegen.design.tunnel_mesh import _accumulate_normal, _accumulate_normals, _row_dots

FloatArray = npt.NDArray[np.float64]


def _bits(a: npt.NDArray[np.float64]) -> npt.NDArray[np.uint64]:
    return np.ascontiguousarray(a, dtype=np.float64).view(np.uint64)


def _assert_same_bits(actual: FloatArray, expected: FloatArray) -> None:
    assert actual.shape == expected.shape
    assert actual.dtype == expected.dtype == np.float64
    assert np.array_equal(_bits(actual), _bits(expected))


# --------------------------------------------------------------------------- #
# oracles: the formulations as they were before the change
# --------------------------------------------------------------------------- #


def _reference_gravity_frames(tangents: FloatArray) -> tuple[FloatArray, FloatArray]:
    t = np.asarray(tangents, dtype=np.float64)
    up = -t[:, 2:3] * t
    up[:, 2] += 1.0
    up = up / np.linalg.norm(up, axis=1, keepdims=True)
    right = np.cross(t, up)
    return right, up


def _reference_signed_distance(
    env: TubeEnvelope, points: FloatArray, window: tuple[int, int]
) -> FloatArray:
    lo, hi = window
    n = int(points.shape[0])
    if hi - lo < 2 or n == 0:
        return np.full(n, np.inf)
    a = env.centers[lo : hi - 1]
    b = env.centers[lo + 1 : hi]
    ab = b - a
    ab_len2 = np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-18)
    ap = points[:, None, :] - a[None, :, :]
    t = np.einsum("nmj,mj->nm", ap, ab) / ab_len2[None, :]
    t_clamped = np.clip(t, 0.0, 1.0)
    foot = a[None, :, :] + t_clamped[:, :, None] * ab[None, :, :]
    dist2 = np.einsum("nmj,nmj->nm", points[:, None, :] - foot, points[:, None, :] - foot)
    m = np.argmin(dist2, axis=1)
    rows = np.arange(n)
    tt = t[rows, m]
    last = a.shape[0] - 1
    cap_start = bool(env.end_planes[0]) and lo == 0
    cap_end = bool(env.end_planes[1]) and hi == int(env.centers.shape[0])
    beyond = ((m == 0) & (tt < 0.0) & (not cap_start)) | ((m == last) & (tt > 1.0) & (not cap_end))
    tt = np.clip(tt, 0.0, 1.0)
    center = a[m] + tt[:, None] * ab[m]
    tan = env.tangents[lo + m] * (1.0 - tt)[:, None] + env.tangents[lo + m + 1] * tt[:, None]
    tan = tan / np.maximum(np.linalg.norm(tan, axis=1, keepdims=True), 1e-12)
    right, up = _reference_gravity_frames(tan)
    rel = points - center
    x = np.einsum("ij,ij->i", rel, right)
    y = np.einsum("ij,ij->i", rel, up)
    local = np.stack([x, y], axis=1)
    d = local @ env.edge_normals.T - env.edge_offsets[None, :]
    sd: FloatArray = d.max(axis=1)
    if cap_start:
        sd = np.maximum(sd, -np.einsum("ij,j->i", points - env.centers[0], env.tangents[0]))
    if cap_end:
        sd = np.maximum(sd, np.einsum("ij,j->i", points - env.centers[-1], env.tangents[-1]))
    sd[beyond] = np.inf
    return sd


# --------------------------------------------------------------------------- #
# row helpers
# --------------------------------------------------------------------------- #

SIZES = (1, 2, 3, 4, 7, 64, 5000)
SCALES = (1.0, 1e-4, 3e3)


@pytest.mark.parametrize("n", SIZES)
def test_row_norms_is_linalg_norm_bit_for_bit(n: int) -> None:
    rng = np.random.default_rng(n)
    for scale in SCALES:
        rows = rng.normal(size=(n, 3)) * scale
        _assert_same_bits(row_norms(rows), np.linalg.norm(rows, axis=1, keepdims=True))


@pytest.mark.parametrize("n", SIZES)
def test_cross_rows_is_np_cross_bit_for_bit_in_the_same_layout(n: int) -> None:
    rng = np.random.default_rng(100 + n)
    for scale in SCALES:
        a = rng.normal(size=(n, 3)) * scale
        b = rng.normal(size=(n, 3))
        got = cross_rows(a, b)
        _assert_same_bits(got, np.cross(a, b))
        # the layout is part of the contract: a later einsum sums a
        # differently laid out array in another order
        assert got.flags.c_contiguous
        # and row for row what the scalar reference computes
        _assert_same_bits(got[:1], np.cross(a[0], b[0])[None, :])


@pytest.mark.parametrize("n", SIZES)
def test_gravity_frames_is_the_reference_bit_for_bit(n: int) -> None:
    rng = np.random.default_rng(200 + n)
    t = rng.normal(size=(n, 3))
    t[:, 2] *= 0.15  # ramps and drifts are far from vertical (rule 26)
    t = t / np.linalg.norm(t, axis=1, keepdims=True)
    right, up = gravity_frames(t)
    ref_right, ref_up = _reference_gravity_frames(t)
    _assert_same_bits(right, ref_right)
    _assert_same_bits(up, ref_up)
    assert right.flags.c_contiguous and up.flags.c_contiguous


@pytest.mark.parametrize("n", SIZES)
def test_row_dots_is_the_one_dimensional_dot_bit_for_bit(n: int) -> None:
    rng = np.random.default_rng(300 + n)
    for scale in SCALES:
        a = rng.normal(size=(n, 3)) * scale
        b = rng.normal(size=(n, 3)) * scale
        _assert_same_bits(
            _row_dots(a, b), np.array([np.dot(x, y) for x, y in zip(a, b, strict=True)])
        )
        # the norm of the scalar reference: np.linalg.norm(x) == sqrt(x.dot(x))
        _assert_same_bits(np.sqrt(_row_dots(a, a)), np.array([float(np.linalg.norm(x)) for x in a]))
        # a column-permuted (differently laid out) operand gives the same bits
        perm = np.array([0, 1, 2])
        _assert_same_bits(_row_dots(a[:, perm], b[:, perm]), _row_dots(a, b))


# --------------------------------------------------------------------------- #
# render normals
# --------------------------------------------------------------------------- #


def _random_triangles(seed: int, vertices: int, triangles: int) -> tuple[FloatArray, list]:
    rng = np.random.default_rng(seed)
    positions = rng.normal(size=(vertices + 5, 3)) * 20.0  # 5 rows never referenced
    tris = [tuple(int(i) for i in rng.integers(0, vertices, size=3)) for _ in range(triangles)]
    # degenerate triangles the reference skips: a repeated vertex, three
    # collinear points, two coincident positions
    tris[3] = (tris[3][0], tris[3][0], tris[3][2])
    positions[vertices - 1] = positions[vertices - 2]
    tris[7] = (vertices - 1, vertices - 2, tris[7][2])
    positions[2] = positions[0] + 2.0 * (positions[1] - positions[0])
    tris[11] = (0, 1, 2)
    return positions, tris


@pytest.mark.parametrize(("seed", "vertices", "triangles"), [(1, 40, 600), (2, 900, 4000)])
def test_accumulate_normals_is_the_one_at_a_time_loop_bit_for_bit(
    seed: int, vertices: int, triangles: int
) -> None:
    positions, tris = _random_triangles(seed, vertices, triangles)
    start = np.random.default_rng(seed + 50).normal(size=positions.shape)  # not from zero
    expected = start.copy()
    for tri in tris:
        _accumulate_normal(positions, expected, tri)
    actual = start.copy()
    _accumulate_normals(positions, actual, tris)
    _assert_same_bits(actual, expected)
    # in pieces, as the sweep calls it (tube triangles, then replacement fans)
    pieces = start.copy()
    _accumulate_normals(positions, pieces, tris[:137])
    _accumulate_normals(positions, pieces, tris[137:])
    _assert_same_bits(pieces, expected)
    assert not np.array_equal(expected, start)


def test_accumulate_normals_of_nothing_and_of_only_degenerate_triangles() -> None:
    positions = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [2.0, 0.0, 0.0]])
    normals = np.ones((3, 3))
    _accumulate_normals(positions, normals, [])
    _accumulate_normals(positions, normals, [(0, 1, 2), (1, 1, 2)])  # collinear, repeated
    assert np.array_equal(normals, np.ones((3, 3)))


def test_the_reference_clamp_keeps_acos_defined_for_a_straight_corner() -> None:
    # a corner whose two edges are exactly opposite: cos = −1 − rounding
    positions = np.array([[0.0, 0.0, 0.0], [1.0, 1e-9, 0.0], [-1.0, 0.0, 0.0], [0.3, 0.7, 0.2]])
    tris = [(0, 1, 2), (0, 1, 3)]
    expected = np.zeros((4, 3))
    for tri in tris:
        _accumulate_normal(positions, expected, tri)
    actual = np.zeros((4, 3))
    _accumulate_normals(positions, actual, tris)
    _assert_same_bits(actual, expected)
    assert np.isfinite(actual).all()
    assert math.isfinite(float(actual.sum()))


# --------------------------------------------------------------------------- #
# swept-tube signed distance
# --------------------------------------------------------------------------- #

RINGS = 241


def _envelope() -> TubeEnvelope:
    shape = build_profile(RampConstraints(), TunnelProfile())
    s = np.linspace(0.0, 120.0, RINGS)
    centers = np.stack([40.0 * np.sin(s / 40.0), 40.0 * (1 - np.cos(s / 40.0)), -0.1 * s], axis=1)
    return TubeEnvelope.build(centers, np.gradient(centers, axis=0), shape)


def _envelopes() -> list[TubeEnvelope]:
    env = _envelope()
    return [
        env,
        env.with_end_planes(True, False),
        env.with_end_planes(False, True),
        env.with_end_planes(True, True),
        env.floor_lowered(0.02),
        env.floor_lowered(0.02).with_end_planes(True, True),
    ]


def test_signed_distance_is_the_reference_bit_for_bit() -> None:
    envs = _envelopes()
    rng = np.random.default_rng(7)
    compared = infinite = 0
    for case in range(3000):
        env = envs[case % len(envs)]
        i = int(rng.integers(0, RINGS))
        n = int(rng.integers(1, 6))
        points = env.centers[i][None, :] + rng.normal(scale=2.5, size=(n, 3))
        if case % 5 == 0:
            # windows that reach a real end, with points past it: the +inf
            # span rule and the capped end planes
            window = (0, int(rng.integers(2, 30))) if case % 2 else (RINGS - 25, RINGS)
            end = env.centers[0] if case % 2 else env.centers[-1]
            points = end[None, :] + rng.normal(scale=4.0, size=(n, 3))
        else:
            window = (
                max(i - int(rng.integers(1, 25)), 0),
                min(i + int(rng.integers(2, 25)), RINGS),
            )
        expected = _reference_signed_distance(env, points, window)
        _assert_same_bits(env.signed_distance(points, window), expected)
        # the same window again: the memoized chords give the same bits
        _assert_same_bits(env.signed_distance(points, window), expected)
        compared += n
        infinite += int(np.isinf(expected).sum())
    assert compared > 8000
    assert 0 < infinite < compared  # both the finite and the +inf branch were exercised


def test_signed_distance_of_larger_batches_and_degenerate_calls() -> None:
    env = _envelope()
    rng = np.random.default_rng(11)
    for n in (64, 1000):
        points = env.centers[rng.integers(0, RINGS, size=n)] + rng.normal(scale=3.0, size=(n, 3))
        for window in ((0, RINGS), (40, 90), (0, 12), (RINGS - 12, RINGS)):
            _assert_same_bits(
                env.signed_distance(points, window),
                _reference_signed_distance(env, points, window),
            )
    # fewer than two rings, or no points: +inf / empty, as before
    assert np.isinf(env.signed_distance(env.centers[:3], (5, 6))).all()
    assert env.signed_distance(np.zeros((0, 3)), (0, 50)).shape == (0,)


def test_the_window_memo_is_not_part_of_the_envelope_identity() -> None:
    env = _envelope()
    env.signed_distance(env.centers[10:12] + 0.5, (0, 40))
    assert (0, 40) in env._window_chords
    lowered = env.floor_lowered(0.02)
    capped = env.with_end_planes(True, True)
    copied = replace(env)
    # a derived envelope starts with its own empty memo …
    for other in (lowered, capped, copied):
        assert other._window_chords == {}
        assert other._window_chords is not env._window_chords
    # … and the memo holds views of the centers, never a second copy of them
    a, ab, ab_len2 = env._window_chords[(0, 40)]
    assert np.shares_memory(a, env.centers)
    assert ab.shape == (39, 3) and ab_len2.shape == (39,)


# --------------------------------------------------------------------------- #
# deferred judgements (acceptance A1): the same rows, asked together
# --------------------------------------------------------------------------- #
#
# A junction cut asks its questions side by side (``junctions._resolve``)
# instead of one quad at a time. That is only the same mesh if a point reads
# the same bits whatever stands beside it in the query — which numpy gives for
# two rows or more, and does NOT give between a single row and a larger call.
# Both halves are held here; a numpy or CPU on which the first half stopped
# being true fails this module by name instead of moving a junction rim.


def _surface_points(env: TubeEnvelope, rng: np.random.Generator, n: int) -> FloatArray:
    """Points around ring centers, scattered across the tube wall."""
    rows = env.centers[rng.integers(40, 200, size=n)] + rng.normal(scale=2.5, size=(n, 3))
    return np.ascontiguousarray(rows, dtype=np.float64)


class _Recording:
    """An envelope that notes how many rows every query had."""

    def __init__(self, env: TubeEnvelope) -> None:
        self.env = env
        self.rows: list[int] = []

    def signed_distance(self, points: FloatArray, window: tuple[int, int]) -> FloatArray:
        self.rows.append(int(points.shape[0]))
        return self.env.signed_distance(points, window)


def test_a_row_reads_the_same_bits_whatever_stands_beside_it() -> None:
    rng = np.random.default_rng(229)
    compared = 0
    for env in _envelopes():
        for window in ((0, RINGS), (60, 130), (150, RINGS)):
            points = _surface_points(env, rng, 1500)
            whole = env.signed_distance(points, window)
            # the shapes a cut used to ask in: pairs (a bisection step), the
            # four corners of a quad, the eighteen edge samples, a ring row
            for size in (2, 3, 4, 18, 44, 511, 512, 513):
                for start in range(0, points.shape[0] - size + 1, size):
                    block = slice(start, start + size)
                    _assert_same_bits(env.signed_distance(points[block], window), whole[block])
            order = rng.permutation(points.shape[0])
            _assert_same_bits(env.signed_distance(points[order], window), whole[order])
            compared += int(points.shape[0])
            assert np.isfinite(whole).any()
    assert compared == 6 * 3 * 1500


def test_rows_are_chunked_without_ever_leaving_one_alone() -> None:
    from minegen.design.junctions import QUERY_CHUNK_ROWS, _rows_together

    env = _envelope()
    rng = np.random.default_rng(5)
    window = (30, 140)
    for n in (
        2,
        QUERY_CHUNK_ROWS,
        QUERY_CHUNK_ROWS + 1,
        QUERY_CHUNK_ROWS + 2,
        2 * QUERY_CHUNK_ROWS + 1,
        3 * QUERY_CHUNK_ROWS + 7,
    ):
        points = _surface_points(env, rng, n)
        recording = _Recording(env)
        out = _rows_together(recording, points, window)  # type: ignore[arg-type]
        _assert_same_bits(out, env.signed_distance(points, window))
        assert sum(recording.rows) == n
        assert min(recording.rows) >= 2, recording.rows
        assert max(recording.rows) <= QUERY_CHUNK_ROWS + 1


def test_a_question_keeps_its_kind_when_questions_are_answered_together() -> None:
    from minegen.design.junctions import _answer_together, _Crossings

    env = _envelope()
    rng = np.random.default_rng(17)
    window = (40, 160)
    single_a = _surface_points(env, rng, 1)
    single_b = _surface_points(env, rng, 1)
    pair = _surface_points(env, rng, 2)
    many = _surface_points(env, rng, 37)
    empty = np.zeros((0, 3))
    recording = _Recording(env)
    answers = _answer_together(
        [single_a, pair, empty, many, single_b],
        recording,  # type: ignore[arg-type]
        window,
    )
    # one row, and none, are the calls they always were; the rest is ONE query
    assert sorted(recording.rows) == [0, 1, 1, 39]
    for asked, answer in zip((single_a, pair, empty, many, single_b), answers, strict=True):
        _assert_same_bits(answer, env.signed_distance(asked, window))
    # a single point question among crossing questions is still its own call
    recording = _Recording(env)
    inside = env.centers[[80, 90, 100, 110]]
    outside = inside + np.array([0.0, 0.0, 9.0])
    crossings = [
        _Crossings(inside[:2], outside[:2], 0.1),
        _Crossings(inside[2:], outside[2:], -0.1),
    ]
    answers = _answer_together(
        [crossings[0], single_a, crossings[1]],
        recording,  # type: ignore[arg-type]
        window,
    )
    assert recording.rows.count(1) == 1 and set(recording.rows) == {1, 4}
    _assert_same_bits(answers[1], env.signed_distance(single_a, window))


def test_crossings_found_together_are_the_crossings_found_one_question_at_a_time() -> None:
    from minegen.design.junctions import (
        _boundary_crossings,
        _Crossings,
        _crossings_together,
    )

    rng = np.random.default_rng(23)
    compared = 0
    for env in _envelopes():
        window = (40, 180)
        asks: list[_Crossings] = []
        while len(asks) < 40:
            points = _surface_points(env, rng, 64)
            sd = env.signed_distance(points, window)
            level = float(rng.choice([0.1, -0.1, 1e-7]))
            inside = points[sd <= level]
            outside = points[np.isfinite(sd) & (sd > level)]
            m = int(rng.choice([2, 2, 2, 4]))
            if inside.shape[0] < m or outside.shape[0] < m:
                continue
            asks.append(_Crossings(inside[:m], outside[:m], level))
        together = _crossings_together(env, window, asks)
        for ask, (xs, ts) in zip(asks, together, strict=True):
            ref_xs, ref_ts = _boundary_crossings(
                env, window, ask.p_in, ask.p_out, ask.level, ask.level
            )
            _assert_same_bits(np.ascontiguousarray(xs), ref_xs)
            _assert_same_bits(np.ascontiguousarray(ts), ref_ts)
            compared += int(ts.shape[0])
    assert compared >= 6 * 40 * 2


def _quad_across(env: TubeEnvelope, rng: np.random.Generator) -> FloatArray:
    """A small quad [P00, P01, P10, P11] near the tube wall at a random ring."""
    i = int(rng.integers(60, 180))
    origin = env.centers[i] + rng.normal(scale=2.2, size=3)
    u = rng.normal(size=3)
    u = u / np.linalg.norm(u) * float(rng.uniform(0.3, 1.5))
    v = np.cross(u, rng.normal(size=3))
    v = v / np.linalg.norm(v) * float(rng.uniform(0.3, 1.5))
    return np.stack([origin, origin + u, origin + v, origin + u + v])


def _judge(env_quads: list[FloatArray], sds: list[FloatArray], level: float, index: int) -> Any:
    from minegen.design.junctions import _judge_quad_q

    return _judge_quad_q(
        env_quads[index], sds[index], 0.1, level, 7, index % 11, "JUNCTION:TEST", floor=False
    )


def test_judgements_side_by_side_return_what_each_returns_alone() -> None:
    from minegen.design.junctions import FloorClip, _ask_alone, _resolve

    rng = np.random.default_rng(41)
    kinds: dict[str, int] = {"INSIDE": 0, "OUTSIDE": 0, "MIXED": 0}
    clipped = 0
    for env in _envelopes():
        window = (40, 200)
        level = float(rng.choice([1e-7, -0.1]))
        quads = [_quad_across(env, rng) for _ in range(160)]
        sds = [env.signed_distance(q, window) for q in quads]
        together = _resolve([_judge(quads, sds, level, i) for i in range(len(quads))], env, window)
        for i, (judged, error) in enumerate(together):
            try:
                alone = _ask_alone(_judge(quads, sds, level, i), env, window)
            except Exception as exc:
                assert error is not None and type(error) is type(exc) and str(error) == str(exc)
                continue
            assert error is None and judged is not None
            kind, clip = judged
            ref_kind, ref_clip = alone
            assert kind == ref_kind
            kinds[kind] += 1
            assert (clip is None) == (ref_clip is None)
            if clip is None:
                continue
            assert isinstance(clip, FloorClip) and isinstance(ref_clip, FloorClip)
            clipped += 1
            assert clip.corners_outside == ref_clip.corners_outside
            assert len(clip.polygons) == len(ref_clip.polygons)
            for got, ref in zip(
                (*clip.polygons, *clip.params, *clip.chords, *clip.chord_params),
                (*ref_clip.polygons, *ref_clip.params, *ref_clip.chords, *ref_clip.chord_params),
                strict=True,
            ):
                _assert_same_bits(np.ascontiguousarray(got), np.ascontiguousarray(ref))
    # every kind, and real clips, were judged both ways
    assert min(kinds.values()) > 0, kinds
    assert clipped > 20, clipped


def test_the_first_failure_read_in_order_is_the_one_a_loop_would_have_met() -> None:
    from collections.abc import Generator

    from minegen.design.junctions import JunctionClipTopologyError, _resolve

    env = _envelope()
    window = (40, 160)
    rng = np.random.default_rng(3)
    asked = _surface_points(env, rng, 4)

    def judgement(index: int, rounds: int, fail: bool) -> Generator[Any, Any, int]:
        for _ in range(rounds):
            yield asked
        if fail:
            raise JunctionClipTopologyError(f"quad {index}")
        return index

    # the later judgement fails in an EARLIER round than the earlier one
    outcomes = _resolve(
        [judgement(0, 5, True), judgement(1, 1, True), judgement(2, 3, False)], env, window
    )
    assert [type(error).__name__ if error else None for _, error in outcomes] == [
        "JunctionClipTopologyError",
        "JunctionClipTopologyError",
        None,
    ]
    assert str(outcomes[0][1]) == "quad 0" and str(outcomes[1][1]) == "quad 1"
    assert outcomes[2][0] == 2
    # a judgement that asks nothing is answered without a query
    recording = _Recording(env)
    assert _resolve([judgement(9, 0, False)], recording, window) == [(9, None)]  # type: ignore[arg-type]
    assert recording.rows == []
