"""E1 (rule 232) — the ``PANEL_LIFT_V2`` fill-cycle plan of a Cut & Fill
production artifact.

A *cut* of the production model is a strike-wise slice of one lift of one
panel and owns exactly one backfill record. Under the retained
``PER_CUT_V1`` cycle (rule 196) every cut is its own preparation / fill /
cure operation, so the number of cuts the geometry happens to be partitioned
into decides how often the panel is prepared and how long it waits.
``PANEL_LIFT_V2`` separates the two: the cuts of ONE panel × ONE lift form
one FILL CYCLE that is prepared once, stoped and mucked cut by cut, filled
together and cured once.

This module is the ONE definition of that grouping. ``build_fill_cycle_plan``
is a pure function of the persisted production document (the same raw
camelCase form every consumer reads) and the two declared cycle inputs;
production generation persists its result, and the schedule, the analysis,
the reader and MineExchange all re-derive it through the same function and
compare (READ ≠ TRUST) — nobody groups cuts by taking an id string apart.

Scope and honesty: a cycle is at most one lift of one panel (several lifts
are never merged); the snake order inside it is the existing mining order of
the production plan and says nothing about whether crews or equipment can
actually travel it, nor about egress during filling; ``maxCycleStrikeM`` is a
declared scenario assumption, never an unsupported span or a stability
criterion.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from minegen.mining.models import CutFillCycle, CutFillCyclePlan, LocalBounds

__all__ = [
    "FILL_CYCLE_TAG",
    "GEOMETRY_TOLERANCE_M",
    "PANEL_LIFT_V2",
    "FillCycle",
    "FillCyclePlan",
    "FillCyclePlanError",
    "build_fill_cycle_plan",
    "cure_task_id",
    "declared_fill_cycle_of",
    "fill_cycle_declaration_mismatch",
    "fill_cycle_id",
    "fill_cycle_plan_integrity",
    "fill_cycle_plan_of",
    "prep_task_id",
]

PANEL_LIFT_V2: Final = "PANEL_LIFT_V2"
FILL_CYCLE_TAG: Final = "CUT_AND_FILL fill cycles"
#: geometric agreement (metres) of the cycle checks — the SAME value as the
#: production-access station tolerance of ``cut_fill.STATION_TOLERANCE`` (the
#: existing geometry tolerance of the method; pinned equal by a test)
GEOMETRY_TOLERANCE_M: Final = 1e-6
#: agreement of a persisted cycle quantity with its re-derived value
QUANTITY_REL_TOLERANCE: Final = 1e-9
#: how many offending cycles a failure names before it summarizes the rest
_MAX_NAMED: Final = 5


class FillCyclePlanError(ValueError):
    """The cycle plan cannot be built from this production document. ``code``
    is the typed failure the production / schedule payload reports."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def fill_cycle_id(lower: str, upper: str, panel_index: int, lift_in_block: int) -> str:
    """Block (level pair) + panel + lift-in-block — never a cut count or a cut
    index, so the identity survives a re-partition of the same panel × lift."""
    return f"CYCLE:{lower}-{upper}:P{panel_index:02d}:LF{lift_in_block:02d}"


def prep_task_id(cycle_id: str) -> str:
    return f"TASK:PREP:{cycle_id}"


def cure_task_id(cycle_id: str) -> str:
    return f"TASK:CURE:{cycle_id}"


@dataclass(frozen=True)
class FillCycle:
    """One fill cycle (see ``mining.models.CutFillCycle``, its persisted form)."""

    id: str
    block_id: str
    panel_id: str
    panel_index: int
    lift_index: int
    lift_index_in_block: int
    lower_level_id: str
    upper_level_id: str
    access_development_id: str
    cemented: bool
    cut_ids: tuple[str, ...]
    backfill_ids: tuple[str, ...]
    u_min: float
    u_max: float
    v_min: float
    v_max: float
    w_min: float
    w_max: float
    down_dip_span: float
    vertical_height: float
    thickness: float
    geometric_volume_m3: float
    tonnes: float

    @property
    def strike_length(self) -> float:
        return self.u_max - self.u_min

    @property
    def prep_task_id(self) -> str:
        return prep_task_id(self.id)

    @property
    def cure_task_id(self) -> str:
        return cure_task_id(self.id)

    def to_model(self) -> CutFillCycle:
        return CutFillCycle(
            id=self.id,
            block_id=self.block_id,
            panel_id=self.panel_id,
            panel_index=self.panel_index,
            lift_index=self.lift_index,
            lift_index_in_block=self.lift_index_in_block,
            lower_level_id=self.lower_level_id,
            upper_level_id=self.upper_level_id,
            access_development_id=self.access_development_id,
            cemented=self.cemented,
            cut_ids=list(self.cut_ids),
            backfill_ids=list(self.backfill_ids),
            local_bounds=LocalBounds(
                u_min=self.u_min,
                u_max=self.u_max,
                v_min=self.v_min,
                v_max=self.v_max,
                w_min=self.w_min,
                w_max=self.w_max,
            ),
            strike_length=self.strike_length,
            down_dip_span=self.down_dip_span,
            vertical_height=self.vertical_height,
            thickness=self.thickness,
            geometric_volume_m3=self.geometric_volume_m3,
            tonnes=self.tonnes,
            prep_task_id=self.prep_task_id,
            cure_task_id=self.cure_task_id,
        )


@dataclass(frozen=True)
class FillCyclePlan:
    """The cycles of a production document, in start order (panel start
    order, then lifts bottom → top)."""

    preparation_days_per_cycle: float
    max_cycle_strike_m: float
    cycles: tuple[FillCycle, ...]

    mode: str = PANEL_LIFT_V2

    def cycle_of_cut(self) -> dict[str, FillCycle]:
        return {cid: cycle for cycle in self.cycles for cid in cycle.cut_ids}

    def to_model(self) -> CutFillCyclePlan:
        return CutFillCyclePlan(
            mode="PANEL_LIFT_V2",
            preparation_days_per_cycle=self.preparation_days_per_cycle,
            max_cycle_strike_m=self.max_cycle_strike_m,
            cycle_count=len(self.cycles),
            cemented_cycle_count=sum(1 for c in self.cycles if c.cemented),
            max_cuts_per_cycle=max((len(c.cut_ids) for c in self.cycles), default=0),
            max_cycle_strike_length=max((c.strike_length for c in self.cycles), default=0.0),
            max_cycle_volume_m3=max((c.geometric_volume_m3 for c in self.cycles), default=0.0),
            cycles=[c.to_model() for c in self.cycles],
        )


def _invalid(detail: str) -> FillCyclePlanError:
    return FillCyclePlanError("FILL_CYCLE_PLAN_INVALID", detail)


def _positive_finite(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise FillCyclePlanError(
            "FILL_CYCLE_CONFIG_INVALID", f"{name} must be a finite positive number, not {value!r}"
        )
    number = float(value)
    if not (math.isfinite(number) and number > 0.0):
        raise FillCyclePlanError(
            "FILL_CYCLE_CONFIG_INVALID", f"{name} must be a finite positive number, not {value!r}"
        )
    return number


def _bounds(cut: Mapping[str, Any]) -> tuple[float, float, float, float, float, float]:
    b = cut["localBounds"]
    values = (
        float(b["uMin"]),
        float(b["uMax"]),
        float(b["vMin"]),
        float(b["vMax"]),
        float(b["wMin"]),
        float(b["wMax"]),
    )
    if not all(math.isfinite(v) for v in values):
        raise _invalid(f"cut {cut['id']} has non-finite local bounds")
    return values


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= GEOMETRY_TOLERANCE_M


def build_fill_cycle_plan(
    production: Mapping[str, Any],
    *,
    preparation_days_per_cycle: Any,
    max_cycle_strike_m: Any,
) -> FillCyclePlan:
    """Group the cuts of a Cut & Fill production document into fill cycles.

    ``production`` is the raw camelCase ``stopes.json`` document of a SUCCESS
    CUT_AND_FILL artifact (its base integrity — ``cut_fill_integrity`` — is
    the caller's to establish; every relation read here is still guarded so a
    corrupted document is a typed error, never a traceback or an invented
    cycle). The grouping key is ``blockId + panelId + liftIndexInBlock`` —
    the global lift index alone would merge different panels.

    Per cycle: one production access, one fill class (all cemented or all
    plain), the same down-dip and thickness range on every cut, cuts
    contiguous along strike in the panel's snake order, exactly the panel's
    mined span (so a cycle never reaches into a rib pillar or another panel
    and never leaves a cut out), exactly one backfill per cut. Every (panel,
    lift) of a block must carry a cycle — an empty one is refused. A cycle
    longer than ``max_cycle_strike_m`` is the typed
    ``FILL_CYCLE_STRIKE_LIMIT_EXCEEDED`` failure with the panel, the lift, the
    actual and the declared value: nothing is split, raised or clamped."""
    prep_days = _positive_finite("preparationDaysPerCycle", preparation_days_per_cycle)
    strike_limit = _positive_finite("maxCycleStrikeM", max_cycle_strike_m)
    try:
        return _build(production, prep_days, strike_limit)
    except FillCyclePlanError:
        raise
    except (KeyError, TypeError, ValueError, IndexError) as err:
        raise _invalid(
            f"the production document cannot be read ({type(err).__name__}: {err})"
        ) from err


def _build(production: Mapping[str, Any], prep_days: float, strike_limit: float) -> FillCyclePlan:
    sequencing = production.get("sequencing")
    if not isinstance(sequencing, Mapping):
        raise _invalid("the production document carries no sequencing block")
    cuts: Sequence[Mapping[str, Any]] = production["cuts"]
    cut_by_id: dict[str, Mapping[str, Any]] = {}
    for cut in cuts:
        cid = str(cut["id"])
        if cid in cut_by_id:
            raise _invalid(f"duplicate cut id {cid}")
        cut_by_id[cid] = cut
    backfills_of: dict[str, list[Mapping[str, Any]]] = {}
    for fill in production["backfills"]:
        backfills_of.setdefault(str(fill["sourceCutId"]), []).append(fill)
    stray = sorted(set(backfills_of) - set(cut_by_id))[:3]
    if stray:
        raise _invalid(f"backfills reference unknown cuts {stray}")
    panel_by_id = {str(p["id"]): p for p in production["panels"]}
    block_by_id = {str(b["id"]): b for b in production["blocks"]}
    lift_by_key = {
        (str(lf["blockId"]), int(lf["liftIndexInBlock"])): lf for lf in production["lifts"]
    }
    pillars_of_block: dict[str, list[Mapping[str, Any]]] = {}
    for pillar in production["ribPillars"]:
        pillars_of_block.setdefault(str(pillar["blockId"]), []).append(pillar)
    order = [str(pid) for pid in sequencing["panelStartOrder"]]
    if sorted(order) != sorted(panel_by_id):
        raise _invalid("panelStartOrder is not a permutation of the panels")

    cycles: list[FillCycle] = []
    assigned: set[str] = set()
    over_limit: list[FillCycle] = []
    for pid in order:
        panel = panel_by_id[pid]
        bid = str(panel["blockId"])
        block = block_by_id.get(bid)
        if block is None:
            raise _invalid(f"panel {pid} references unknown block {bid}")
        lift_count = len(block["liftIndices"])
        panel_cut_ids = [str(cid) for cid in panel["cutIds"]]
        # runs of consecutive cuts sharing liftIndexInBlock, in the panel order
        runs: list[tuple[int, list[Mapping[str, Any]]]] = []
        for cid in panel_cut_ids:
            if cid not in cut_by_id:
                raise _invalid(f"panel {pid} lists unknown cut {cid}")
            cut = cut_by_id[cid]
            if cid in assigned:
                raise _invalid(f"cut {cid} belongs to two fill cycles")
            assigned.add(cid)
            if str(cut["panelId"]) != pid or str(cut["blockId"]) != bid:
                raise _invalid(
                    f"cut {cid} names panel {cut['panelId']} / block {cut['blockId']} but is "
                    f"listed by panel {pid} of block {bid}"
                )
            lift = int(cut["liftIndexInBlock"])
            if runs and runs[-1][0] == lift:
                runs[-1][1].append(cut)
            else:
                runs.append((lift, [cut]))
        seen_lifts = [lift for lift, _ in runs]
        if seen_lifts != list(range(lift_count)):
            missing = sorted(set(range(lift_count)) - set(seen_lifts))
            if missing:
                raise _invalid(
                    f"empty fill cycle: panel {pid} has no cut on lift(s) {missing} of block {bid}"
                )
            raise _invalid(
                f"panel {pid} does not mine its lifts bottom → top as whole cycles (lift order "
                f"{seen_lifts}, expected {list(range(lift_count))})"
            )
        for lift, members in runs:
            cycle = _cycle(panel, block, lift, members, backfills_of, lift_by_key, pillars_of_block)
            cycles.append(cycle)
            if cycle.strike_length > strike_limit + GEOMETRY_TOLERANCE_M:
                over_limit.append(cycle)
    unassigned = sorted(set(cut_by_id) - assigned)[:3]
    if unassigned:
        raise _invalid(f"cuts in no fill cycle {unassigned}")
    ids = [c.id for c in cycles]
    if len(set(ids)) != len(ids):
        raise _invalid("two fill cycles share one id")
    if over_limit:
        named = "; ".join(
            f"cycle {c.id} (panel {c.panel_id}, lift {c.lift_index_in_block} of block "
            f"{c.block_id}) opens {c.strike_length:.6f} m of strike "
            f"(thickness {c.thickness:.3f} m, vertical height {c.vertical_height:.3f} m, "
            f"volume {c.geometric_volume_m3:.3f} m³)"
            for c in over_limit[:_MAX_NAMED]
        )
        more = len(over_limit) - _MAX_NAMED
        raise FillCyclePlanError(
            "FILL_CYCLE_STRIKE_LIMIT_EXCEEDED",
            f"{len(over_limit)} of {len(cycles)} fill cycles exceed the declared "
            f"maxCycleStrikeM {strike_limit!r} m: {named}"
            + (f"; and {more} more" if more > 0 else "")
            + " — nothing is split, raised or returned to PER_CUT_V1 (maxCycleStrikeM is a "
            "declared scenario assumption, not a stability criterion)",
        )
    return FillCyclePlan(
        preparation_days_per_cycle=prep_days,
        max_cycle_strike_m=strike_limit,
        cycles=tuple(cycles),
    )


def _cycle(
    panel: Mapping[str, Any],
    block: Mapping[str, Any],
    lift: int,
    members: list[Mapping[str, Any]],
    backfills_of: Mapping[str, list[Mapping[str, Any]]],
    lift_by_key: Mapping[tuple[str, int], Mapping[str, Any]],
    pillars_of_block: Mapping[str, list[Mapping[str, Any]]],
) -> FillCycle:
    pid = str(panel["id"])
    bid = str(block["id"])
    lower = str(panel["lowerLevelId"])
    upper = str(panel["upperLevelId"])
    panel_index = int(panel["panelIndex"])
    cycle_id = fill_cycle_id(lower, upper, panel_index, lift)
    where = f"fill cycle {cycle_id}"
    if not members:
        raise _invalid(f"empty {where}")
    access = str(panel["accessDevelopmentId"])
    record = lift_by_key.get((bid, lift))
    if record is None:
        raise _invalid(f"{where}: block {bid} has no lift record {lift}")
    listed = {str(x) for x in record["cutIds"]}
    lift_index = int(record["liftIndex"])
    fills: list[Mapping[str, Any]] = []
    bounds: list[tuple[float, float, float, float, float, float]] = []
    for position, cut in enumerate(members):
        cid = str(cut["id"])
        if str(cut["accessDevelopmentId"]) != access:
            raise _invalid(
                f"{where}: cut {cid} is mined from {cut['accessDevelopmentId']} but the panel's "
                f"production access is {access} (one access per cycle)"
            )
        if cid not in listed:
            raise _invalid(f"{where}: cut {cid} is not a cut of lift record {lift} of block {bid}")
        if int(cut["liftIndex"]) != lift_index or int(cut["panelIndex"]) != panel_index:
            raise _invalid(
                f"{where}: cut {cid} carries liftIndex {cut['liftIndex']} / panelIndex "
                f"{cut['panelIndex']}, the cycle is lift {lift_index} of panel {panel_index}"
            )
        if int(cut["cutIndex"]) != position:
            raise _invalid(
                f"{where}: cut {cid} has cutIndex {cut['cutIndex']} at mining position "
                f"{position} (the panel order is not the snake order of the lift)"
            )
        own = backfills_of.get(cid, [])
        if len(own) != 1:
            raise _invalid(
                f"{where}: cut {cid} has {len(own)} backfill records (exactly one is required)"
            )
        fills.append(own[0])
        bounds.append(_bounds(cut))
    classes = {bool(f["cemented"]) for f in fills}
    if len(classes) != 1:
        raise _invalid(
            f"{where}: mixed fill class — cemented and plain backfills in one cycle "
            f"({sorted(str(f['id']) for f in fills if bool(f['cemented']))[:3]} are cemented)"
        )
    u_min, u_max, v_min, v_max, w_min, w_max = bounds[0]
    for cut, (_u0, _u1, v0, v1, w0, w1) in zip(members[1:], bounds[1:], strict=True):
        if not (_same(v0, v_min) and _same(v1, v_max)):
            raise _invalid(
                f"{where}: cut {cut['id']} spans v {v0!r} … {v1!r}, the cycle spans "
                f"{v_min!r} … {v_max!r} (one lift per cycle)"
            )
        if not (_same(w0, w_min) and _same(w1, w_max)):
            raise _invalid(
                f"{where}: cut {cut['id']} spans w {w0!r} … {w1!r}, the cycle spans "
                f"{w_min!r} … {w_max!r}"
            )
    # snake order: even lifts-in-block run −u → +u, odd ones +u → −u (rule 195)
    ascending = lift % 2 == 0
    for index in range(1, len(members)):
        prev, here = bounds[index - 1], bounds[index]
        seam = (here[0] - prev[1]) if ascending else (prev[0] - here[1])
        if seam > GEOMETRY_TOLERANCE_M:
            raise _invalid(
                f"{where}: gap of {seam:.6f} m along strike between cuts "
                f"{members[index - 1]['id']} and {members[index]['id']} (a cycle is contiguous)"
            )
        if seam < -GEOMETRY_TOLERANCE_M:
            raise _invalid(
                f"{where}: cuts {members[index - 1]['id']} and {members[index]['id']} overlap "
                f"or are out of the snake order along strike ({-seam:.6f} m)"
            )
    u_min = min(b[0] for b in bounds)
    u_max = max(b[1] for b in bounds)
    for b, cut in zip(bounds, members, strict=True):
        if not b[1] - b[0] > GEOMETRY_TOLERANCE_M:
            raise _invalid(f"{where}: cut {cut['id']} has no strike length")
    p_min, p_max = float(panel["uMin"]), float(panel["uMax"])
    for pillar in pillars_of_block.get(bid, []):
        pb = pillar["localBounds"]
        if (min(u_max, float(pb["uMax"])) - max(u_min, float(pb["uMin"]))) > GEOMETRY_TOLERANCE_M:
            raise _invalid(
                f"{where}: crosses rib pillar {pillar['id']} (u {pb['uMin']!r} … {pb['uMax']!r})"
            )
    if u_min < p_min - GEOMETRY_TOLERANCE_M or u_max > p_max + GEOMETRY_TOLERANCE_M:
        raise _invalid(
            f"{where}: spans u {u_min!r} … {u_max!r}, outside the mined span {p_min!r} … "
            f"{p_max!r} of panel {pid} (a cycle never crosses a rib pillar or a panel boundary)"
        )
    if not (_same(u_min, p_min) and _same(u_max, p_max)):
        raise _invalid(
            f"{where}: spans u {u_min!r} … {u_max!r} but panel {pid} mines {p_min!r} … "
            f"{p_max!r} (a cut of the panel and lift is missing)"
        )
    first = members[0]
    return FillCycle(
        id=cycle_id,
        block_id=bid,
        panel_id=pid,
        panel_index=panel_index,
        lift_index=lift_index,
        lift_index_in_block=lift,
        lower_level_id=lower,
        upper_level_id=upper,
        access_development_id=access,
        cemented=classes.pop(),
        cut_ids=tuple(str(c["id"]) for c in members),
        backfill_ids=tuple(str(f["id"]) for f in fills),
        u_min=u_min,
        u_max=u_max,
        v_min=v_min,
        v_max=v_max,
        w_min=w_min,
        w_max=w_max,
        down_dip_span=float(first["downDipSpan"]),
        vertical_height=float(first["verticalHeight"]),
        thickness=float(first["thickness"]),
        geometric_volume_m3=float(math.fsum(float(c["geometricVolumeM3"]) for c in members)),
        tonnes=float(math.fsum(float(c["tonnes"]) for c in members)),
    )


def _close(a: Any, b: float) -> bool:
    return (
        isinstance(a, int | float)
        and not isinstance(a, bool)
        and math.isfinite(float(a))
        and math.isclose(float(a), b, rel_tol=QUANTITY_REL_TOLERANCE, abs_tol=GEOMETRY_TOLERANCE_M)
    )


def _differs(persisted: Any, derived: Any, path: str) -> str | None:
    """First disagreement between a persisted plan block and its re-derived
    form (identities exact, quantities within the declared tolerances)."""
    if isinstance(derived, dict):
        if not isinstance(persisted, dict) or set(persisted) != set(derived):
            got = sorted(persisted) if isinstance(persisted, dict) else type(persisted).__name__
            return f"{path} has keys {got}, expected {sorted(derived)}"
        for key, value in derived.items():
            found = _differs(persisted[key], value, f"{path}.{key}")
            if found is not None:
                return found
        return None
    if isinstance(derived, list):
        if not isinstance(persisted, list) or len(persisted) != len(derived):
            size = len(persisted) if isinstance(persisted, list) else type(persisted).__name__
            return f"{path} has {size} entries, expected {len(derived)}"
        for index, value in enumerate(derived):
            found = _differs(persisted[index], value, f"{path}[{index}]")
            if found is not None:
                return found
        return None
    if isinstance(derived, float):
        return None if _close(persisted, derived) else f"{path} is {persisted!r}, not {derived!r}"
    if type(persisted) is not type(derived) or persisted != derived:
        return f"{path} is {persisted!r}, not {derived!r}"
    return None


def fill_cycle_plan_integrity(production: Mapping[str, Any]) -> str | None:
    """READ ≠ TRUST for the persisted ``fillCyclePlan`` block: re-derive the
    plan from the document's own cuts under the block's own declared inputs
    and require the persisted block to BE that plan — its mode, inputs,
    counts, every cycle's identity, ordered membership, fill class, access,
    extent, quantities and PREP / CURE task ids. ``None`` when the document
    carries no block (PER_CUT_V1) or the block agrees; a failure reason
    otherwise. The base ``cut_fill_integrity`` must already hold."""
    block = production.get("fillCyclePlan")
    if block is None:
        return None
    if not isinstance(block, Mapping):
        return f"{FILL_CYCLE_TAG}: fillCyclePlan is not an object"
    if block.get("mode") != PANEL_LIFT_V2:
        return f"{FILL_CYCLE_TAG}: unknown fill cycle mode {block.get('mode')!r}"
    try:
        plan = build_fill_cycle_plan(
            production,
            preparation_days_per_cycle=block.get("preparationDaysPerCycle"),
            max_cycle_strike_m=block.get("maxCycleStrikeM"),
        )
    except FillCyclePlanError as err:
        return f"{FILL_CYCLE_TAG}: {err}"
    derived = plan.to_model().model_dump(mode="json", by_alias=True)
    found = _differs(dict(block), derived, "fillCyclePlan")
    if found is not None:
        return f"{FILL_CYCLE_TAG}: the persisted plan is not the plan of its own cuts — {found}"
    return None


def declared_fill_cycle_of(scenario_document: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The fill cycle a RAW ``scenario.json`` document declares: its
    ``mining.methodParameters.fillCycle`` block when the scenario's method is
    Cut & Fill, else ``None`` (PER_CUT_V1 is the absence of the block; under
    another method the persisted production is judged by the method check,
    never here). Raises ``FillCyclePlanError`` (``FILL_CYCLE_CONFIG_INVALID``)
    when the key is present but is not an object — a declaration that cannot
    be read is never taken for "none"."""
    mining = scenario_document.get("mining")
    if not isinstance(mining, Mapping) or mining.get("method") != "CUT_AND_FILL":
        return None
    parameters = mining.get("methodParameters")
    if not isinstance(parameters, Mapping):
        return None
    block = parameters.get("fillCycle")
    if block is None:
        return None
    if not isinstance(block, Mapping):
        raise FillCyclePlanError(
            "FILL_CYCLE_CONFIG_INVALID", f"the scenario's fillCycle is not an object ({block!r})"
        )
    return block


def _declaration(block: Mapping[str, Any]) -> tuple[Any, Any, Any]:
    """(mode, preparation days, strike limit) of a raw fill-cycle block; a
    number is compared as a float and a bool is never a number."""

    def number(value: Any) -> Any:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return value
        return float(value)

    return (
        block.get("mode"),
        number(block.get("preparationDaysPerCycle")),
        number(block.get("maxCycleStrikeM")),
    )


def fill_cycle_declaration_mismatch(
    declared: Mapping[str, Any] | None, production: Mapping[str, Any]
) -> str | None:
    """A scenario's DECLARED fill cycle (the raw camelCase ``fillCycle``
    block — mode and both inputs; ``None`` = PER_CUT_V1) against the plan a
    Cut & Fill production document PERSISTS (mode and both inputs, exactly).
    ``None`` when they agree — including the PER_CUT_V1 pair, which names a
    fill cycle on neither side. A declaration without a result, a result
    without a declaration, or two different declarations is the SAME refusal
    wherever a production artifact is generated from, re-read, analysed or
    exported (PR #65 review B1): a PANEL_LIFT_V2 scenario is never served a
    per-cut result, and a per-cut scenario never a PANEL_LIFT_V2 one."""
    block = production.get("fillCyclePlan")
    if declared is None and block is None:
        return None
    if declared is None:
        return (
            "FILL_CYCLE_CONFIG_MISMATCH: the production artifact carries a PANEL_LIFT_V2 "
            "fill-cycle plan but the scenario declares none (PER_CUT_V1) — regenerate the "
            "production"
        )
    if block is None:
        return (
            "FILL_CYCLE_RESULT_MISSING: the scenario declares the PANEL_LIFT_V2 fill cycle but "
            "the production artifact carries no fill-cycle plan — regenerate the production; "
            "the schedule never falls back to PER_CUT_V1"
        )
    if not isinstance(block, Mapping):
        return f"{FILL_CYCLE_TAG}: fillCyclePlan is not an object"
    persisted, wanted = _declaration(block), _declaration(declared)
    if persisted != wanted:
        return (
            f"FILL_CYCLE_CONFIG_MISMATCH: the scenario declares fillCycle {wanted!r} but the "
            f"production artifact was generated under {persisted!r} — regenerate the production"
        )
    return None


def fill_cycle_plan_of(production: Mapping[str, Any]) -> FillCyclePlan | None:
    """The verified plan of a production document that declares one (the
    document's base integrity and ``fill_cycle_plan_integrity`` must already
    hold); ``None`` for PER_CUT_V1."""
    block = production.get("fillCyclePlan")
    if block is None:
        return None
    return build_fill_cycle_plan(
        production,
        preparation_days_per_cycle=block["preparationDaysPerCycle"],
        max_cycle_strike_m=block["maxCycleStrikeM"],
    )
