"""Mining-method facts that belong to no scenario (acceptance A3).

``GET /mining/production-support`` is the mining-method registry's own table —
for every orebody type, which methods generate production geometry for it and
which design stages a missing one closes. The Setup controls read it to say,
when a preset or a method is CHOSEN, what the mine will be able to do; a
stored scenario's own verdict travels in the scene (``miningMethod``) and a
production request that is not supported answers
``PRODUCTION_UNSUPPORTED_FOR_OREBODY``. The three are one decision
(``mining/methods/support.py``). Read-only; nothing is stored.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter

from minegen.core.models import ApiModel
from minegen.mining.methods.support import BLOCKED_STAGES, production_support_table
from minegen.services.scenario_realizer import PRESET_OREBODY_TYPE

router = APIRouter(prefix="/mining", tags=["mining"])


class ProductionSupportRow(ApiModel):
    """One orebody type × mining method (``ProductionSupport.to_payload``)."""

    supported: bool
    code: Literal["SUPPORTED", "UNSUPPORTED_METHOD", "PRODUCTION_UNSUPPORTED_FOR_OREBODY"]
    orebody_type: str
    method: str
    method_name: str
    supported_orebody_types: list[str]
    #: the design stages this combination closes (empty when supported)
    blocked_stages: list[str]
    #: the refusal in one English sentence (empty when supported)
    message: str


class ProductionSupportTable(ApiModel):
    #: the stages an unsupported production closes, for every such row
    blocked_stages: list[str]
    #: the orebody type each scenario preset realizes (``scenario_realizer``)
    preset_orebody_types: dict[str, str]
    rows: list[ProductionSupportRow]


@router.get(
    "/production-support",
    response_model=ProductionSupportTable,
    response_model_by_alias=True,
)
def production_support() -> ProductionSupportTable:
    """Every orebody type × every registered mining method, in enum order."""
    return ProductionSupportTable(
        blocked_stages=list(BLOCKED_STAGES),
        preset_orebody_types={p.value: t.value for p, t in PRESET_OREBODY_TYPE.items()},
        rows=[
            ProductionSupportRow.model_validate(s.to_payload()) for s in production_support_table()
        ],
    )
