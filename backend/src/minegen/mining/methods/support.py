"""Production support — orebody × mining method (acceptance A3).

ONE question, answered before anything is generated: does the scenario's
mining method generate production geometry for the scenario's orebody type?

The authority is the mining-method registry: every plan declares the orebody
types its ``generate_production`` builds geometry for
(``MiningMethodPlan.production_orebody_types``). Nothing here knows a method
or an orebody type by name, and nothing here is relaxed to make a combination
pass — a body without the analytic TABULAR frame has no production prisms
(rule 75), and no other method's geometry is substituted (rule 78 / 192).

What the verdict does NOT close: the mine layout, the level development, the
network, the capability graph and the excavation meshes are not restricted by
the orebody type for an implemented method. The verdict names the stages it
closes (``BLOCKED_STAGES``) and nothing else.

Why it exists. ``DesignService.generate_production`` used to reach the LEGACY
hard-buffer evaluator first, which refuses an implicit body (rule 135): a
WARPED_VEIN mine answered ``UNSUPPORTED_OREBODY_FOR_LEGACY_LAYOUT`` — the
refusal of another stage, with a text about the legacy decline layout and a
phase that has long shipped — while an ELLIPSOID mine, whose distance is
exact, got as far as the plan and persisted a FAILED production. Both now get
the same answer, for the stage that was asked, before any work.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final, Literal

from minegen.core.enums import MiningMethodType, OrebodyType
from minegen.mining.methods.registry import all_plans, plan_for

__all__ = [
    "BLOCKED_STAGES",
    "ProductionSupport",
    "ProductionSupportCode",
    "production_support",
    "production_support_table",
]

ProductionSupportCode = Literal[
    "SUPPORTED",
    #: the method is reserved: it has no production for any orebody (rule 78)
    "UNSUPPORTED_METHOD",
    #: the method is implemented, but not for this orebody type
    "PRODUCTION_UNSUPPORTED_FOR_OREBODY",
]

#: the design stages an unsupported production closes: production itself and
#: the schedule, which consumes the production artifact (rule 86)
BLOCKED_STAGES: Final[tuple[str, ...]] = ("PRODUCTION", "SCHEDULE")


@dataclass(frozen=True)
class ProductionSupport:
    """The verdict for one orebody type × mining method."""

    orebody_type: OrebodyType
    method: MiningMethodType
    method_name: str
    code: ProductionSupportCode
    #: the orebody types this method generates production for, in enum order
    supported_orebody_types: tuple[OrebodyType, ...]

    @property
    def supported(self) -> bool:
        return self.code == "SUPPORTED"

    @property
    def blocked_stages(self) -> tuple[str, ...]:
        return () if self.supported else BLOCKED_STAGES

    @property
    def message(self) -> str:
        """The refusal in one English sentence (empty when supported)."""
        if self.code == "SUPPORTED":
            return ""
        if self.code == "UNSUPPORTED_METHOD":
            return (
                f"{self.method_name} production is not implemented in this version: no "
                "production geometry is generated and nothing is substituted from another "
                "method"
            )
        kinds = ", ".join(t.value for t in self.supported_orebody_types)
        return (
            f"{self.method_name} production geometry is generated for {kinds} orebodies "
            f"only; this orebody is {self.orebody_type.value}. The mine layout, the level "
            "development, the network and the excavation meshes are not restricted by the "
            "orebody type — production and the schedule are"
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "supported": self.supported,
            "code": self.code,
            "orebodyType": self.orebody_type.value,
            "method": self.method.value,
            "methodName": self.method_name,
            "supportedOrebodyTypes": [t.value for t in self.supported_orebody_types],
            "blockedStages": list(self.blocked_stages),
            "message": self.message,
        }


def production_support(orebody_type: OrebodyType, method: MiningMethodType) -> ProductionSupport:
    """The registry's answer for one combination. Pure: it reads the plan's
    declaration and decides nothing of its own."""
    plan = plan_for(method)
    kind = OrebodyType(orebody_type)
    declared = tuple(t for t in OrebodyType if t in plan.production_orebody_types)
    code: ProductionSupportCode
    if plan.implementation_status != "IMPLEMENTED":
        code = "UNSUPPORTED_METHOD"
    elif kind in plan.production_orebody_types:
        code = "SUPPORTED"
    else:
        code = "PRODUCTION_UNSUPPORTED_FOR_OREBODY"
    return ProductionSupport(
        orebody_type=kind,
        method=plan.method,
        method_name=plan.display_name,
        code=code,
        supported_orebody_types=declared,
    )


def production_support_table() -> list[ProductionSupport]:
    """Every orebody type × every registered method, in enum order."""
    return [production_support(kind, method) for kind in OrebodyType for method in all_plans()]
