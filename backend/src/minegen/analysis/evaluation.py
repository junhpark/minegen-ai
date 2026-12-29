"""A2 (rule 236) — one captured input set, evaluated as often as needed, from
memory. THE PUBLIC EVALUATION ENTRY of the analysis.

    snapshot = AnalysisService.capture_evaluation(scenario_id)   # the service
    base = evaluate_case(snapshot, WhatIfFactors())              # this module
    d120 = evaluate_case(snapshot, WhatIfFactors(development_rate=1.2))
    grid = evaluate_sensitivity(snapshot)

Who owns what:

* the SERVICE captures — it reads the scenario document, the artifacts and
  the assumptions under the store's protocol, validates them and builds an
  :class:`EvaluationSnapshot`;
* THIS MODULE evaluates — from the snapshot and the factors alone. It imports
  no store, no artifact reader, no service and no API, opens no file and
  holds no global state (``tests/test_module_boundaries.py`` EV-01 holds the
  first half statically, ``tests/test_evaluation_snapshot.py`` the second on
  the running code). Whatever happens to the mine on disk after the capture —
  the assumptions replaced, the scenario regenerated, the directory gone — an
  evaluation of the snapshot answers what it answered before;
* the LIVE requests (``POST …/analysis/what-if``, ``GET …/analysis/sensitivity``)
  are the service again: capture → the same two functions → re-observe the
  files, 409 ``READ_SNAPSHOT_CHANGED`` when one moved. A snapshot knows
  nothing about that check: where a result came from and whether the mine is
  still what it was are two questions.

The calculation is not here. ``evaluate_case`` is
``sensitivity.evaluate_what_if`` and ``evaluate_sensitivity`` is
``sensitivity.build_sensitivity`` on the snapshot's inputs and its ONE
verified baseline; no formula is repeated.

What a snapshot guarantees:

* **Its record is the record of its data.** A provenance that does not
  describe the inputs it is handed with — another mine's, or this mine's at
  another revision — is refused when the snapshot is built
  (:class:`EvaluationProvenanceMismatchError`), by both construction paths,
  before anything is evaluated and without a file being read: the scenario id
  and revision, whether the world is generated, the revision of each analysis
  source, the CONTENT revision of the assumptions, the active ramp source and
  the file revision a LEGACY ramp carries, and which documents are there at
  all. What the inputs cannot tell (the revision of the assumption FILE, the
  world arrays, a file nothing was parsed from) is recorded and not guessed.
  That is also the way back from stored documents:
  ``EvaluationSnapshot(inputs, provenance)`` with what ``inputs()`` and
  ``provenance`` handed out is the same snapshot again.
* **It owns its data.** Built by the capture, it takes over objects that were
  parsed for it and that nobody else holds; built from objects a caller still
  holds (``EvaluationSnapshot(inputs, provenance)``), it takes a deep copy.
  It hands out nothing mutable of its own: ``provenance`` is immutable,
  ``sources`` is a new object each time, :meth:`EvaluationSnapshot.inputs` is
  a deep copy. An attribute cannot be assigned.
* **An evaluation shares nothing with another.** The factors are validated
  into a new object on entry — the caller's object is neither kept nor
  trusted — and every outcome is built fresh; changing a returned outcome, or
  the factors after the call, changes nothing that is evaluated later.
* **It is not 55 copies.** The grid's 54 cases and its base read the same
  inputs and the same verified baseline; only a case that changes a schedule
  rate builds anything of size (its own in-memory timeline), and that is
  dropped when the case is done.
"""

from __future__ import annotations

import copy
import hashlib
import json
import threading
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any, Final

from minegen.analysis.economics import canonical_json, config_revision
from minegen.analysis.models import AnalysisSources
from minegen.analysis.sensitivity import (
    DEFAULT_PERTURBATIONS_PCT,
    EvaluationBudget,
    EvaluationBudgetExceededError,
    SensitivityInputs,
    SensitivityPayload,
    VerifiedBase,
    WhatIfFactors,
    WhatIfOutcome,
    build_sensitivity,
    check_perturbations,
    evaluate_what_if,
    verified_base,
)
from minegen.core.artifacts import (
    LAYOUT_V2_SELECTED_ARTIFACT,
    LEGACY_RAMP_ARTIFACT,
    LEVEL_ACCESSES_ARTIFACT,
    LEVELS_ARTIFACT,
    NETWORK_ARTIFACT,
    SHAFTS_ARTIFACT,
    STOPES_ARTIFACT,
    TIMELINE_ARTIFACT,
)

#: the public evaluation contract (BE-05): what an experiment may import. The
#: three request / result types are re-exported so that a caller of the entry
#: needs no other module of the analysis.
__all__ = [
    "EVALUATION_CONTRACT",
    "EvaluationBudget",
    "EvaluationBudgetExceededError",
    "EvaluationProvenance",
    "EvaluationProvenanceMismatchError",
    "EvaluationSnapshot",
    "ObservedFile",
    "SensitivityPayload",
    "WhatIfFactors",
    "WhatIfOutcome",
    "evaluate_case",
    "evaluate_sensitivity",
]

#: The version of WHAT AN EVALUATION MEANS — which quantities an outcome
#: carries, their units, how a status is decided and what a factor multiplies.
#: A stored result names the contract it was computed under (Phase 24, rule
#: 237), so a number computed under one meaning is never read as a number of
#: another. It moves ONLY with such a change: a refactoring, a faster
#: evaluation or a new field elsewhere leaves it alone, and the commit of the
#: code is recorded separately by whoever stores a result.
EVALUATION_CONTRACT: Final = "evaluation-v1"


@dataclass(frozen=True)
class ObservedFile:
    """One file as the capture observed it: there or not, and its revision
    (the store's stat identity — it moves when the same bytes are written
    again)."""

    name: str
    present: bool
    revision: str | None


@dataclass(frozen=True)
class EvaluationProvenance:
    """Where a snapshot came from — a RECORD. Immutable, never read by an
    evaluation, and never compared with the MINE by this module: the service
    that captured decides whether the mine is still this. It IS compared with
    the inputs it is handed with, once, when the snapshot is built
    (``_provenance_mismatches``).

    Every file the capture observed is here, not only the five revisions a
    response shows (``AnalysisSources``): the scenario document, the world
    arrays and the world commit record, each derived file of the read set —
    present or absent — and the assumption document with BOTH its revisions,
    the content revision of the validated configuration and the revision of
    the file."""

    #: the id of the captured scenario DOCUMENT (the store keeps a scenario
    #: under its own id)
    scenario_id: str
    #: ``scenario.json`` — the revision of the bytes the document was parsed from
    scenario_revision: str
    arrays_revision: str | None
    world_record: ObservedFile
    #: every derived file of the read set, by name
    files: tuple[ObservedFile, ...]
    #: ``economics.json``: the file (``None`` = no file) …
    economics_file_revision: str | None
    #: … and the content of the validated configuration (``None`` = not configured)
    economics_revision: str | None
    world_generated: bool
    #: ``LEGACY`` / ``LAYOUT_V2`` — whose ramp the reschedule reads; ``None``
    #: without a generated world
    active_ramp_source: str | None

    def fingerprint(self) -> tuple[Any, ...]:
        """Everything above that can MOVE, as one comparable value: equal for
        two captures exactly when no observed file was created, removed or
        written in between."""
        return (
            self.scenario_revision,
            self.arrays_revision,
            (self.world_record.present, self.world_record.revision),
            tuple((f.name, f.present, f.revision) for f in self.files),
            self.economics_file_revision,
        )


class EvaluationProvenanceMismatchError(ValueError):
    """The provenance handed to a snapshot is not the record of the inputs
    handed with it — the data of one mine under the record of another, or of
    the same mine at another time. No snapshot is built. ``mismatches`` names
    each difference; nothing was read or computed to find them."""

    def __init__(self, mismatches: Sequence[str]) -> None:
        self.mismatches = tuple(mismatches)
        super().__init__(
            "the provenance is not the record of these inputs — " + "; ".join(self.mismatches)
        )


#: the file an active ramp source is read from (``services/effective_ramp``)
_RAMP_OWNER = {"LEGACY": LEGACY_RAMP_ARTIFACT, "LAYOUT_V2": LAYOUT_V2_SELECTED_ARTIFACT}


def _provenance_mismatches(inputs: SensitivityInputs, p: EvaluationProvenance) -> list[str]:
    """Everything BOTH sides state, compared — from memory, in a fixed order.

    The inputs state: the id of the scenario document and the revision it was
    bound at; whether the world is generated; each analysis source with the
    revision of the file it was read from; the assumptions, whose CONTENT
    revision is a function of the configuration itself; the ramp with its
    active source and, for a LEGACY ramp, the revision of the file the
    Effective Ramp contract stamped on it; and which of the owning-centerline
    documents are there at all.

    What the inputs do NOT state is not guessed: the world arrays and commit
    record, the revision of the assumption FILE (the same content written
    again is another file revision), the ramp-source switch and the
    catalogue, the revision of a document that carries none (levels, level
    accesses, shafts, a LAYOUT_V2 selection), and any file outside the read
    set. A capture records them; the service compares them with the mine."""
    a = inputs.analysis
    out: list[str] = []

    def differs(what: str, of_inputs: object, recorded: object) -> None:
        out.append(f"{what}: the inputs have {of_inputs!r}, the provenance records {recorded!r}")

    if a.scenario.id != p.scenario_id:
        differs("scenario id", a.scenario.id, p.scenario_id)
    if a.scenario_revision != p.scenario_revision:
        differs("scenario.json revision", a.scenario_revision, p.scenario_revision)
    if a.world_generated != p.world_generated:
        differs("world generated", a.world_generated, p.world_generated)

    content = None if a.economics is None else config_revision(a.economics)
    if a.economics_revision != content:
        out.append(
            f"economics: the inputs name content revision {a.economics_revision!r}, the "
            f"configuration they carry is {content!r}"
        )
    if p.economics_revision != content:
        differs("economics content revision", content, p.economics_revision)
    if (content is None) != (p.economics_file_revision is None):
        out.append(
            "economics.json: the inputs carry "
            + ("no assumptions" if content is None else "assumptions")
            + ", the provenance records "
            + ("no file" if p.economics_file_revision is None else "a file")
        )

    files = {f.name: f for f in p.files}

    def carried(name: str, what: str, *revision: object) -> None:
        """The inputs carry a document read from ``name`` — and, where they
        say so, the revision of the file it was read from."""
        record = files.get(name)
        if record is None or not record.present:
            how = "no observation of it" if record is None else "it as absent"
            out.append(f"{name}: the inputs carry {what}, the provenance records {how}")
        elif revision and record.revision != revision[0]:
            differs(f"{name} revision", revision[0], record.revision)

    def not_carried(name: str, what: str) -> None:
        """The capture would have read ``name``; the inputs carry nothing."""
        record = files.get(name)
        if record is not None and record.present:
            out.append(
                f"{name}: the provenance records it at {record.revision!r}, the inputs "
                f"carry no {what}"
            )

    for name, read, what in (
        (NETWORK_ARTIFACT, a.network, "network"),
        (STOPES_ARTIFACT, a.production, "production"),
        (TIMELINE_ARTIFACT, a.timeline, "timeline"),
    ):
        if read is not None:
            carried(name, f"the {what}", read.revision)
        elif a.world_generated:
            not_carried(name, what)

    ramp = inputs.ramp_payload
    source = p.active_ramp_source
    if ramp is not None and ramp.get("activeSource") != source:
        differs("active ramp source", ramp.get("activeSource"), source)
        source = None  # which file the ramp belongs to is not known either
    owner = _RAMP_OWNER.get(source or "")
    if owner is not None:
        if ramp is None:
            if a.world_generated:
                not_carried(owner, "ramp")
        elif source == "LEGACY":
            carried(owner, "a LEGACY ramp", ramp.get("sourceRevision"))
        else:
            carried(owner, "a LAYOUT_V2 ramp")
    for name, document, what, read_by_a_capture in (
        (LEVELS_ARTIFACT, inputs.levels_payload, "levels", a.world_generated),
        (
            LEVEL_ACCESSES_ARTIFACT,
            inputs.accesses_payload,
            "level accesses",
            a.world_generated and source == "LAYOUT_V2",
        ),
        (SHAFTS_ARTIFACT, inputs.shafts_payload, "shafts", a.world_generated),
    ):
        if document is not None:
            carried(name, f"the {what}")
        elif read_by_a_capture:
            not_carried(name, what)
    return out


def _canonical(value: Any) -> str:
    # ``allow_nan``: an identifier is total — it never raises on a document
    # the capture accepted (a non-finite literal is written as its token)
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=True
    )


def _model(model: Any) -> str:
    return _canonical(model.model_dump(mode="json", by_alias=True))


def _content_id(inputs: SensitivityInputs) -> str:
    """SHA-256 over the captured content, and over what is NOT there. Keys
    are sorted, so two documents that differ only in the order their keys
    were written are the same content; lists keep their order, so two task
    lists in another order are not. No file revision, no path, no time: the
    same bytes written again, or copied somewhere else, are the same content.

    One key is left out for that reason: the Effective Ramp contract stamps
    the ramp document with ``sourceRevision`` — for a LEGACY ramp the stat
    revision of the file it was read from (``services/effective_ramp``). It
    says where the document came from, the reschedule never reads it, and the
    provenance records the same revision."""
    a = inputs.analysis
    digest = hashlib.sha256()

    def put(label: str, text: str | None) -> None:
        body = b"" if text is None else text.encode("utf-8")
        marker = b"absent" if text is None else b"present"
        digest.update(f"{label}|".encode() + marker + f"|{len(body)}|".encode())
        digest.update(body)

    put("scenario", _model(a.scenario))
    put("worldGenerated", "true" if a.world_generated else "false")
    for label, read in (
        ("network", a.network),
        ("production", a.production),
        ("timeline", a.timeline),
    ):
        put(f"{label}.raw", None if read is None else _canonical(read.raw))
        put(f"{label}.model", None if read is None else _model(read.model))
    ramp = inputs.ramp_payload
    if ramp is not None:
        ramp = {key: value for key, value in ramp.items() if key != "sourceRevision"}
    for label, document in (
        ("ramp", ramp),
        ("levels", inputs.levels_payload),
        ("levelAccesses", inputs.accesses_payload),
        ("shafts", inputs.shafts_payload),
    ):
        put(label, None if document is None else _canonical(document))
    put("economics", None if a.economics is None else canonical_json(a.economics))
    return digest.hexdigest()


class EvaluationSnapshot:
    """The inputs of a what-if, fixed. See the module docstring for what it
    guarantees; build one with ``AnalysisService.capture_evaluation`` (from a
    mine) or ``EvaluationSnapshot(inputs, provenance)`` (from objects in
    memory, which are copied — the way a kept ``inputs()`` / ``provenance``
    pair becomes a snapshot again). Either way the provenance must be the
    record of those inputs: ``EvaluationProvenanceMismatchError`` otherwise."""

    __slots__ = ("_content", "_inputs", "_lock", "_provenance", "_verified")

    _inputs: SensitivityInputs
    _provenance: EvaluationProvenance
    _verified: VerifiedBase | None
    _content: str | None
    _lock: threading.Lock

    def __init__(self, inputs: SensitivityInputs, provenance: EvaluationProvenance) -> None:
        """A snapshot of a DEEP COPY of ``inputs``: nothing the caller still
        holds — no nested document, list or model — is shared with it."""
        self._take(copy.deepcopy(inputs), provenance)

    @classmethod
    def adopting(
        cls, inputs: SensitivityInputs, provenance: EvaluationProvenance
    ) -> EvaluationSnapshot:
        """For a CAPTURE only: takes ``inputs`` over without copying it.

        The caller hands over ownership: every object in ``inputs`` was built
        for this call (parsed from bytes the capture itself read) and the
        caller keeps no reference to any of them. Then there is nothing to
        cut, and a second parse or a copy of a whole mine per request would
        buy nothing. Anyone who cannot promise that uses the constructor."""
        snapshot = cls.__new__(cls)
        snapshot._take(inputs, provenance)
        return snapshot

    def _take(self, inputs: SensitivityInputs, provenance: EvaluationProvenance) -> None:
        # the record is immutable whatever sequence the caller built it with
        provenance = replace(provenance, files=tuple(provenance.files))
        # … and it is the record of THESE inputs, or there is no snapshot.
        # Both construction paths end here, on the objects the snapshot keeps.
        mismatches = _provenance_mismatches(inputs, provenance)
        if mismatches:
            raise EvaluationProvenanceMismatchError(mismatches)
        for name, value in (
            ("_inputs", inputs),
            ("_provenance", provenance),
            ("_verified", None),
            ("_content", None),
            ("_lock", threading.Lock()),
        ):
            object.__setattr__(self, name, value)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError(f"an EvaluationSnapshot is fixed: cannot set {name!r}")

    def __delattr__(self, name: str) -> None:
        raise AttributeError(f"an EvaluationSnapshot is fixed: cannot delete {name!r}")

    def __copy__(self) -> EvaluationSnapshot:
        return self

    def __deepcopy__(self, memo: dict[int, Any]) -> EvaluationSnapshot:
        return self

    def __reduce__(self) -> Any:
        raise TypeError(
            "an EvaluationSnapshot is not serialized: it lives in the process that captured "
            "it. To keep one, persist inputs() and provenance (and content_id()), and build "
            "a snapshot from validated documents again"
        )

    def __repr__(self) -> str:
        p = getattr(self, "_provenance", None)  # a refused one holds nothing
        if p is None:
            return "EvaluationSnapshot(<refused: nothing was taken>)"
        return f"EvaluationSnapshot(scenario_id={p.scenario_id!r}, scenario={p.scenario_revision})"

    # -- what may be read from outside ------------------------------------- #

    @property
    def provenance(self) -> EvaluationProvenance:
        return self._provenance

    @property
    def scenario_id(self) -> str:
        return self._provenance.scenario_id

    @property
    def sources(self) -> AnalysisSources:
        """The five revisions a response shows — a new object on every read."""
        a = self._inputs.analysis
        return AnalysisSources(
            scenario_revision=a.scenario_revision,
            network_revision=a.network.revision if a.network else None,
            production_revision=a.production.revision if a.production else None,
            timeline_revision=a.timeline.revision if a.timeline else None,
            economics_revision=a.economics_revision,
        )

    def inputs(self) -> SensitivityInputs:
        """The captured inputs as a deep copy the caller owns — to look at, to
        keep, to change; the snapshot is not affected by anything done to it."""
        return copy.deepcopy(self._inputs)

    def content_id(self) -> str:
        """What was captured, as one identifier (see ``_content_id``): equal
        for two snapshots whenever their captured content is equal, whatever
        file, time or place it was read from. Computed on FIRST use — the live
        requests never ask for it — and not part of any response."""
        if self._content is None:
            with self._lock:
                if self._content is None:
                    object.__setattr__(self, "_content", _content_id(self._inputs))
        assert self._content is not None
        return self._content

    def is_intact(self) -> bool:
        """Whether the data is still what ``content_id()`` identified when it
        was FIRST read: the identifier computed again from the data as it is
        NOW, compared. It says nothing about the time before that first read —
        read ``content_id()`` right after the capture to pin it. An evaluation
        never changes the data; this is how the tests hold that after every
        kind of evaluation."""
        return self.content_id() == _content_id(self._inputs)

    def verify(self) -> None:
        """Run the analysis's own consistency checks on the captured sources
        now (they otherwise run with the first evaluation). Raises what they
        raise; a capture calls this so that a snapshot that is handed out can
        be evaluated."""
        self._base()

    # -- for this module ---------------------------------------------------- #

    def _base(self) -> VerifiedBase:
        if self._verified is None:
            with self._lock:
                if self._verified is None:
                    # an error leaves nothing behind: the next call checks again
                    object.__setattr__(self, "_verified", verified_base(self._inputs))
        assert self._verified is not None
        return self._verified


def evaluate_case(
    snapshot: EvaluationSnapshot,
    factors: WhatIfFactors,
    *,
    budget: EvaluationBudget | None = None,
) -> WhatIfOutcome:
    """ONE case on the captured inputs: the base (every factor 1) or an
    override. Exactly what ``POST …/analysis/what-if`` answers for the same
    mine and factors (deltas ``null``): AVAILABLE, NOT_AVAILABLE for a source
    that is not there, FAILED when the in-memory reschedule fails — each with
    its reason and ``schedule_rebuilt``. Out-of-range factors raise the
    ``pydantic.ValidationError`` the request body would.

    ``budget`` (Phase 24): the most cashflow buckets this case may build its
    ledger with. A case that needs more raises
    :class:`EvaluationBudgetExceededError` before the ledger is allocated;
    one that is within it answers exactly what it answers without a budget.
    Absent — every caller before Phase 24, and both live routes — nothing is
    limited."""
    # the fields the caller set, validated again into an object of our own:
    # a value assigned after construction is checked here, and the outcome
    # records the same set of explicit fields the caller's object had
    own = WhatIfFactors.model_validate(factors.model_dump(exclude_unset=True))
    return evaluate_what_if(snapshot._inputs, own, snapshot._base(), budget)


def evaluate_sensitivity(
    snapshot: EvaluationSnapshot, perturbations_pct: Sequence[float] | None = None
) -> SensitivityPayload:
    """The grid on the captured inputs: the base and, when it is AVAILABLE,
    nine parameters × the perturbations in the given order (default −30 … +30,
    54 cases), every case through the same calculator as :func:`evaluate_case`
    and with its plain differences against the base. A perturbation of 0 or
    outside [−99, 900] is a ``ValueError``; nothing is de-duplicated here (the
    HTTP route does that before it calls)."""
    chosen = (
        tuple(float(p) for p in perturbations_pct)
        if perturbations_pct
        else DEFAULT_PERTURBATIONS_PCT
    )
    check_perturbations(chosen)
    return build_sensitivity(snapshot._inputs, chosen, snapshot._base())
