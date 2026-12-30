"""A run that has ended, as a file (Phase 24D, rule 238): ONE document, and
the same document as rows.

What is exported is what is STORED — the definition the run was registered
with, its cases in their recorded order (the cases that were never run
included), each with the outcome as the evaluation answered it and the
difference the final record holds. Nothing is evaluated, nothing of a mine is
read, and nothing is re-derived: a number that is not stored is absent here
(``null`` in the document, an empty cell in a row), with the reason beside
it, never a zero.

The CSV is made FROM the document (:func:`export_rows`), so the two cannot
disagree: every cell is a value of the document, numbers written with
``repr`` (the shortest text that reads back as the same number — a sign, an
exponent and every digit kept).

A text cell is never a formula. Free text (a name, a label, a reason) that a
spreadsheet would execute — it starts with ``=``, ``+``, ``-``, ``@``, a tab
or a carriage return — is written behind one apostrophe. A NUMBER is not
text: ``-11967325.6`` stays a number.

No path of this machine, no traceback, no request key and no array of a mine
is part of an export.

Pure: records and views in, a document and text out.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping, Sequence
from typing import Any, Final

from minegen.experiments.definitions import FACTOR_KEYS
from minegen.experiments.design import DesignDefinition
from minegen.experiments.records import (
    Capture,
    DesignCaptureRecord,
    RunRecord,
    RunView,
    Units,
)

__all__ = ["COLUMNS", "EXPORT_FORMAT", "export_csv", "export_document", "export_rows"]

EXPORT_FORMAT: Final = "experiment-run-export-v1"

#: what a spreadsheet takes for the start of a formula
_FORMULA_STARTS: Final = ("=", "+", "-", "@", "\t", "\r")

#: the columns of a row — fixed, in this order, for both kinds of experiment.
#: A column that does not apply to a row is empty there (a what-if case has
#: no candidate; a design case is evaluated at every factor 1).
COLUMNS: Final[tuple[str, ...]] = (
    "exportFormat",
    "experimentId",
    "runId",
    "parentRunId",
    "scenarioId",
    "snapshotId",
    "contentId",
    "kind",
    "runStatus",
    "runReasonCode",
    "caseId",
    "ordinal",
    "baseline",
    "baselineCaseId",
    "label",
    "candidateId",
    "candidateRank",
    "candidateFamily",
    "candidateTargetGradient",
    *(f"factor.{key}" for key in FACTOR_KEYS),
    "execution",
    "status",
    "reason",
    "errorCode",
    "errorStage",
    "problem",
    "planningNpv",
    "undiscountedNetCashflow",
    "currencyCode",
    "planningIrrStatus",
    "annualRate",
    "irrReason",
    "mineDurationDays",
    "firstProductionDay",
    "endDay",
    "scheduleRebuilt",
    "difference.basis",
    "difference.planningNpv",
    "difference.undiscountedNetCashflow",
    "difference.mineDurationDays",
    "difference.firstProductionDay",
    "difference.endDay",
    "difference.planningIrrAnnualRate",
    "difference.reason",
    "workUnits",
    "budgetUnit",
    "timeUnit",
    "irrUnit",
    "factorUnit",
    "storeFormat",
    "evaluationContract",
    "engineSha",
    "designProcedure",
    "evaluationContentId",
)


def _capture_summary(capture: Capture | None) -> dict[str, Any] | None:
    """What the run was computed FROM, as its capture record says — the
    identities of the kept files, never their bytes."""
    if capture is None:
        return None
    summary: dict[str, Any] = {
        "snapshotId": capture.snapshot_id,
        "capturedAt": capture.captured_at,
        "scenarioId": capture.scenario_id,
        "contentId": capture.content_id,
        "totalBytes": capture.total_bytes,
        "scenario": capture.scenario.model_dump(mode="json", by_alias=True),
        "currencyCode": capture.currency_code,
        "files": [
            {
                "name": f.name,
                "kind": f.kind,
                "present": f.present,
                "revision": f.revision,
                "size": f.size,
                "sha256": f.sha256,
            }
            for f in capture.files
        ],
    }
    if isinstance(capture, DesignCaptureRecord):
        summary["inputsFormat"] = capture.inputs_format
        summary["catalogue"] = capture.catalogue.model_dump(mode="json", by_alias=True)
    else:
        summary["sources"] = capture.sources.model_dump(mode="json", by_alias=True)
        summary["scenarioRevision"] = capture.provenance.scenario_revision
    return summary


def export_document(
    run: RunRecord,
    view: RunView,
    capture: Capture | None,
    *,
    experiment_name: str | None,
    exported_at: str,
) -> dict[str, Any]:
    """The export of ONE run that has ended. ``run`` is its record (the
    definition is the copy the run was registered with), ``view`` what the
    stored records answer for it, ``capture`` the record of the capture the
    run names — ``None`` when that record is not established as the run's
    own: then the currency is not known and is ``null``, not guessed.

    ``observation`` is kept APART from everything stored: when the export was
    made and what a reader had to be told then (``warnings``)."""
    seen = view.model_dump(mode="json", by_alias=True)
    definition = run.definition
    design = isinstance(definition, DesignDefinition)
    units = Units(currency=None if capture is None else capture.currency_code)
    cases: list[dict[str, Any]] = []
    for case in seen["cases"]:
        entry: dict[str, Any] = {
            "caseId": case["caseId"],
            "ordinal": case["ordinal"],
            "baseline": case["baseline"],
            "label": case["label"],
        }
        if design:
            entry["candidate"] = {
                "candidateId": case["candidateId"],
                "rank": case["rank"],
                "family": case["family"],
                "targetGradient": case["targetGradient"],
            }
            # a candidate is evaluated at every factor 1 — the procedure says so
            entry["factors"] = dict.fromkeys(FACTOR_KEYS, 1.0)
            entry["stages"] = case["stages"]
            entry["provenance"] = case["provenance"]
        else:
            entry["factors"] = case["factors"]
        entry.update(
            execution=case["execution"],
            outcome=case["outcome"],
            error=case["error"],
            difference=case["difference"],
            workUnits=case["workUnits"],
            startedAt=case["startedAt"],
            finishedAt=case["finishedAt"],
            problem=case["problem"],
        )
        cases.append(entry)
    return {
        "exportFormat": EXPORT_FORMAT,
        "exportedAt": exported_at,
        "experiment": {
            "experimentId": run.experiment_id,
            "name": experiment_name,
            "kind": definition.kind,
            "scenarioId": run.scenario_id,
            "snapshotId": run.snapshot_id,
            "contentId": run.content_id,
        },
        "definition": definition.model_dump(mode="json", by_alias=True),
        "run": {
            "runId": run.run_id,
            "parentRunId": run.parent_run_id,
            "status": seen["status"],
            "reasonCode": seen["reasonCode"],
            "reason": seen["reason"],
            "createdAt": seen["createdAt"],
            "startedAt": seen["startedAt"],
            "finishedAt": seen["finishedAt"],
            "cancelRequestedAt": seen["cancelRequestedAt"],
            "counts": seen["counts"],
            "evaluations": seen["evaluations"],
            "budget": seen["budget"],
            "workUnits": seen["workUnits"],
            "baselineCaseId": seen["baselineCaseId"],
        },
        "contracts": seen["contracts"],
        "units": units.model_dump(mode="json", by_alias=True),
        "inputs": _capture_summary(capture),
        "cases": cases,
        "observation": {"readAt": exported_at, "warnings": seen["warnings"]},
    }


def _cell(value: object) -> str:
    """A value of the document as a cell. ``None`` is an empty cell; a number
    is its ``repr``; text is itself unless a spreadsheet would run it."""
    if value is None:
        return ""
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int | float):
        return repr(value)
    text = str(value)
    return "'" + text if text.startswith(_FORMULA_STARTS) else text


def export_rows(document: Mapping[str, Any]) -> list[list[str]]:
    """The document as rows: the header, then ONE row per case, in the order
    of the definition — the cases that were never run included."""
    experiment = document["experiment"]
    run = document["run"]
    contracts = document["contracts"]
    units = document["units"]
    definition = document["definition"]
    rows: list[list[str]] = [list(COLUMNS)]
    baseline_damaged = any(
        case["caseId"] == run["baselineCaseId"] and case["execution"] == "DAMAGED"
        for case in document["cases"]
    )
    for case in document["cases"]:
        outcome: Mapping[str, Any] = case["outcome"] or {}
        irr: Mapping[str, Any] = outcome.get("planningIrr") or {}
        error: Mapping[str, Any] = case["error"] or {}
        difference: Mapping[str, Any] = case["difference"] or {}
        if case["difference"] is None and case["outcome"] is not None:
            # numbers, and no difference beside them: the row says why (a file
            # has no place for the notes of the run; a missing number never
            # stands without its reason)
            difference = {
                "reason": (
                    "the stored result of the baseline is damaged; no difference is shown"
                    if baseline_damaged
                    else "no difference from the baseline is recorded for this case"
                )
            }
        candidate: Mapping[str, Any] = case.get("candidate") or {}
        provenance: Mapping[str, Any] = case.get("provenance") or {}
        values: dict[str, object] = {
            "exportFormat": document["exportFormat"],
            "experimentId": experiment["experimentId"],
            "runId": run["runId"],
            "parentRunId": run["parentRunId"],
            "scenarioId": experiment["scenarioId"],
            "snapshotId": experiment["snapshotId"],
            "contentId": experiment["contentId"],
            "kind": experiment["kind"],
            "runStatus": run["status"],
            "runReasonCode": run["reasonCode"],
            "caseId": case["caseId"],
            "ordinal": case["ordinal"],
            "baseline": case["baseline"],
            "baselineCaseId": run["baselineCaseId"],
            "label": case["label"],
            "candidateId": candidate.get("candidateId"),
            "candidateRank": candidate.get("rank"),
            "candidateFamily": candidate.get("family"),
            "candidateTargetGradient": candidate.get("targetGradient"),
            **{f"factor.{key}": case["factors"].get(key) for key in FACTOR_KEYS},
            "execution": case["execution"],
            "status": outcome.get("status"),
            "reason": outcome.get("reason"),
            "errorCode": error.get("code"),
            "errorStage": error.get("stage"),
            "problem": case["problem"],
            "planningNpv": outcome.get("planningNpv"),
            "undiscountedNetCashflow": outcome.get("undiscountedNetCashflow"),
            "currencyCode": units["currency"],
            "planningIrrStatus": irr.get("status"),
            "annualRate": irr.get("annualRate"),
            "irrReason": irr.get("reason"),
            "mineDurationDays": outcome.get("mineDurationDays"),
            "firstProductionDay": outcome.get("firstProductionDay"),
            "endDay": outcome.get("endDay"),
            "scheduleRebuilt": outcome.get("scheduleRebuilt"),
            "difference.basis": difference.get("basis"),
            "difference.planningNpv": difference.get("planningNpv"),
            "difference.undiscountedNetCashflow": difference.get("undiscountedNetCashflow"),
            "difference.mineDurationDays": difference.get("mineDurationDays"),
            "difference.firstProductionDay": difference.get("firstProductionDay"),
            "difference.endDay": difference.get("endDay"),
            "difference.planningIrrAnnualRate": difference.get("planningIrrAnnualRate"),
            "difference.reason": difference.get("reason"),
            "workUnits": case["workUnits"],
            "budgetUnit": run["budget"]["unit"],
            "timeUnit": units["time"],
            "irrUnit": units["irr"],
            "factorUnit": units["factor"],
            "storeFormat": contracts["storeFormat"],
            "evaluationContract": contracts["evaluationContract"],
            "engineSha": contracts["engineSha"],
            "designProcedure": definition.get("procedure"),
            "evaluationContentId": provenance.get("evaluationContentId"),
        }
        rows.append([_cell(values[column]) for column in COLUMNS])
    return rows


def export_csv(rows: Sequence[Sequence[str]]) -> str:
    """Rows as RFC 4180 text: a comma between cells, CRLF between rows, a
    cell that holds a comma, a quote or a line break in double quotes."""
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL).writerows(rows)
    return out.getvalue()
