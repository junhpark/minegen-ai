"""Acceptance C1 — the cumulative function the 4D figures are read from
(``analysis/playback.py``), on windows written by hand.

An amount ``Q`` over a task window ``[a, b]`` has contributed
``Q · clamp((t − a)/(b − a), 0, 1)`` at day ``t``; an amount at one day has
contributed all of ``Q`` from that day on. The series stores that function at
its change points; these tests hold it against the formula itself.
"""

from __future__ import annotations

import itertools
import math
import random
from dataclasses import replace
from typing import Any

import pytest

from minegen.analysis.builder import build_analysis
from minegen.analysis.integrity import AnalysisSourceInconsistentError
from minegen.analysis.playback import (
    PlaybackSeries,
    build_playback,
    cumulative_series,
    value_at,
)
from minegen.analysis.schedule_facts import build_schedule_facts
from minegen.analysis.timeseries import build_timeseries
from minegen.core.models import GeologyConfig
from tests import analysis_support as fx

Window = tuple[float, float, float]


def formula(windows: list[Window], day: float) -> float:
    """The definition, entry by entry — the oracle of every test here."""
    parts = []
    for a, b, q in windows:
        if b > a:
            parts.append(q * min(1.0, max(0.0, (day - a) / (b - a))))
        else:
            parts.append(q if day >= a else 0.0)
    return math.fsum(parts)


def test_one_window_grows_linearly_and_stays_at_its_amount() -> None:
    series = cumulative_series([(10.0, 30.0, 400.0)], 0.0, 100.0)
    assert series.days == [0.0, 10.0, 30.0, 100.0]
    assert series.cumulative == [0.0, 0.0, 400.0, 400.0]
    assert series.rate_per_day == [0.0, 20.0, 0.0, 0.0]
    assert value_at(series, 0.0) == 0.0
    assert value_at(series, 10.0) == 0.0
    assert value_at(series, 15.0) == 100.0
    assert value_at(series, 29.9) == pytest.approx(398.0, abs=1e-9)
    assert value_at(series, 30.0) == 400.0
    assert value_at(series, 30.1) == 400.0
    assert value_at(series, 100.0) == 400.0


def test_the_day_is_clamped_to_the_schedule() -> None:
    series = cumulative_series([(0.0, 50.0, 100.0)], 0.0, 50.0)
    assert value_at(series, -5.0) == 0.0
    assert value_at(series, 1e9) == 100.0


def test_an_amount_at_one_day_is_whole_on_that_day() -> None:
    """The initial capital at day 0: it is there AT day 0, all of it, once."""
    series = cumulative_series([(0.0, 0.0, 20_000_000.0), (0.0, 100.0, 1_000.0)], 0.0, 100.0)
    assert series.days == [0.0, 100.0]
    assert series.cumulative[0] == 20_000_000.0
    assert value_at(series, 0.0) == 20_000_000.0
    assert value_at(series, 50.0) == 20_000_500.0
    assert value_at(series, 100.0) == 20_001_000.0
    # reading earlier days again, in any order, gives the same values: nothing
    # is added twice by going back or by playing the schedule again
    for day in (100.0, 0.0, 50.0, 0.0, 100.0, 50.0):
        assert value_at(series, day) == formula(
            [(0.0, 0.0, 20_000_000.0), (0.0, 100.0, 1_000.0)], day
        )


def test_an_event_inside_the_schedule_is_included_on_its_day_and_not_before() -> None:
    series = cumulative_series([(40.0, 40.0, 7.0), (0.0, 80.0, 80.0)], 0.0, 80.0)
    assert value_at(series, 39.999) == pytest.approx(39.999, abs=1e-12)
    assert value_at(series, 40.0) == 47.0
    assert value_at(series, 40.001) == pytest.approx(47.001, abs=1e-12)


def test_windows_that_overlap_add_up_and_the_last_day_is_the_total() -> None:
    windows = [(0.0, 10.0, 10.0), (5.0, 15.0, 30.0), (5.0, 5.0, 2.0), (15.0, 40.0, 0.5)]
    series = cumulative_series(windows, 0.0, 40.0)
    assert series.days == [0.0, 5.0, 10.0, 15.0, 40.0]
    for day in (0.0, 2.5, 5.0, 7.5, 10.0, 12.0, 15.0, 27.0, 40.0):
        assert value_at(series, day) == pytest.approx(formula(windows, day), abs=1e-12)
    assert series.cumulative[-1] == math.fsum(q for _, _, q in windows)
    assert series.rate_per_day[-1] == 0.0


def test_a_zero_amount_adds_no_change_point_and_a_cost_may_be_negative() -> None:
    series = cumulative_series([(3.0, 4.0, 0.0), (0.0, 10.0, -50.0)], 0.0, 10.0)
    assert series.days == [0.0, 10.0]
    assert value_at(series, 4.0) == -20.0


def test_no_window_at_all_is_zero_over_the_schedule() -> None:
    series = cumulative_series([], 0.0, 12.0)
    assert (series.days, series.cumulative, series.rate_per_day) == (
        [0.0, 12.0],
        [0.0, 0.0],
        [0.0, 0.0],
    )
    assert value_at(series, 6.0) == 0.0


def test_a_window_outside_the_schedule_is_an_error() -> None:
    with pytest.raises(ValueError, match="outside the schedule"):
        cumulative_series([(0.0, 20.0, 1.0)], 0.0, 10.0)
    with pytest.raises(ValueError, match="outside the schedule"):
        cumulative_series([(-1.0, -1.0, 1.0)], 0.0, 10.0)


def _long_schedule(seed: int, count: int) -> tuple[list[Window], float]:
    """A serial chain of awkward windows with a few that overlap, over tens of
    thousands of days, plus an amount at day 0 — the shape of a Cut & Fill
    schedule."""
    rng = random.Random(seed)
    windows: list[Window] = [(0.0, 0.0, 20_000_000.0)]
    day = 0.0
    for index in range(count):
        length = rng.uniform(0.3, 9.7)
        windows.append((day, day + length, rng.uniform(1e2, 3e5) / 3.0))
        if index % 7 == 0:
            windows.append((day + length / 3.0, day + 2.5 * length, rng.uniform(1.0, 1e4) / 7.0))
        day += length
    end = max(b for _, b, _ in windows)
    windows.append((0.0, end, end * 1234.5678))  # the fixed cost over the whole schedule
    return windows, end


def test_every_change_point_is_the_exact_sum_of_its_parts_on_a_long_schedule() -> None:
    """20,000 windows over ~100,000 days (25,000 change points): the value stored at EVERY change
    point is the correctly rounded sum of the formula's parts — not a running
    total that gathers an error with every step."""
    windows, end = _long_schedule(7, 20_000)
    series = cumulative_series(windows, 0.0, end)
    assert len(series.days) > 25_000
    assert series.days == sorted(set(series.days))
    rng = random.Random(1)
    picked = rng.sample(range(len(series.days)), 400)
    for index in [0, 1, 2, len(series.days) - 2, len(series.days) - 1, *picked]:
        assert series.cumulative[index] == formula(windows, series.days[index]), index
    assert series.cumulative[-1] == math.fsum(q for _, _, q in windows)
    # … which a total carried forward from point to point is not
    carried = series.cumulative[0]
    for i in range(1, len(series.days)):
        carried += series.rate_per_day[i - 1] * (series.days[i] - series.days[i - 1])
    assert carried != series.cumulative[-1]
    assert abs(carried - series.cumulative[-1]) < 1e-3  # small, and not carried into the answer


def test_a_day_between_change_points_is_the_formula_within_rounding() -> None:
    windows, end = _long_schedule(11, 5_000)
    series = cumulative_series(windows, 0.0, end)
    rng = random.Random(2)
    total = series.cumulative[-1]
    for _ in range(2_000):
        day = rng.uniform(0.0, end)
        assert value_at(series, day) == pytest.approx(formula(windows, day), rel=1e-13, abs=1e-6)
    # the amounts are all positive: the function never decreases
    days = sorted(rng.uniform(0.0, end) for _ in range(500))
    values = [value_at(series, day) for day in days]
    assert all(b >= a - 1e-6 for a, b in itertools.pairwise(values))
    assert value_at(series, end) == total


def test_a_lookup_visits_a_logarithmic_number_of_points() -> None:
    """The lookup is a bisection: ~17 probes for 100,000 points, never a scan."""

    class Counted(list[float]):
        reads = 0

        def __getitem__(self, index):  # type: ignore[no-untyped-def,override]
            Counted.reads += 1
            return super().__getitem__(index)

    windows, end = _long_schedule(3, 50_000)
    series = cumulative_series(windows, 0.0, end)
    counted = series.model_copy(update={"days": Counted(series.days)})
    Counted.reads = 0
    value_at(counted, end * 0.37)
    assert Counted.reads <= 2 * math.ceil(math.log2(len(series.days))) + 6, Counted.reads


# --------------------------------------------------------------------------- #
# the payload: the same ledger as the buckets, read at a day
# --------------------------------------------------------------------------- #
QUANTITIES = (
    "development_length_m",
    "development_excavation_m3",
    "production_tonnes",
    "backfill_m3",
    "cemented_backfill_m3",
)
MONEY = ("cost", "revenue", "net_cashflow")


def _series(payload: Any, name: str) -> PlaybackSeries:
    series = getattr(payload.series, name)
    assert isinstance(series, PlaybackSeries)
    return series


@pytest.mark.parametrize("bucket_days", [30.0, 7.0, 1.0])
def test_the_playback_and_the_buckets_are_two_readings_of_one_ledger(bucket_days: float) -> None:
    inputs = fx.inputs()
    buckets = build_timeseries(inputs, bucket_days)
    playback = build_playback(inputs)
    assert playback.availability == "AVAILABLE" and playback.reason is None
    assert (playback.start_day, playback.end_day) == (buckets.start_day, buckets.end_day)
    # the timeline the figures belong to, in the words of the timeline itself
    assert inputs.timeline is not None
    assert playback.timeline_source_revision == inputs.timeline.raw["sourceRevision"]
    assert playback.totals is not None and buckets.totals is not None
    for name in (*QUANTITIES, *MONEY):
        series = _series(playback, name)
        # at the end of every bucket the function is the running sum of the buckets
        for bucket in buckets.buckets:
            assert value_at(series, bucket.end_day) == pytest.approx(
                getattr(bucket.cumulative, name), rel=1e-9, abs=1e-9
            ), (name, bucket.index)
        # the last day is the mine total, and the totals are that value itself
        assert series.days[-1] == playback.end_day
        assert getattr(playback.totals, name) == series.cumulative[-1]
        assert series.cumulative[-1] == pytest.approx(
            getattr(buckets.totals, name), rel=1e-9, abs=1e-9
        )
        assert len(series.days) == len(series.cumulative) == len(series.rate_per_day)
        assert series.days == sorted(set(series.days))
        assert series.rate_per_day[-1] == 0.0


def test_the_money_of_the_playback_is_the_analysis_summary() -> None:
    inputs = fx.inputs()
    summary = build_analysis(inputs).economics.summary
    playback = build_playback(inputs)
    assert summary is not None and playback.totals is not None
    assert playback.totals.cost == pytest.approx(summary.total_cost, rel=1e-12)
    assert playback.totals.revenue == pytest.approx(summary.total_revenue, rel=1e-12)
    assert playback.totals.net_cashflow == pytest.approx(
        summary.undiscounted_net_cashflow, rel=1e-12
    )
    # the initial capital is an event of day 0 and is included ON day 0 — the
    # bucketed series only shows it at the end of the first bucket
    cost, net = _series(playback, "cost"), _series(playback, "net_cashflow")
    assert summary.initial_capital_cost == 500.0
    assert value_at(cost, 0.0) == 500.0
    assert value_at(net, 0.0) == -500.0
    assert value_at(_series(playback, "revenue"), 0.0) == 0.0
    # net is revenue minus cost at every change point of the three series
    days = sorted({*cost.days, *net.days, *_series(playback, "revenue").days})
    for day in days:
        assert value_at(net, day) == pytest.approx(
            value_at(_series(playback, "revenue"), day) - value_at(cost, day),
            rel=1e-12,
            abs=1e-9,
        )


def test_a_day_inside_a_bucket_is_not_the_end_of_the_last_complete_bucket() -> None:
    """What the bucketed figures did: day 44 read as day 30. Production that
    is under way between the two is in the playback and not in the bucket."""
    inputs = fx.inputs()
    buckets = build_timeseries(inputs, 30.0)
    series = _series(build_playback(inputs), "net_cashflow")
    moving = [
        b
        for b in buckets.buckets
        if b.bucket.net_cashflow not in (None, 0.0) and b.end_day - b.start_day == 30.0
    ]
    assert moving
    bucket = moving[0]
    previous = value_at(series, bucket.start_day)
    inside = value_at(series, bucket.start_day + 14.0)
    assert inside != previous
    assert min(previous, value_at(series, bucket.end_day)) <= inside
    assert inside <= max(previous, value_at(series, bucket.end_day))


def test_without_economics_the_quantities_stay_and_no_money_series_is_made() -> None:
    playback = build_playback(fx.inputs_without_config())
    assert playback.availability == "AVAILABLE"
    assert playback.economics.availability == "NOT_CONFIGURED"
    assert playback.economics.reason == "Planning economics is not configured."
    assert playback.series is not None and playback.totals is not None
    assert playback.series.cost is None and playback.series.revenue is None
    assert playback.series.net_cashflow is None
    # absent is null, never 0
    assert (playback.totals.cost, playback.totals.revenue, playback.totals.net_cashflow) == (
        None,
        None,
        None,
    )
    assert playback.totals.production_tonnes > 0.0


def test_development_tonnes_need_a_declared_density() -> None:
    base = fx.inputs()
    absent = build_playback(base)
    assert absent.series is not None and absent.totals is not None
    assert absent.development_tonnes.status == "NOT_CONFIGURED"
    assert absent.series.development_tonnes is None
    assert absent.totals.development_tonnes is None
    geology = GeologyConfig.model_validate(
        {**base.scenario.geology.model_dump(by_alias=True), "hostRockDensity": 2.65}
    )
    dense = build_playback(
        replace(base, scenario=base.scenario.model_copy(update={"geology": geology}))
    )
    assert dense.series is not None and dense.totals is not None
    assert dense.development_tonnes.status == "AVAILABLE"
    tonnes, volume = dense.series.development_tonnes, dense.series.development_excavation_m3
    assert tonnes is not None
    assert tonnes.days == volume.days
    for t, v in zip(tonnes.cumulative, volume.cumulative, strict=True):
        assert t == pytest.approx(v * 2.65, rel=1e-12)


def test_a_missing_schedule_is_a_payload_without_series_never_a_refusal() -> None:
    playback = build_playback(fx.inputs(with_timeline=False))
    assert playback.availability == "NOT_AVAILABLE"
    assert playback.reason is not None and "schedule" in playback.reason
    assert playback.series is None and playback.totals is None
    assert (playback.start_day, playback.end_day) == (None, None)
    assert playback.timeline_source_revision is None
    facts = build_schedule_facts(fx.inputs(with_timeline=False))
    assert facts.availability == "NOT_AVAILABLE" and facts.facts is None
    assert facts.reason == playback.reason
    assert facts.identity == playback.identity


def test_the_identity_moves_with_every_source_and_with_the_economics() -> None:
    base = fx.inputs()
    identity = build_playback(base).identity
    assert identity == build_playback(fx.inputs()).identity
    assert identity == build_schedule_facts(base).identity
    assert len(identity) == 16
    for changed in (
        replace(base, scenario_revision="another scenario"),
        replace(base, economics_revision="another economics"),
        replace(base, timeline=replace(base.timeline, revision="another timeline")),
        replace(base, production=replace(base.production, revision="another production")),
        replace(base, network=replace(base.network, revision="another network")),
    ):
        assert build_playback(changed).identity != identity


def test_a_task_window_outside_its_own_schedule_is_a_typed_inconsistency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from minegen.analysis import playback as module

    def outside(_prepared: Any) -> list[tuple[str, float, float, float]]:
        return [("production_tonnes", 0.0, fx.END_DAY + 1.0, 10.0)]

    monkeypatch.setattr(module, "quantity_entries", outside)
    with pytest.raises(AnalysisSourceInconsistentError, match="outside the schedule"):
        build_playback(fx.inputs())
