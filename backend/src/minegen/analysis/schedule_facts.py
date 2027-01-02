"""The schedule-facts projection (acceptance B1):

    GET …/analysis/schedule-facts

``scheduling.facts`` read back from the VERIFIED baseline schedule of a
stored mine — milestones (first production, the last development, stoping,
mucking, backfill and cure days, the end), the chain of tasks that ends the
schedule with its days per task type, and for Cut & Fill the fill cycles
(counts, the preparation and cure durations the tasks carry, panel
concurrency).

Same sources and the same verification as the time series
(``timeseries_sources``): a missing source is a NOT_AVAILABLE payload, a
present but inconsistent one a typed refusal. Read-only — nothing is
generated, rescheduled or stored; E2's constrained schedule, a fill-cycle
preview and what-if schedules never reach this projection.
"""

from __future__ import annotations

from typing import Literal

from minegen.analysis.builder import AnalysisInputs
from minegen.analysis.models import AnalysisSources, Availability
from minegen.analysis.playback import source_identity
from minegen.analysis.timeseries import timeseries_sources
from minegen.core.models import ApiModel
from minegen.scheduling.facts import ScheduleFacts, schedule_facts

__all__ = ["ScheduleFactsPayload", "build_schedule_facts"]


class ScheduleFactsPayload(ApiModel):
    status: Literal["SUCCESS"] = "SUCCESS"
    sources: AnalysisSources
    #: ONE value over every source revision (``analysis/playback.py``)
    identity: str
    availability: Availability
    reason: str | None
    facts: ScheduleFacts | None
    schedule: Literal["STORED_BASELINE"] = "STORED_BASELINE"


def build_schedule_facts(inputs: AnalysisInputs) -> ScheduleFactsPayload:
    prepared = timeseries_sources(inputs)
    identity = source_identity(prepared.sources)
    if prepared.missing_reason is not None:
        return ScheduleFactsPayload(
            sources=prepared.sources,
            identity=identity,
            availability="NOT_AVAILABLE",
            reason=prepared.missing_reason,
            facts=None,
        )
    assert prepared.timeline is not None
    return ScheduleFactsPayload(
        sources=prepared.sources,
        identity=identity,
        availability="AVAILABLE",
        reason=None,
        facts=schedule_facts(prepared.timeline, prepared.payload),
    )
