"""Point-in-time playback of the baseline schedule (acceptance C1):

    GET …/analysis/playback

What has been developed, mined, filled, spent and earned BY a chosen day of
the stored baseline schedule — the figures the 4D view shows beside the
geometry of that day.

Why the bucketed time series could not answer this. It reports whole buckets:
a day inside a bucket had to be read as the end of the last COMPLETE one, so
the figures lagged the geometry by up to a bucket, the initial capital showed
one bucket late, and a schedule that does not end on a bucket boundary never
reached its own totals (measured on the reference Cut & Fill mines: the last
complete 30-day bucket is short of the ledger's final net cashflow by
183,433.30 and 245,361.53 USD).

ONE ledger. The entries are the ones the buckets are made of — the physical
quantities of ``timeseries.quantity_entries`` and the money of
``builder.economics_ledger`` (``BucketLedger.entries``). Nothing is priced,
allocated or scheduled a second time here; the buckets and this playback are
two readings of the same list.

Reading an entry at a day ``t``. An amount ``Q`` attached to a task window
``[a, b]`` with ``b > a`` has contributed ``Q · clamp((t − a)/(b − a), 0, 1)``;
an amount at a single day (``b <= a``: the initial capital at day 0) has
contributed all of ``Q`` from that day on — the events of the day are
INCLUDED. This is the plan's linear allocation over the task window, not an
observation of what happened.

The answer is a piecewise-linear function per series, stored at its change
points (every window start and end, plus the schedule's own first and last
day):

    days[i]         the change points, ascending
    cumulative[i]   the value AT days[i], the events of that day included
    ratePerDay[i]   the change per day from days[i] until days[i + 1]

    value(t) = cumulative[i] + ratePerDay[i] · (t − days[i]),
               i = the last index with days[i] <= t        (a bisection)

Each ``cumulative[i]`` is summed on its own — the completed amounts exactly
(a running exact sum) plus the open windows' parts — never carried forward
from the point before, so no rounding error grows along a schedule of tens of
thousands of days. Building is O(N log N); a lookup is O(log N).

Read-only: no persistence, no invalidation, no rescheduling. Nothing about
the future is computed for a day, and no discounted figure depends on it:
NPV and IRR stay the whole-plan values of the analysis.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Sequence
from typing import Final, Literal

from minegen.analysis.builder import AnalysisInputs
from minegen.analysis.cashflow import COLUMNS
from minegen.analysis.integrity import AnalysisSourceInconsistentError
from minegen.analysis.models import ECONOMICS_DISCLAIMER, AnalysisSources, Availability
from minegen.analysis.timeseries import (
    DEFAULT_BUCKET_DAYS,
    DevelopmentTonnesStatus,
    TimeseriesEconomicsStatus,
    TimeseriesQuantities,
    economics_entries,
    quantity_entries,
    timeseries_sources,
)
from minegen.core.models import ApiModel

__all__ = [
    "PlaybackPayload",
    "PlaybackSeries",
    "PlaybackSeriesSet",
    "build_playback",
    "cumulative_series",
    "source_identity",
    "value_at",
]

#: the money columns that are costs (every ledger column but the revenue)
_COST_COLUMNS: Final[frozenset[str]] = frozenset(COLUMNS[:-1])

#: one amount over a window: ``(startDay, endDay, amount)``
Window = tuple[float, float, float]


class PlaybackSeries(ApiModel):
    """One cumulative quantity as a piecewise-linear function of the day."""

    days: list[float]
    #: the value AT ``days[i]``, the events of that day included
    cumulative: list[float]
    #: the change per day from ``days[i]`` until ``days[i + 1]``
    rate_per_day: list[float]


class PlaybackSeriesSet(ApiModel):
    development_length_m: PlaybackSeries
    development_excavation_m3: PlaybackSeries
    #: ``null`` unless ``scenario.geology.hostRockDensity`` is declared
    development_tonnes: PlaybackSeries | None
    production_tonnes: PlaybackSeries
    backfill_m3: PlaybackSeries
    cemented_backfill_m3: PlaybackSeries
    #: money — ``null`` unless planning economics is configured and available
    cost: PlaybackSeries | None
    revenue: PlaybackSeries | None
    #: ``revenue − cost`` (undiscounted)
    net_cashflow: PlaybackSeries | None


class PlaybackPayload(ApiModel):
    status: Literal["SUCCESS"] = "SUCCESS"
    sources: AnalysisSources
    #: ONE value over every source revision — the schedule AND the economics
    #: inputs. A reader holding figures of another identity shows none of them.
    identity: str
    availability: Availability
    reason: str | None
    #: ``sourceRevision`` as the timeline document itself carries it — the
    #: value the 4D view holds for the timeline it draws. Figures of another
    #: timeline than the one on screen are not shown beside its geometry.
    timeline_source_revision: str | None
    start_day: float | None
    end_day: float | None
    development_tonnes: DevelopmentTonnesStatus
    economics: TimeseriesEconomicsStatus
    series: PlaybackSeriesSet | None
    #: the value of every series at ``endDay`` (the mine totals)
    totals: TimeseriesQuantities | None
    semantics: Literal["CUMULATIVE_AT_DAY_EVENTS_OF_THE_DAY_INCLUDED"] = (
        "CUMULATIVE_AT_DAY_EVENTS_OF_THE_DAY_INCLUDED"
    )
    allocation: Literal["LINEAR_OVER_TASK_WINDOW"] = "LINEAR_OVER_TASK_WINDOW"
    schedule: Literal["STORED_BASELINE"] = "STORED_BASELINE"
    disclaimer: str = ECONOMICS_DISCLAIMER


class _ExactSum:
    """A running sum without rounding error (Shewchuk's grow-expansion, the
    algorithm of ``math.fsum``, kept between additions)."""

    def __init__(self) -> None:
        self._partials: list[float] = []

    def add(self, x: float) -> None:
        partials = self._partials
        i = 0
        for y in partials:
            if abs(x) < abs(y):
                x, y = y, x
            hi = x + y
            lo = y - (hi - x)
            if lo:
                partials[i] = lo
                i += 1
            x = hi
        partials[i:] = [x]

    def plus(self, more: Iterable[float]) -> float:
        """The correctly rounded sum of everything added and ``more``."""
        return math.fsum((*self._partials, *more))


def cumulative_series(
    windows: Iterable[Window], start_day: float, end_day: float
) -> PlaybackSeries:
    """The cumulative function of ``windows`` at its change points. A window
    that does not lie inside ``[start_day, end_day]`` is an input error: the
    schedule's end day is the last end of its tasks."""
    linear: list[Window] = []
    points: list[tuple[float, float]] = []
    days = {start_day, end_day}
    for a, b, amount in windows:
        if amount == 0.0:
            continue
        if not (start_day <= a and max(a, b) <= end_day):
            raise ValueError(
                f"window [{a}, {b}] lies outside the schedule [{start_day}, {end_day}]"
            )
        days.add(a)
        if b > a:
            linear.append((a, b, amount))
            days.add(b)
        else:
            points.append((a, amount))
    ordered = sorted(days)
    linear.sort(key=lambda w: w[0])
    points.sort(key=lambda p: p[0])
    done = _ExactSum()
    active: list[Window] = []
    next_linear = next_point = 0
    cumulative: list[float] = []
    rates: list[float] = []
    for day in ordered:
        # windows that have ended are whole; the others keep running
        still: list[Window] = []
        for window in active:
            if window[1] <= day:
                done.add(window[2])
            else:
                still.append(window)
        active = still
        while next_point < len(points) and points[next_point][0] <= day:
            done.add(points[next_point][1])  # the events of the day are included
            next_point += 1
        while next_linear < len(linear) and linear[next_linear][0] <= day:
            active.append(linear[next_linear])
            next_linear += 1
        # the definition itself, term by term: Q · ((t − a) / (b − a))
        cumulative.append(done.plus(q * ((day - a) / (b - a)) for a, b, q in active))
        rates.append(math.fsum(q / (b - a) for a, b, q in active))
    return PlaybackSeries(days=ordered, cumulative=cumulative, rate_per_day=rates)


def value_at(series: PlaybackSeries, day: float) -> float:
    """The series at ``day`` (clamped to its own first and last day). The
    reference reading of the payload: the frontend's lookup is this function
    (``frontend/src/timeline/playbackSeries.ts``)."""
    days = series.days
    if day <= days[0]:
        return series.cumulative[0]
    if day >= days[-1]:
        return series.cumulative[-1]
    low, high = 0, len(days) - 1
    while high - low > 1:
        mid = (low + high) // 2
        if days[mid] <= day:
            low = mid
        else:
            high = mid
    return series.cumulative[low] + series.rate_per_day[low] * (day - days[low])


def source_identity(sources: AnalysisSources) -> str:
    """ONE value over every source revision of a projection — the scenario,
    the network, the production, the timeline AND the economics inputs."""
    document = json.dumps(sources.model_dump(mode="json", by_alias=True), sort_keys=True)
    return hashlib.sha256(document.encode()).hexdigest()[:16]


def _scaled(windows: Sequence[Window], factor: float) -> list[Window]:
    return [(a, b, amount * factor) for a, b, amount in windows]


def build_playback(inputs: AnalysisInputs) -> PlaybackPayload:
    prepared = timeseries_sources(inputs)
    identity = source_identity(prepared.sources)
    if prepared.missing_reason is not None:
        reason = prepared.missing_reason
        return PlaybackPayload(
            sources=prepared.sources,
            identity=identity,
            availability="NOT_AVAILABLE",
            reason=reason,
            timeline_source_revision=(
                prepared.timeline.source_revision if prepared.timeline is not None else None
            ),
            start_day=None,
            end_day=None,
            development_tonnes=prepared.development_tonnes,
            economics=prepared.economics.model_copy(
                update={"reason": prepared.economics.reason or reason}
            ),
            series=None,
            totals=None,
        )
    timeline = prepared.timeline
    assert timeline is not None
    start, end = timeline.start_day, timeline.end_day
    by_column: dict[str, list[Window]] = {}
    for column, a, b, amount in quantity_entries(prepared):
        by_column.setdefault(column, []).append((a, b, amount))

    def of(windows: Iterable[Window]) -> PlaybackSeries:
        try:
            return cumulative_series(windows, start, end)
        except ValueError as error:
            # a task window outside its own schedule: the sources disagree
            raise AnalysisSourceInconsistentError(str(error)) from error

    def series(column: str) -> PlaybackSeries:
        return of(by_column.get(column, []))

    excavation = by_column.get("development_excavation_m3", [])
    density = prepared.density
    # the money: the SAME ledger the Planning Cashflow is made of. Its bucket
    # width decides nothing here — the entries are read, not the buckets
    bucket_days = (
        inputs.economics.cashflow_bucket_days
        if inputs.economics is not None
        else DEFAULT_BUCKET_DAYS
    )
    ledger, economics_status = economics_entries(prepared, inputs, bucket_days)
    cost = revenue = net = None
    if ledger is not None:
        costs = [(a, b, q) for column, a, b, q in ledger.entries if column in _COST_COLUMNS]
        revenues = [(a, b, q) for column, a, b, q in ledger.entries if column == "revenue"]
        cost = of(costs)
        revenue = of(revenues)
        net = of([*revenues, *_scaled(costs, -1.0)])
    series_set = PlaybackSeriesSet(
        development_length_m=series("development_length_m"),
        development_excavation_m3=series("development_excavation_m3"),
        development_tonnes=of(_scaled(excavation, density)) if density is not None else None,
        production_tonnes=series("production_tonnes"),
        backfill_m3=series("backfill_m3"),
        cemented_backfill_m3=series("cemented_backfill_m3"),
        cost=cost,
        revenue=revenue,
        net_cashflow=net,
    )

    def last(s: PlaybackSeries | None) -> float | None:
        return None if s is None else s.cumulative[-1]

    totals = TimeseriesQuantities(
        development_length_m=series_set.development_length_m.cumulative[-1],
        development_excavation_m3=series_set.development_excavation_m3.cumulative[-1],
        development_tonnes=last(series_set.development_tonnes),
        production_tonnes=series_set.production_tonnes.cumulative[-1],
        backfill_m3=series_set.backfill_m3.cumulative[-1],
        cemented_backfill_m3=series_set.cemented_backfill_m3.cumulative[-1],
        cost=last(cost),
        revenue=last(revenue),
        net_cashflow=last(net),
    )
    return PlaybackPayload(
        sources=prepared.sources,
        identity=identity,
        availability="AVAILABLE",
        reason=None,
        timeline_source_revision=timeline.source_revision,
        start_day=start,
        end_day=end,
        development_tonnes=prepared.development_tonnes,
        economics=economics_status,
        series=series_set,
        totals=totals,
    )
