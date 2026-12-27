"""MineExchange bundle projection (pure): validated inputs → files + manifest
facts. Nothing here reads the file system, runs a search or persists.

Bundle tree (``mine_exchange/``)::

    manifest.json  README.txt
    terrain/     terrain_grid.csv  terrain.asc  terrain_surface.{stl,obj,glb}
    orebody/     orebody.json  orebody.{stl,obj,glb}
    geology/     faults.json  faults.dxf  faults.glb
    excavations/ entities.json  centerlines.csv  centerlines.dxf
                 solids/<entity>.stl  mine_multibody.stl  render/{tunnel,development}.glb
    topology/    network.json  nodes.csv  edges.csv
    semantics/   capability.json  mining_method.json
    production/  stopes.json  stopes/<entity>.{stl,obj,glb}      (1.1.0)
                 cut_fill.json  cut_fill/cuts/<entity>.{stl,obj,glb}          (1.2.0)
                 room_pillar.json  room_pillar/{benches,pillars}/<entity>.*  (1.2.0)
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray
from pydantic import ValidationError

from minegen.core.artifacts import (
    CAPABILITY_GRAPH_ARTIFACT,
    DEVELOPMENT_MESH_ARTIFACT,
    LEVELS_ARTIFACT,
    NETWORK_ARTIFACT,
    STOPES_ARTIFACT,
    TIMELINE_ARTIFACT,
    TUNNEL_MESH_ARTIFACT,
)
from minegen.core.models import CutFillParameters, RoomPillarParameters, Scenario
from minegen.exchange.errors import ExchangeExportError
from minegen.exchange.formats.asc import write_esri_ascii_grid
from minegen.exchange.formats.csv_table import write_csv
from minegen.exchange.formats.dxf import DxfDocument, DxfPolygon, DxfPolyline, write_dxf
from minegen.exchange.formats.glb import MINE_TO_GLTF_MATRIX, write_mesh_glb
from minegen.exchange.formats.json_document import dumps
from minegen.exchange.formats.obj import write_obj
from minegen.exchange.formats.stl import concatenate_stl_triangles, write_binary_stl
from minegen.exchange.geometry.centerlines import (
    RAMP_ENTITY_ID,
    AggregateEntity,
    CenterlineEntity,
    access_centerlines,
    drift_aggregates,
    geometry_ref_index,
    level_centerlines,
    ramp_aggregate,
    ramp_centerlines,
    shaft_aggregates,
    shaft_centerlines,
)
from minegen.exchange.geometry.excavation import (
    ExcavationSolid,
    ExcavationSweepError,
    development_solids,
    ramp_solid,
)
from minegen.exchange.geometry.faults import faults_document, project_faults
from minegen.exchange.geometry.orebody import OREBODY_ENTITY_ID, orebody_document, orebody_mesh
from minegen.exchange.geometry.qa import mesh_qa
from minegen.exchange.geometry.terrain import terrain_grid_rows, terrain_surface
from minegen.exchange.models import (
    COORDINATE_FRAME,
    FILL_CYCLE_EXTENSION,
    FILL_CYCLE_EXTENSION_VERSION,
    GLTF_FRAME,
    MINE_EXCHANGE_VERSION,
    ExchangeBackfill,
    ExchangeBench,
    ExchangeCapability,
    ExchangeCapabilityEdge,
    ExchangeCapabilityNode,
    ExchangeCut,
    ExchangeCutFillBlock,
    ExchangeCutFillLift,
    ExchangeCutFillMetrics,
    ExchangeCutFillPanel,
    ExchangeCutFillParameters,
    ExchangeCutFillRibPillar,
    ExchangeCutFillSequencing,
    ExchangeDevelopmentProgress,
    ExchangeEgressAdvisory,
    ExchangeEntity,
    ExchangeFillCycle,
    ExchangeFillCycleParameters,
    ExchangeFillCyclePlan,
    ExchangeFillCycleState,
    ExchangeMethodParameters,
    ExchangeMiningMethod,
    ExchangeMiningParameters,
    ExchangeNetwork,
    ExchangeNetworkEdge,
    ExchangeNetworkNode,
    ExchangeOmission,
    ExchangePillar,
    ExchangePlanBounds,
    ExchangeProductionCutFill,
    ExchangeProductionDevelopmentStatus,
    ExchangeProductionRoomPillar,
    ExchangeProductionState,
    ExchangeProductionStatus,
    ExchangeProductionStopes,
    ExchangeRequiredPath,
    ExchangeRoom,
    ExchangeRoomPillarMetrics,
    ExchangeRoomPillarParameters,
    ExchangeStateTransition,
    ExchangeStope,
    ExchangeStopeBounds,
    ExchangeStopesMetrics,
    ExchangeTargetReference,
    ExchangeTaskBasis,
    ExchangeTimeline,
    ExchangeTimelineMetrics,
    ExchangeTimelineTask,
    GeometryQa,
    GlbFrame,
    MultiBodyComponent,
    ProductionKind,
    SourceSnapshot,
)
from minegen.mining.methods.cut_fill import fill_cycle_mismatch
from minegen.mining.methods.fill_cycle_contract import verify_fill_cycle_timeline
from minegen.mining.methods.integrity import cut_fill_integrity
from minegen.mining.methods.registry import plan_for
from minegen.mining.models import (
    CutFillPayload,
    ProductionPayload,
    RoomPillarPayload,
    StopesPayload,
    parse_production_payload,
    production_payload_class,
)
from minegen.network.geometry_refs import (
    OWNING_ARTIFACTS_BY_EDGE_TYPE,
    GeometryRefError,
    resolve_owning_centerline,
)
from minegen.scheduling.models import TimelinePayload
from minegen.world.synthetic_world import SyntheticWorld

__all__ = [
    "ArtifactInput",
    "BundleFile",
    "BundleSpec",
    "ExchangeExportError",
    "ExchangeInputs",
    "build_exchange",
]

SURFACE_NODE_TYPES = frozenset({"PORTAL", "SHAFT_COLLAR"})
_MEDIA = {
    "csv": "text/csv",
    "asc": "text/plain",
    "stl": "model/stl",
    "obj": "model/obj",
    "glb": "model/gltf-binary",
    "dxf": "application/dxf",
    "json": "application/json",
}


__all__ = ["ExchangeExportError"]  # re-exported for the API layer


@dataclass(frozen=True)
class ArtifactInput:
    document: dict[str, Any]
    revision: str


@dataclass
class ExchangeInputs:
    scenario: Scenario
    world: SyntheticWorld
    scenario_revision: str
    arrays_revision: str
    active_source: Literal["LEGACY", "LAYOUT_V2"]
    #: the ACTIVE Effective Ramp payload (source-neutral contract) + its owner
    ramp: ArtifactInput | None = None
    ramp_artifact: str | None = None
    accesses: ArtifactInput | None = None
    levels: ArtifactInput | None = None
    shafts: ArtifactInput | None = None
    network: ArtifactInput | None = None
    capability: ArtifactInput | None = None
    #: 1.1.0: the Phase 09 stopes artifact (longhole production geometry)
    stopes: ArtifactInput | None = None
    #: 1.3.0: the MineTimeline artifact (operations / timeline semantics)
    timeline: ArtifactInput | None = None
    tunnel_report: ArtifactInput | None = None
    tunnel_glb: bytes | None = None
    development_report: ArtifactInput | None = None
    development_glb: bytes | None = None
    #: every observed artifact's file revision (provenance)
    artifact_revisions: dict[str, str] = field(default_factory=dict)


@dataclass
class BundleFile:
    path: str  # relative to the bundle root, forward slashes
    data: bytes
    semantic_type: str
    representation: str
    source_entity_ids: list[str]
    source_artifact: str | None
    source_revision: str | None
    derived: bool
    coordinate_frame: str = COORDINATE_FRAME
    geometry: GeometryQa | None = None
    glb: GlbFrame | None = None
    components: list[MultiBodyComponent] | None = None
    dxf_entities: list[dict[str, str]] | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def media_type(self) -> str:
        return _MEDIA[self.path.rsplit(".", 1)[-1]]


@dataclass
class BundleSpec:
    scenario_id: str
    scenario_name: str
    source_snapshot: SourceSnapshot
    files: list[BundleFile]
    entities: list[ExchangeEntity]
    omissions: list[ExchangeOmission]
    notes: list[str]
    #: every exported network edge that claims a geometry entity
    #: ``(edge id, geometryEntityId)`` — re-checked by ``preflight_bundle``
    network_geometry_refs: list[tuple[str, str]] = field(default_factory=list)
    #: ``manifest.extensions`` — E1: the ``cutFillFillCycles`` declaration of a
    #: PANEL_LIFT_V2 bundle; EMPTY for every other bundle
    extensions: dict[str, Any] = field(default_factory=dict)


def _glb_frame() -> GlbFrame:
    return GlbFrame(
        stored_vertex_frame=COORDINATE_FRAME,
        scene_frame=GLTF_FRAME,
        source_frame=COORDINATE_FRAME,
        transform_matrix=list(MINE_TO_GLTF_MATRIX),
    )


def _copied_glb_frame() -> GlbFrame:
    return GlbFrame(
        stored_vertex_frame=COORDINATE_FRAME,
        scene_frame=COORDINATE_FRAME,
        source_frame=COORDINATE_FRAME,
        transform_matrix=None,
    )


FILE_STEM_HASH_CHARS = 8


def entity_file_stem(entity_id: str) -> str:
    """Deterministic, COLLISION-RESISTANT and path-safe file stem of an
    entity id (PR #44 correction B4): a readable sanitized form (``:`` and
    every other unsafe character → ``_``) followed by the first 8 hex
    characters of the entity id's SHA-256, so the old sanitizer collisions
    (``a:b`` vs ``a_b``) no longer occur (``ramp_main_d0f3fde5``). A 32-bit
    hash prefix is not injective in the mathematical sense: FINAL path
    uniqueness is enforced by ``preflight_bundle`` (a duplicate path is a
    typed 409), never assumed from the stem. Stable across runs and
    platforms."""
    readable = re.sub(r"[^A-Za-z0-9_+\-.]", "_", entity_id).strip(".") or "entity"
    digest = hashlib.sha256(entity_id.encode("utf-8")).hexdigest()[:FILE_STEM_HASH_CHARS]
    return f"{readable}_{digest}"


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #


def build_exchange(inputs: ExchangeInputs) -> BundleSpec:
    files: list[BundleFile] = []
    entities: list[ExchangeEntity] = []
    omissions: list[ExchangeOmission] = []
    notes: list[str] = []

    # authority consistency FIRST (1.1.0): scenario method vs the method the
    # levels / stopes artifacts were produced for — a disagreement is a typed
    # refusal before any stope byte is projected
    check_method_authority(inputs)
    _terrain(inputs, files, entities)
    _orebody(inputs, files, entities)
    _faults(inputs, files, entities)
    centerlines = _excavations(inputs, files, entities, omissions)
    geometry_refs, node_ids, network_doc = _topology(inputs, centerlines, files, omissions)
    _capability(inputs, files, omissions)
    production = _production(inputs, centerlines, files, entities, omissions, node_ids)
    _mining_method(inputs, centerlines, production, files)
    _timeline(inputs, network_doc, production, centerlines, files, omissions)
    omissions.append(
        ExchangeOmission(
            group="FIELD_LATTICE",
            reason_code="NOT_IN_V1",
            detail=(
                "grade / rock-quality lattices are not exported in v1 (no block-model semantics)"
            ),
            source_artifact=None,
        )
    )
    notes.append(
        "Individual excavation solids are closed but overlap at junctions and are NOT "
        "boolean-unioned; "
        "mine_multibody.stl is a concatenation, never an engineering solid."
    )
    notes.append(
        "Dual-egress and required capability paths are design advisories, never statutory claims."
    )
    notes.append(
        "operations/timeline.json (1.3.0) is a projection of the MineTimeline artifact: a "
        "synthetic earliest-start planning baseline in days, never a production forecast; "
        "task targets reference exported network edge ids and production entity ids."
    )
    notes.append(
        "Stope solids (production/stopes/) are the authoritative planned prisms, one closed "
        "body each; vertically adjacent stopes share a boundary face and are never unioned; "
        "volumes, tonnes and grade proxies are planning quantities, never reserves."
    )
    notes.append(
        "Cut & Fill cuts (production/cut_fill/cuts/) and Room & Pillar benches / pillars "
        "(production/room_pillar/benches/, pillars/) are the authoritative planned prisms of "
        "the ACTIVE method, one closed body each, never unioned; backfills and rooms are "
        "semantic entities without geometry files; pillars are retained material, never a "
        "geotechnical design. Exactly one production kind is exported per scenario."
    )
    extensions = _fill_cycle_extension(inputs, files)
    if extensions:
        notes.append(
            f"Cut & Fill fill cycles ({FILL_CYCLE_EXTENSION} extension "
            f"{FILL_CYCLE_EXTENSION_VERSION}, mode PANEL_LIFT_V2): one lift of one panel is "
            "prepared once, its cuts are stoped and mucked one after another, filled together "
            "and cured once — 3 tasks per cut plus 2 per cycle. The cycle plan is in "
            "production/cut_fill.json (fillCyclePlan) and, when the timeline is exported, its "
            "PREP / CURE ownership and release days are in operations/timeline.json "
            "(fillCycles). A research scheduling scenario: maxCycleStrikeM is a declared "
            "assumption, never an unsupported span or a stability criterion."
        )
    spec = BundleSpec(
        scenario_id=inputs.scenario.id,
        scenario_name=inputs.scenario.name,
        source_snapshot=SourceSnapshot(
            scenario_revision=inputs.scenario_revision,
            arrays_revision=inputs.arrays_revision,
            active_ramp_source=inputs.active_source,
            artifact_revisions=dict(sorted(inputs.artifact_revisions.items())),
        ),
        files=files,
        entities=entities,
        omissions=omissions,
        notes=notes,
        network_geometry_refs=geometry_refs,
        extensions=extensions,
    )
    preflight_bundle(spec)
    return spec


def _fill_cycle_extension(inputs: ExchangeInputs, files: list[BundleFile]) -> dict[str, Any]:
    """E1 (rule 232) — the ``manifest.extensions`` declaration of a bundle
    that carries Cut & Fill PANEL_LIFT_V2 fill cycles; ``{}`` for every other
    bundle (which is then byte-for-byte the pre-E1 bundle). The declaration is
    read from the EXPORTED production document, never from the scenario
    alone: an extension is declared exactly when its fields are in the
    bundle."""
    document = inputs.stopes.document if inputs.stopes is not None else None
    plan = document.get("fillCyclePlan") if isinstance(document, dict) else None
    exported = {f.path for f in files}
    if not isinstance(plan, dict) or "production/cut_fill.json" not in exported:
        return {}
    carried = [
        "semantics/mining_method.json#/parameters/methodParameters/fillCycle",
        "production/cut_fill.json#/parameters/fillCycle",
        "production/cut_fill.json#/fillCyclePlan",
    ]
    timeline_exported = "operations/timeline.json" in exported
    if timeline_exported:
        carried += [
            "operations/timeline.json#/fillCycleMode",
            "operations/timeline.json#/fillCycles",
            "operations/timeline.json#/metrics/fillCycleCount",
        ]
    return {
        FILL_CYCLE_EXTENSION: {
            "extensionVersion": FILL_CYCLE_EXTENSION_VERSION,
            "mode": str(plan["mode"]),
            "preparationDaysPerCycle": float(plan["preparationDaysPerCycle"]),
            "maxCycleStrikeM": float(plan["maxCycleStrikeM"]),
            "cutCount": len(document["cuts"]) if isinstance(document, dict) else 0,
            "cycleCount": int(plan["cycleCount"]),
            "cementedCycleCount": int(plan["cementedCycleCount"]),
            "timelineExported": timeline_exported,
            "carriedBy": carried,
            "taskContract": (
                "production tasks = 3 per cut (STOPING, MUCKING, BACKFILL) + 2 per cycle "
                "(one STOPE_PREPARATION anchored on the cycle's first cut, one CURE_BACKFILL "
                "anchored on its last); releaseDay = the cycle's CURE_BACKFILL endDay"
            ),
            "absentMeans": "PER_CUT_V1 — every cut is its own preparation / fill / cure cycle",
        }
    }


#: files whose ``sourceEntityIds`` name MineNetwork node / edge ids (topology
#: identity), not exchange entities
_NON_ENTITY_SOURCE_TYPES = frozenset(
    {
        "MINE_NETWORK",
        "MINE_NETWORK_NODES",
        "MINE_NETWORK_EDGES",
        "CAPABILITY",
        "README",
        # 1.3.0: the timeline documents name task ids, not entities
        "MINE_TIMELINE",
        "MINE_TIMELINE_TASKS",
    }
)


def preflight_bundle(spec: BundleSpec) -> None:
    """Referential integrity BEFORE any byte is written (PR #44 correction
    B4): unique entity ids, unique safe bundle paths, every ``entities[].files``
    entry present, every non-null ``parentEntityId`` resolving to an entity,
    every excavation / geology file's ``sourceEntityIds`` resolving, and every
    exported network edge's ``geometryEntityId`` resolving. Any defect is a
    typed ``ExchangeExportError`` (409), never a partial bundle."""
    from minegen.exchange.bundle import BundlePathError, safe_relative_path

    entity_ids: set[str] = set()
    for e in spec.entities:
        if e.entity_id in entity_ids:
            raise ExchangeExportError(f"duplicate entity id {e.entity_id!r}")
        entity_ids.add(e.entity_id)
    paths: set[str] = set()
    for f in spec.files:
        norm = safe_relative_path(f.path)  # BundlePathError is a typed ExchangeExportError
        if norm in paths:
            raise BundlePathError(f"duplicate bundle path {f.path!r}")
        paths.add(norm)
        if f.semantic_type not in _NON_ENTITY_SOURCE_TYPES:
            for sid in f.source_entity_ids:
                if sid not in entity_ids:
                    raise ExchangeExportError(f"file {f.path!r} references unknown entity {sid!r}")
    for e in spec.entities:
        for path in e.files:
            if path not in paths:
                raise ExchangeExportError(
                    f"entity {e.entity_id!r} references missing file {path!r}"
                )
        if e.parent_entity_id is not None and e.parent_entity_id not in entity_ids:
            raise ExchangeExportError(
                f"entity {e.entity_id!r} names unknown parent {e.parent_entity_id!r}"
            )
    for edge_id, geometry_id in spec.network_geometry_refs:
        if geometry_id not in entity_ids:
            raise ExchangeExportError(
                f"network edge {edge_id!r} resolves to unexported geometry {geometry_id!r}"
            )


# --------------------------------------------------------------------------- #
# terrain
# --------------------------------------------------------------------------- #


def _terrain(
    inputs: ExchangeInputs, files: list[BundleFile], entities: list[ExchangeEntity]
) -> None:
    t = inputs.world.terrain
    eid = "terrain:surface"
    rows = terrain_grid_rows(t)
    files.append(
        BundleFile(
            "terrain/terrain_grid.csv",
            write_csv(("i", "j", "x", "y", "z"), rows).encode("utf-8"),
            "TERRAIN_GRID",
            "NODE_GRID",
            [eid],
            "arrays.npz",
            inputs.arrays_revision,
            False,
            notes=[
                "lossless node grid: z at (x0 + i·spacing, y0 + j·spacing); "
                "bilinear interpolation between nodes"
            ],
        )
    )
    files.append(
        BundleFile(
            "terrain/terrain.asc",
            write_esri_ascii_grid(t.x0, t.y0, t.spacing, t.z).encode("utf-8"),
            "TERRAIN_GRID",
            "ESRI_ASCII_GRID",
            [eid],
            "arrays.npz",
            inputs.arrays_revision,
            False,
            notes=[
                "ESRI ASCII grid, node-centred (xllcenter / yllcenter); "
                "first row = north-most nodes"
            ],
        )
    )
    positions, triangles = terrain_surface(t)
    qa = mesh_qa(positions, triangles)
    geometry = GeometryQa(
        closed=False,
        watertight=False,
        manifold=qa.manifold,
        unioned=None,
        triangle_count=int(triangles.shape[0]),
        vertex_count=int(positions.shape[0]),
    )
    surface_notes = [
        "derived planar TIN of the bilinear node grid (sourceModel = BILINEAR_NODE_GRID): "
        "two triangles per cell",
        "an OPEN surface — not a terrain solid",
    ]
    files.append(
        BundleFile(
            "terrain/terrain_surface.stl",
            write_binary_stl(positions, triangles, "MineExchange terrain_surface LOCAL_ENU_Z_UP m"),
            "TERRAIN_SURFACE",
            "SURFACE_MESH",
            [eid],
            "arrays.npz",
            inputs.arrays_revision,
            True,
            geometry=geometry,
            notes=surface_notes,
        )
    )
    files.append(
        BundleFile(
            "terrain/terrain_surface.obj",
            write_obj(positions, triangles, eid).encode("utf-8"),
            "TERRAIN_SURFACE",
            "SURFACE_MESH",
            [eid],
            "arrays.npz",
            inputs.arrays_revision,
            True,
            geometry=geometry,
            notes=surface_notes,
        )
    )
    files.append(
        BundleFile(
            "terrain/terrain_surface.glb",
            write_mesh_glb(
                positions,
                [("terrain", triangles, {"entityId": eid, "semanticType": "TERRAIN_SURFACE"})],
                name="terrain_surface",
                node_extras={"entityId": eid, "semanticType": "TERRAIN_SURFACE"},
            ),
            "TERRAIN_SURFACE",
            "SURFACE_MESH",
            [eid],
            "arrays.npz",
            inputs.arrays_revision,
            True,
            geometry=geometry,
            glb=_glb_frame(),
            notes=surface_notes,
        )
    )
    entities.append(
        ExchangeEntity(
            entity_id=eid,
            kind="TERRAIN",
            source_artifact="arrays.npz",
            source_id="terrain",
            files=[
                "terrain/terrain_grid.csv",
                "terrain/terrain.asc",
                "terrain/terrain_surface.stl",
                "terrain/terrain_surface.obj",
                "terrain/terrain_surface.glb",
            ],
        )
    )


# --------------------------------------------------------------------------- #
# orebody
# --------------------------------------------------------------------------- #


def _orebody(
    inputs: ExchangeInputs, files: list[BundleFile], entities: list[ExchangeEntity]
) -> None:
    body = inputs.world.orebody
    eid = OREBODY_ENTITY_ID
    files.append(
        BundleFile(
            "orebody/orebody.json",
            dumps(orebody_document(inputs.scenario, body)),
            "OREBODY_MODEL",
            "DOCUMENT",
            [eid],
            "scenario.json",
            inputs.scenario_revision,
            False,
            notes=["the solid model is the membership authority; the meshes are derived surfaces"],
        )
    )
    positions, triangles = orebody_mesh(body)
    qa = mesh_qa(positions, triangles)
    if not qa.closed_solid:
        raise ExchangeExportError(
            f"{eid}: the derived orebody mesh is not a closed solid ({'; '.join(qa.problems)})"
        )
    geometry = GeometryQa(
        closed=True,
        watertight=True,
        manifold=True,
        unioned=None,
        triangle_count=qa.triangle_count,
        vertex_count=qa.vertex_count,
        signed_volume_m3=qa.signed_volume,
    )
    note = [
        f"derived surface of the {body.to_dict()['type']} solid; "
        "QA: closed, watertight, manifold, outward"
    ]
    files.append(
        BundleFile(
            "orebody/orebody.stl",
            write_binary_stl(positions, triangles, "MineExchange orebody LOCAL_ENU_Z_UP m"),
            "OREBODY",
            "DERIVED_SURFACE_OF_SOLID",
            [eid],
            "scenario.json",
            inputs.scenario_revision,
            True,
            geometry=geometry,
            notes=note,
        )
    )
    files.append(
        BundleFile(
            "orebody/orebody.obj",
            write_obj(positions, triangles, eid).encode("utf-8"),
            "OREBODY",
            "DERIVED_SURFACE_OF_SOLID",
            [eid],
            "scenario.json",
            inputs.scenario_revision,
            True,
            geometry=geometry,
            notes=note,
        )
    )
    files.append(
        BundleFile(
            "orebody/orebody.glb",
            write_mesh_glb(
                positions,
                [("orebody", triangles, {"entityId": eid, "semanticType": "OREBODY"})],
                name="orebody",
                node_extras={"entityId": eid, "semanticType": "OREBODY"},
            ),
            "OREBODY",
            "DERIVED_SURFACE_OF_SOLID",
            [eid],
            "scenario.json",
            inputs.scenario_revision,
            True,
            geometry=geometry,
            glb=_glb_frame(),
            notes=note,
        )
    )
    entities.append(
        ExchangeEntity(
            entity_id=eid,
            kind="OREBODY",
            source_artifact="scenario.json",
            source_id="orebody",
            files=[
                "orebody/orebody.json",
                "orebody/orebody.stl",
                "orebody/orebody.obj",
                "orebody/orebody.glb",
            ],
        )
    )


# --------------------------------------------------------------------------- #
# faults
# --------------------------------------------------------------------------- #


def _faults(
    inputs: ExchangeInputs, files: list[BundleFile], entities: list[ExchangeEntity]
) -> None:
    faults = project_faults(inputs.world)
    ids = [f.entity_id for f in faults]
    files.append(
        BundleFile(
            "geology/faults.json",
            dumps(faults_document(faults)),
            "FAULT_MODEL",
            "DOCUMENT",
            ids,
            "scenario.json",
            inputs.scenario_revision,
            False,
        )
    )
    if not faults:
        # A scenario that declares no fault is a legitimate world (rule 27:
        # faults are scenario-declared): the empty fault MODEL is exported and
        # NO surface file is faked — a zero-vertex GLB is not a valid glTF and
        # an empty DXF carries no entity. Not an omission: the authority exists
        # and is exported (``faults: []``).
        files[-1].notes.append("no fault declared: no fault surface file (dxf / glb) is emitted")
        return
    doc = DxfDocument(
        polygons=[
            DxfPolygon(f.entity_id, "FAULT", f.polygon) for f in faults if f.polygon.shape[0] >= 3
        ]
    )
    text, mapping = write_dxf(doc)
    surface_qa = GeometryQa(closed=False, watertight=False, unioned=None)
    files.append(
        BundleFile(
            "geology/faults.dxf",
            text.encode("ascii"),
            "FAULT_SURFACE",
            "PLANAR_POLYGONS",
            ids,
            "scenario.json",
            inputs.scenario_revision,
            True,
            geometry=surface_qa,
            dxf_entities=mapping,
            notes=[
                "fault plane clipped to the field-lattice box, fan-triangulated into "
                "3DFACE entities; not a solid"
            ],
        )
    )
    positions: list[np.ndarray] = []
    prims: list[tuple[str, np.ndarray, dict[str, Any]]] = []
    offset = 0
    tri_total = 0
    for f in faults:
        n = int(f.polygon.shape[0])
        if n < 3:
            continue
        positions.append(f.polygon)
        fan = np.asarray(
            [[offset, offset + k, offset + k + 1] for k in range(1, n - 1)], dtype=np.int64
        )
        prims.append((f.entity_id, fan, {"entityId": f.entity_id, "semanticType": "FAULT_SURFACE"}))
        offset += n
        tri_total += int(fan.shape[0])
    pos = np.vstack(positions) if positions else np.zeros((0, 3))
    files.append(
        BundleFile(
            "geology/faults.glb",
            write_mesh_glb(
                pos, prims, name="faults", node_extras={"semanticType": "FAULT_SURFACE"}
            ),
            "FAULT_SURFACE",
            "PLANAR_POLYGONS",
            ids,
            "scenario.json",
            inputs.scenario_revision,
            True,
            geometry=GeometryQa(
                closed=False,
                watertight=False,
                unioned=None,
                triangle_count=tri_total,
                vertex_count=int(pos.shape[0]),
            ),
            glb=_glb_frame(),
        )
    )
    for f in faults:
        entities.append(
            ExchangeEntity(
                entity_id=f.entity_id,
                kind="FAULT",
                source_artifact="scenario.json",
                source_id=f"geology.faults[{ids.index(f.entity_id)}]",
                files=["geology/faults.json", "geology/faults.dxf", "geology/faults.glb"],
            )
        )


# --------------------------------------------------------------------------- #
# excavations
# --------------------------------------------------------------------------- #


def _source_not_success(
    group: Literal[
        "EXCAVATIONS",
        "SHAFTS",
        "CAPABILITY",
        "RENDER_GLB",
        "NETWORK",
        "STOPES",
        "CUT_FILL",
        "ROOM_PILLAR",
        "TIMELINE",
    ],
    artifact: str,
    doc: dict[str, Any],
) -> ExchangeOmission:
    """A PRESENT, VALID artifact whose status is not SUCCESS (S2 / B2): the
    group is omitted with the artifact's own status and failure reason."""
    reason = doc.get("failureReason")
    detail = f"{artifact} status is {doc.get('status')}"
    if reason:
        detail += f": {reason}"
    return ExchangeOmission(
        group=group, reason_code="SOURCE_NOT_SUCCESS", detail=detail, source_artifact=artifact
    )


def assemble_centerlines(
    inputs: ExchangeInputs, omissions: list[ExchangeOmission]
) -> tuple[list[CenterlineEntity], list[AggregateEntity]] | None:
    """The authoritative centerline entities of ONE snapshot (stable ids),
    assembled exactly as the bundle projects them — the Effective Ramp first,
    then every SUCCESS optional development source (level accesses, levels,
    shafts); a present non-SUCCESS source is an explicit omission (PR #44
    correction S2), never faked and never fatal. ``None`` when no usable
    Effective Ramp exists (its omission is recorded).

    This is the ONE assembly the exporter (``_excavations``) and the
    Phase 23C result binding (``ExchangeService.observe_edge_centerlines``)
    share, so a result resolves identities against the SAME centerline /
    entity ids the bundle carried."""
    ramp = inputs.ramp
    if ramp is None or inputs.ramp_artifact is None:
        omissions.append(
            ExchangeOmission(
                group="EXCAVATIONS",
                reason_code="ARTIFACT_ABSENT",
                detail=f"no {inputs.active_source} Effective Ramp artifact is persisted",
                source_artifact=None,
            )
        )
        return None
    ramp_doc = ramp.document
    if ramp_doc.get("status") == "FAILED" or not ramp_doc.get("segments"):
        omissions.append(
            ExchangeOmission(
                group="EXCAVATIONS",
                reason_code="SOURCE_NOT_SUCCESS",
                detail="the Effective Ramp artifact is FAILED / empty",
                source_artifact=inputs.ramp_artifact,
            )
        )
        return None
    scenario = inputs.scenario
    accesses = inputs.accesses.document if inputs.accesses is not None else None
    levels = inputs.levels.document if inputs.levels is not None else None
    shafts = inputs.shafts.document if inputs.shafts is not None else None

    # -- centerlines (authoritative polylines, stable ids) ------------------ #
    # A present but non-SUCCESS optional development source is an explicit
    # omission (PR #44 correction S2): recorded, never faked, never fatal.
    centerlines: list[CenterlineEntity] = ramp_centerlines(ramp_doc, inputs.ramp_artifact)
    aggregates: list[AggregateEntity] = [ramp_aggregate(ramp_doc, inputs.ramp_artifact)]
    if accesses is not None and accesses.get("status") == "SUCCESS":
        centerlines += access_centerlines(accesses)
    elif accesses is not None:
        omissions.append(_source_not_success("EXCAVATIONS", "level_accesses.json", accesses))
    if levels is not None and levels.get("status") == "SUCCESS":
        centerlines += level_centerlines(levels)
        aggregates += drift_aggregates(levels)
    elif levels is not None:
        omissions.append(_source_not_success("EXCAVATIONS", "levels.json", levels))
    if shafts is not None and shafts.get("status") == "SUCCESS":
        centerlines += shaft_centerlines(shafts)
        aggregates += shaft_aggregates(shafts)
    elif scenario.shafts.specs:
        # declared shafts without a (SUCCESS) shafts artifact: recorded, never faked
        omissions.append(
            ExchangeOmission(
                group="SHAFTS",
                reason_code="ARTIFACT_ABSENT" if shafts is None else "SOURCE_NOT_SUCCESS",
                detail=(
                    "shafts are declared in the scenario but shafts.json is not generated"
                    if shafts is None
                    else f"shafts.json status is {shafts.get('status')}"
                ),
                source_artifact="shafts.json",
            )
        )
    return centerlines, aggregates


def _excavations(
    inputs: ExchangeInputs,
    files: list[BundleFile],
    entities: list[ExchangeEntity],
    omissions: list[ExchangeOmission],
) -> list[CenterlineEntity]:
    assembled = assemble_centerlines(inputs, omissions)
    if assembled is None:
        return []
    centerlines, aggregates = assembled
    ramp = inputs.ramp
    assert ramp is not None and inputs.ramp_artifact is not None  # assemble_centerlines
    ramp_doc = ramp.document
    scenario = inputs.scenario
    accesses = inputs.accesses.document if inputs.accesses is not None else None
    levels = inputs.levels.document if inputs.levels is not None else None

    # -- closed solids through the SAME sweep helpers the builders use ------ #
    try:
        solids: list[ExcavationSolid] = [
            ramp_solid(
                ramp_doc, accesses, scenario.ramp, scenario.tunnel_profile, inputs.ramp_artifact
            )
        ]
        solids += development_solids(
            ramp_doc, accesses, levels, scenario.ramp, scenario.tunnel_profile
        )
    except ExcavationSweepError as err:
        raise ExchangeExportError(str(err)) from err
    for solid in solids:
        if not solid.qa.closed_solid:
            raise ExchangeExportError(
                f"{solid.entity_id}: closed-solid QA failed ({'; '.join(solid.qa.problems)})"
            )

    revision_of = {
        inputs.ramp_artifact: ramp.revision,
        **({"level_accesses.json": inputs.accesses.revision} if inputs.accesses else {}),
        **({"levels.json": inputs.levels.revision} if inputs.levels else {}),
        **({"shafts.json": inputs.shafts.revision} if inputs.shafts else {}),
    }
    solid_paths: dict[str, str] = {}
    parts: list[tuple[np.ndarray, np.ndarray]] = []
    components: list[MultiBodyComponent] = []
    first = 0
    for solid in solids:
        path = f"excavations/solids/{entity_file_stem(solid.entity_id)}.stl"
        solid_paths[solid.entity_id] = path
        files.append(
            BundleFile(
                path,
                write_binary_stl(
                    solid.positions,
                    solid.triangles,
                    f"MineExchange {solid.entity_id} LOCAL_ENU_Z_UP m",
                ),
                "EXCAVATION_SOLID",
                "CLOSED_LOGICAL_SWEEP",
                [solid.entity_id],
                solid.source_artifact,
                revision_of.get(solid.source_artifact),
                True,
                geometry=GeometryQa(
                    closed=True,
                    watertight=True,
                    manifold=True,
                    unioned=False,
                    overlapping_at_junctions=True,
                    triangle_count=solid.qa.triangle_count,
                    vertex_count=solid.qa.vertex_count,
                    signed_volume_m3=solid.qa.signed_volume,
                ),
                notes=[
                    "CAP-CAP closed logical sweep of the authoritative centerline with the "
                    "scenario profile (before typed junction apertures); overlaps "
                    "neighbouring solids at junctions; not a boolean union",
                    f"rings: {solid.ring_count}; members: {', '.join(solid.member_source_ids)}",
                ],
            )
        )
        parts.append((solid.positions, solid.triangles))
        components.append(
            MultiBodyComponent(
                entity_id=solid.entity_id,
                first_triangle=first,
                triangle_count=solid.qa.triangle_count,
            )
        )
        first += solid.qa.triangle_count
    mb_pos, mb_tri, _ranges = concatenate_stl_triangles(parts)
    files.append(
        BundleFile(
            "excavations/mine_multibody.stl",
            write_binary_stl(
                mb_pos, mb_tri, "MineExchange mine_multibody (concatenation) LOCAL_ENU_Z_UP m"
            ),
            "EXCAVATION_MULTI_BODY",
            "MULTI_BODY_CONCATENATION",
            [s.entity_id for s in solids],
            None,
            None,
            True,
            geometry=GeometryQa(
                closed=None,
                watertight=None,
                manifold=None,
                unioned=False,
                overlapping_at_junctions=True,
                closed_components=True,
                printability_guaranteed=False,
                engineering_solid_ready=False,
                triangle_count=int(mb_tri.shape[0]),
                vertex_count=int(mb_pos.shape[0]),
            ),
            components=components,
            notes=[
                "3D-printing CONVENIENCE representation: every component is closed, "
                "components overlap; printability is not guaranteed"
            ],
        )
    )

    # -- centerline tables -------------------------------------------------- #
    rows: list[tuple[Any, ...]] = []
    for c in centerlines:
        for k, (x, y, z) in enumerate(c.points.tolist()):
            rows.append((c.entity_id, c.kind, c.level_id, k, x, y, z))
    cl_ids = [c.entity_id for c in centerlines]
    cl_sources = sorted({c.source_artifact for c in centerlines})
    files.append(
        BundleFile(
            "excavations/centerlines.csv",
            write_csv(("entityId", "kind", "levelId", "sequence", "x", "y", "z"), rows).encode(
                "utf-8"
            ),
            "EXCAVATION_CENTERLINES",
            "POLYLINES",
            cl_ids,
            ",".join(cl_sources),
            None,
            False,
            notes=[
                "authoritative centerline points in their persisted order "
                "(never synthesized from a mesh)"
            ],
        )
    )
    layer_of = {
        "RAMP_SEGMENT": "RAMP",
        "LEVEL_ACCESS": "LEVEL_ACCESS",
        "DRIFT_PIECE": "DRIFT",
        "CROSSCUT": "CROSSCUT",
        "SHAFT_SEGMENT": "SHAFT",
        "SHAFT_STATION_ACCESS": "SHAFT",
    }
    text, mapping = write_dxf(
        DxfDocument(
            polylines=[DxfPolyline(c.entity_id, layer_of[c.kind], c.points) for c in centerlines]
        )
    )
    files.append(
        BundleFile(
            "excavations/centerlines.dxf",
            text.encode("ascii"),
            "EXCAVATION_CENTERLINES",
            "POLYLINES",
            cl_ids,
            ",".join(cl_sources),
            None,
            False,
            dxf_entities=mapping,
            notes=[
                "3-D POLYLINE per centerline entity; layer = kind; "
                "handle → entityId in this manifest entry"
            ],
        )
    )

    # -- entities ----------------------------------------------------------- #
    # aggregates first (ramp:main, drift:<level>, shaft:<id>): sourceId null,
    # members explicit (S1); a shaft aggregate claims no geometry file (B3)
    for agg in aggregates:
        agg_files = (
            [solid_paths[agg.entity_id], "excavations/mine_multibody.stl"]
            if agg.entity_id in solid_paths
            else []
        )
        entities.append(
            ExchangeEntity(
                entity_id=agg.entity_id,
                kind=agg.kind,
                level_id=agg.level_id,
                source_artifact=agg.source_artifact,
                source_id=agg.source_id,
                source_member_ids=list(agg.member_source_ids),
                files=agg_files,
            )
        )
    for c in centerlines:
        cl_files = ["excavations/centerlines.csv", "excavations/centerlines.dxf"]
        if c.entity_id in solid_paths:
            cl_files = [solid_paths[c.entity_id], *cl_files]
        entities.append(
            ExchangeEntity(
                entity_id=c.entity_id,
                kind=c.kind,
                level_id=c.level_id,
                source_artifact=c.source_artifact,
                source_id=c.source_id,
                parent_entity_id=c.parent_entity_id,
                files=cl_files,
            )
        )
    entity_doc = {
        "mineExchangeVersion": MINE_EXCHANGE_VERSION,
        "semanticType": "EXCAVATION_ENTITIES",
        "coordinateFrame": COORDINATE_FRAME,
        "activeRampSource": inputs.active_source,
        "rampOwningArtifact": inputs.ramp_artifact,
        "profile": {
            "shape": "HORSESHOE",
            "tunnelWidth": scenario.ramp.tunnel_width,
            "tunnelHeight": scenario.ramp.tunnel_height,
            "wallHeight": scenario.tunnel_profile.wall_height,
            "archSegmentsRamp": scenario.tunnel_profile.arch_segments,
            "archSegmentsDevelopment": max(2, scenario.tunnel_profile.arch_segments // 2),
        },
        "aggregates": [
            {
                "entityId": a.entity_id,
                "kind": a.kind,
                "levelId": a.level_id,
                "sourceArtifact": a.source_artifact,
                "sourceId": a.source_id,
                "sourceMemberIds": a.member_source_ids,
                "ownsGeometry": a.entity_id in solid_paths,
            }
            for a in aggregates
        ],
        "solids": [
            {
                "entityId": s.entity_id,
                "kind": s.kind,
                "levelId": s.level_id,
                "file": solid_paths[s.entity_id],
                "sourceArtifact": s.source_artifact,
                "sourceId": s.source_id,
                "sourceMemberIds": s.member_source_ids,
                "closed": True,
                "unioned": False,
                "overlappingAtJunctions": True,
                "triangleCount": s.qa.triangle_count,
                "signedVolumeM3": s.qa.signed_volume,
            }
            for s in solids
        ],
        "centerlines": [
            {
                "entityId": c.entity_id,
                "kind": c.kind,
                "levelId": c.level_id,
                "sourceArtifact": c.source_artifact,
                "sourceId": c.source_id,
                "parentEntityId": c.parent_entity_id,
                "pointCount": int(c.points.shape[0]),
            }
            for c in centerlines
        ],
    }
    files.append(
        BundleFile(
            "excavations/entities.json",
            dumps(entity_doc),
            "EXCAVATION_ENTITIES",
            "DOCUMENT",
            [RAMP_ENTITY_ID, *cl_ids],
            ",".join(cl_sources),
            None,
            False,
        )
    )

    # -- render GLBs: copied bytes, never rebuilt ---------------------------- #
    _render_glb(
        inputs.tunnel_report,
        inputs.tunnel_glb,
        TUNNEL_MESH_ARTIFACT,
        "excavations/render/tunnel.glb",
        [RAMP_ENTITY_ID],
        files,
        omissions,
    )
    dev_ids = [s.entity_id for s in solids if s.kind != "RAMP"]
    _render_glb(
        inputs.development_report,
        inputs.development_glb,
        DEVELOPMENT_MESH_ARTIFACT,
        "excavations/render/development.glb",
        dev_ids,
        files,
        omissions,
    )
    return centerlines


def _render_glb(
    report: ArtifactInput | None,
    glb: bytes | None,
    artifact: str,
    path: str,
    entity_ids: list[str],
    files: list[BundleFile],
    omissions: list[ExchangeOmission],
) -> None:
    if report is None or glb is None:
        omissions.append(
            ExchangeOmission(
                group="RENDER_GLB",
                reason_code="ARTIFACT_ABSENT",
                detail=f"{artifact} is not generated",
                source_artifact=artifact,
            )
        )
        return
    doc = report.document
    if doc.get("status") != "SUCCESS":
        omissions.append(_source_not_success("RENDER_GLB", artifact, doc))
        return
    apertures = junction_apertures_of(doc)
    aperture_note = {
        True: "typed junction apertures opened per the source junction report",
        False: "the source junction report confirms zero junction apertures",
        None: "the source report carries no junction information (apertures unknown)",
    }[apertures]
    files.append(
        BundleFile(
            path,
            glb,
            "EXCAVATION_RENDER_SURFACE",
            "RENDER_SURFACE",
            entity_ids,
            artifact,
            report.revision,
            True,
            geometry=GeometryQa(
                # the tunnel report states geometricallyClosed for its EMITTED render
                # mesh; the development report has no whole-file flag and its OPEN
                # endpoint policy (rule 166) makes the render surface not closed
                closed=bool(doc.get("geometricallyClosed"))
                if "geometricallyClosed" in doc
                else False,
                watertight=doc.get("watertight")
                if isinstance(doc.get("watertight"), bool)
                else None,
                manifold=doc.get("manifold") if isinstance(doc.get("manifold"), bool) else None,
                unioned=False,
                junction_apertures=apertures,
                triangle_count=int(doc["triangleCount"])
                if isinstance(doc.get("triangleCount"), int)
                else None,
            ),
            glb=_copied_glb_frame(),
            notes=[
                "source GLB bytes copied verbatim; stored vertices are canonical "
                "LOCAL_ENU_Z_UP with no root transform (the consumer applies the "
                "mine -> glTF rotation itself)",
                aperture_note,
            ],
        )
    )


def _aperture_counter(value: Any) -> int | None:
    """A non-negative integer aperture OUTCOME counter, else ``None``."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def junction_apertures_of(report: dict[str, Any]) -> bool | None:
    """Whether a production render mesh has typed junction apertures ACTUALLY
    opened, read from its AUTHORITATIVE junction report (PR #44 corrections
    B5 / B5-R1). Only aperture OUTCOMES decide: ``openedEndpointCount``,
    ``removedTriangles`` and each ``openings[].removedTriangles``. Any of
    them positive → ``True``; every present outcome counter confirmed zero →
    ``False``; no outcome counter at all → ``None``. ``junctions.count`` and
    the mere presence of ``openings[]`` are NOT evidence: production records
    an opening report for every junction it finds, opened or not (a junction
    whose cut removed no triangle has ``removedTriangles = 0``). Never
    assumed."""
    junctions = report.get("junctions")
    if not isinstance(junctions, dict):
        return None
    outcomes: list[int] = []
    for key in ("openedEndpointCount", "removedTriangles"):
        value = _aperture_counter(junctions.get(key))
        if value is not None:
            outcomes.append(value)
    openings = junctions.get("openings")
    if isinstance(openings, list):
        for opening in openings:
            if isinstance(opening, dict):
                value = _aperture_counter(opening.get("removedTriangles"))
                if value is not None:
                    outcomes.append(value)
    if not outcomes:
        return None
    return any(c > 0 for c in outcomes)


# --------------------------------------------------------------------------- #
# topology
# --------------------------------------------------------------------------- #


def _topology(
    inputs: ExchangeInputs,
    centerlines: list[CenterlineEntity],
    files: list[BundleFile],
    omissions: list[ExchangeOmission],
) -> tuple[list[tuple[str, str]], set[str] | None, ExchangeNetwork | None]:
    """→ (edge geometry refs, exported node ids, the exported topology DTO);
    node ids / DTO are ``None`` when no network is exported, so a partial
    export never rejects stopes for a reference it cannot check (directive
    §43); the DTO is the edge authority the 1.3 timeline projection binds to."""
    if inputs.network is None:
        omissions.append(
            ExchangeOmission(
                group="NETWORK",
                reason_code="ARTIFACT_ABSENT",
                detail="network.json is not generated",
                source_artifact=NETWORK_ARTIFACT,
            )
        )
        return [], None, None
    net = inputs.network.document
    if net.get("status") != "SUCCESS":
        omissions.append(_source_not_success("NETWORK", NETWORK_ARTIFACT, net))
        return [], None, None
    doc = project_network(
        net,
        inputs.network.revision,
        centerlines,
        ramp_doc=inputs.ramp.document if inputs.ramp is not None else None,
        ramp_artifact=inputs.ramp_artifact,
        accesses_doc=inputs.accesses.document if inputs.accesses is not None else None,
        levels_doc=inputs.levels.document if inputs.levels is not None else None,
        shafts_doc=inputs.shafts.document if inputs.shafts is not None else None,
    )
    nodes, edges = doc.nodes, doc.edges
    node_ids = [n.id for n in nodes]
    files.append(
        BundleFile(
            "topology/network.json",
            dumps(doc.model_dump(mode="json", by_alias=True)),
            "MINE_NETWORK",
            "DOCUMENT",
            node_ids,
            NETWORK_ARTIFACT,
            inputs.network.revision,
            False,
            notes=[
                "semantic authority of the topology; the CSVs are conveniences",
                "geometryEntityId is resolved through the canonical owning-centerline "
                "resolver and verified against the exported entities; only an edge "
                "type without an owning-centerline contract carries null "
                "(geometryContract = NONE)",
            ],
        )
    )
    files.append(
        BundleFile(
            "topology/nodes.csv",
            write_csv(
                ("id", "type", "x", "y", "z", "levelId", "surface"),
                [(n.id, n.type, *n.position, n.level_id, n.surface) for n in nodes],
            ).encode("utf-8"),
            "MINE_NETWORK_NODES",
            "TABLE",
            node_ids,
            NETWORK_ARTIFACT,
            inputs.network.revision,
            False,
        )
    )
    files.append(
        BundleFile(
            "topology/edges.csv",
            write_csv(
                (
                    "id",
                    "type",
                    "sourceNodeId",
                    "targetNodeId",
                    "geometryEntityId",
                    "geometryContract",
                    "length",
                    "orientation",
                ),
                [
                    (
                        e.id,
                        e.type,
                        e.source_node_id,
                        e.target_node_id,
                        e.geometry_entity_id,
                        e.geometry_contract,
                        e.length,
                        e.orientation,
                    )
                    for e in edges
                ],
            ).encode("utf-8"),
            "MINE_NETWORK_EDGES",
            "TABLE",
            [e.id for e in edges],
            NETWORK_ARTIFACT,
            inputs.network.revision,
            False,
        )
    )
    return (
        [(e.id, e.geometry_entity_id) for e in edges if e.geometry_entity_id is not None],
        set(node_ids),
        doc,
    )


def project_network(
    net: dict[str, Any],
    revision: str,
    centerlines: list[CenterlineEntity],
    *,
    ramp_doc: dict[str, Any] | None,
    ramp_artifact: str | None,
    accesses_doc: dict[str, Any] | None,
    levels_doc: dict[str, Any] | None,
    shafts_doc: dict[str, Any] | None,
) -> ExchangeNetwork:
    """MineNetwork → MineExchange topology DTO (PR #44 correction B1).

    Every physical edge's ``geometryRef`` goes through the canonical
    ``minegen.network.geometry_refs.resolve_owning_centerline`` WITH its edge
    type (owner artifact per type, non-negative integer index, range,
    centerline shape, finite coordinates) and the resolved owner must
    additionally (a) be the ACTIVE ramp artifact for RAMP edges and (b) be an
    exported centerline entity. Any failure is a typed
    ``ExchangeExportError`` — never a silent ``null``. RAISE, the ONE edge
    type with no owning-centerline contract (rule 184), is exported
    explicitly with ``geometryContract = NONE`` and ``geometryEntityId =
    null``; no geometry is invented for it. Any other type missing from the
    canonical ownership table is a typed failure (fail closed).
    """
    refs = geometry_ref_index(centerlines)
    nodes = [
        ExchangeNetworkNode(
            id=str(n["id"]),
            type=str(n["type"]),
            position=[float(v) for v in n["position"]],
            level_id=n.get("levelId"),
            surface=str(n["type"]) in SURFACE_NODE_TYPES,
        )
        for n in net["nodes"]
    ]
    edges: list[ExchangeNetworkEdge] = []
    for e in net["edges"]:
        edge_id = str(e["id"])
        edge_type = str(e["type"])
        geometry_id: str | None = None
        contract: Literal["OWNING_CENTERLINE", "NONE"] = "OWNING_CENTERLINE"
        if edge_type == "RAISE":
            # the ONE edge type with no owning-centerline contract (rule 184):
            # explicit, typed, and no polyline is invented for it
            contract = "NONE"
        elif edge_type not in OWNING_ARTIFACTS_BY_EDGE_TYPE:
            # a type the canonical ownership table does not know fails
            # CLOSED — never silently exported without geometry
            raise ExchangeExportError(
                f"network edge {edge_id!r} has unknown edge type {edge_type!r}: no "
                "owning-centerline contract is declared for it"
            )
        else:
            try:
                owner = resolve_owning_centerline(
                    e.get("geometryRef"),
                    edge_type=edge_type,
                    smoothed_payload=ramp_doc,
                    levels_payload=levels_doc,
                    accesses_payload=accesses_doc,
                    shafts_payload=shafts_doc,
                )
            except GeometryRefError as err:
                raise ExchangeExportError(f"network edge {edge_id!r} ({edge_type}): {err}") from err
            if edge_type == "RAMP" and owner.artifact != ramp_artifact:
                raise ExchangeExportError(
                    f"network edge {edge_id!r} (RAMP) is owned by {owner.artifact} but the "
                    f"active Effective Ramp artifact is {ramp_artifact}"
                )
            geometry_id = refs.get((owner.artifact, owner.segment_index))
            if geometry_id is None:
                raise ExchangeExportError(
                    f"network edge {edge_id!r} ({edge_type}) resolves to "
                    f"{owner.artifact}[{owner.segment_index}], which is not an exported "
                    "centerline entity"
                )
        edges.append(
            ExchangeNetworkEdge(
                id=edge_id,
                type=edge_type,
                source_node_id=str(e["fromNode"]),
                target_node_id=str(e["toNode"]),
                geometry_entity_id=geometry_id,
                geometry_contract=contract,
                length=float(e["length3d"]),
                orientation=str(e.get("orientation", "DEVELOPMENT")),
                cross_section=e.get("crossSection"),
            )
        )
    return ExchangeNetwork(
        mine_exchange_version=MINE_EXCHANGE_VERSION,
        source_artifact=NETWORK_ARTIFACT,
        source_revision=revision,
        nodes=nodes,
        edges=edges,
    )


# --------------------------------------------------------------------------- #
# operations / timeline (1.3.0, Phase 23B, rule 208)
# --------------------------------------------------------------------------- #

#: the external production entity id of each timeline production target kind
_PRODUCTION_ENTITY_ID_BY_TARGET_KIND: dict[str, Any] = {
    "STOPE": lambda sid: stope_entity_id(sid),
    "CUT": lambda cid: cut_entity_id(cid),
    "ROOM_EXTRACTION": lambda uid: bench_entity_id(uid),
}


def _timeline(
    inputs: ExchangeInputs,
    network: ExchangeNetwork | None,
    production: ProductionExport,
    centerlines: list[CenterlineEntity],
    files: list[BundleFile],
    omissions: list[ExchangeOmission],
) -> None:
    if inputs.timeline is None:
        omissions.append(
            ExchangeOmission(
                group="TIMELINE",
                reason_code="ARTIFACT_ABSENT",
                detail="timeline.json is not generated",
                source_artifact=TIMELINE_ARTIFACT,
            )
        )
        return
    tl = inputs.timeline.document
    if tl.get("status") != "SUCCESS":
        omissions.append(_source_not_success("TIMELINE", TIMELINE_ARTIFACT, tl))
        return
    _check_fill_cycle_timeline(inputs, tl)
    doc = project_timeline(
        tl,
        inputs.timeline.revision,
        network=network,
        production=production,
        centerlines=centerlines,
        ramp_doc=inputs.ramp.document if inputs.ramp is not None else None,
        accesses_doc=inputs.accesses.document if inputs.accesses is not None else None,
        levels_doc=inputs.levels.document if inputs.levels is not None else None,
        shafts_doc=inputs.shafts.document if inputs.shafts is not None else None,
    )
    files.append(
        BundleFile(
            "operations/timeline.json",
            dumps(doc.model_dump(mode="json", by_alias=True)),
            "MINE_TIMELINE",
            "DOCUMENT",
            [],
            TIMELINE_ARTIFACT,
            inputs.timeline.revision,
            False,
            notes=[
                "a PROJECTION of the MineTimeline artifact (never recomputed): synthetic "
                "earliest-start planning baseline, days from day 0, never a forecast",
                "task targetReference is the external identity (network edge id or "
                "production entity id); every reference resolves within this bundle",
            ],
        )
    )
    files.append(
        BundleFile(
            "operations/tasks.csv",
            write_csv(
                (
                    "taskId",
                    "taskType",
                    "targetKind",
                    "targetReferenceKind",
                    "targetReferenceId",
                    "startDay",
                    "endDay",
                    "durationDays",
                    "dependencies",
                    "basisQuantity",
                    "basisUnit",
                    "basisRate",
                    "rateUnit",
                ),
                [
                    (
                        t.task_id,
                        t.task_type,
                        t.target_kind,
                        t.target_reference.kind,
                        t.target_reference.id,
                        t.start_day,
                        t.end_day,
                        t.duration_days,
                        ";".join(t.dependencies),
                        t.basis.quantity,
                        t.basis.quantity_unit,
                        t.basis.rate,
                        t.basis.rate_unit,
                    )
                    for t in doc.tasks
                ],
            ).encode("utf-8"),
            "MINE_TIMELINE_TASKS",
            "TABLE",
            [],
            TIMELINE_ARTIFACT,
            inputs.timeline.revision,
            False,
            notes=[
                "convenience table of operations/timeline.json tasks; dependencies are ';'-joined"
            ],
        )
    )


def _check_fill_cycle_timeline(inputs: ExchangeInputs, tl: dict[str, Any]) -> None:
    """E1 (rule 232): a timeline is projected with Cut & Fill fill cycles
    only when it holds the fill-cycle contract against the production
    document of the same export (``fill_cycle_contract.
    verify_fill_cycle_timeline`` — task set, PREP / CURE ownership,
    precedence, bases at the scenario's rates, times, state boundaries,
    release days), and a PANEL_LIFT_V2 production is never exported beside a
    timeline that lost its cycles. Typed refusal, never a projection that
    drops them. A PER_CUT_V1 pair is not touched."""
    production = inputs.stopes.document if inputs.stopes is not None else None
    if not isinstance(production, dict) or production.get("method") != "CUT_AND_FILL":
        block = tl.get("production")
        if isinstance(block, dict) and block.get("fillCycles") is not None:
            raise ExchangeExportError(
                f"{TIMELINE_ARTIFACT} carries Cut & Fill fill cycles but no Cut & Fill "
                "production artifact is exported with it"
            )
        return
    failure = verify_fill_cycle_timeline(production, tl, schedule=inputs.scenario.schedule)
    if failure is not None:
        raise ExchangeExportError(f"{TIMELINE_ARTIFACT}: {failure}")


def project_timeline(
    tl: dict[str, Any],
    revision: str,
    *,
    network: ExchangeNetwork | None,
    production: ProductionExport,
    centerlines: list[CenterlineEntity],
    ramp_doc: dict[str, Any] | None,
    accesses_doc: dict[str, Any] | None,
    levels_doc: dict[str, Any] | None,
    shafts_doc: dict[str, Any] | None,
) -> ExchangeTimeline:
    """MineTimeline → MineExchange operations DTO (1.3.0, rule 208).

    The timeline is COPIED, never recomputed: tasks keep their ids, days,
    dependencies and basis; development progress keeps its chainage
    fractions, start node and direction; production states keep their
    transitions. Every reference is bound to THIS bundle and preflighted
    (typed ``ExchangeExportError``, never a dangling id): unique task ids,
    every dependency a task, every DEVELOPMENT target an exported network
    edge, every development's edge exported and its geometryRef resolving to
    that edge's exported centerline entity, its start node an end node of
    the edge, every production target / state an exported production entity
    of the active method, and never a retained pillar or a backfill record.
    """
    try:
        payload = TimelinePayload.model_validate(tl)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ExchangeExportError(
            f"{TIMELINE_ARTIFACT} does not match the MineTimeline contract: "
            f"{first['msg']} at {list(first['loc'])}"
        ) from exc
    if network is None:
        raise ExchangeExportError(
            f"{TIMELINE_ARTIFACT} is SUCCESS but no MineNetwork is exported; a timeline cannot "
            "be projected without the edges its development tasks act on"
        )
    edges = {e.id: e for e in network.edges}
    node_ids = {n.id for n in network.nodes}
    production_ids = set(production.entity_ids)
    refs = geometry_ref_index(centerlines)

    def production_entity(target_kind: str, target_id: str, where: str) -> str:
        fn = _PRODUCTION_ENTITY_ID_BY_TARGET_KIND.get(target_kind)
        if fn is None:
            raise ExchangeExportError(f"{where}: unknown production target kind {target_kind!r}")
        entity_id = str(fn(target_id))
        if entity_id not in production_ids:
            raise ExchangeExportError(
                f"{where}: production target {target_id!r} ({target_kind}) resolves to "
                f"{entity_id!r}, which is not an exported production entity of the active method"
            )
        return entity_id

    tasks: list[ExchangeTimelineTask] = []
    task_ids: set[str] = set()
    for t in payload.tasks:
        if t.id in task_ids:
            raise ExchangeExportError(f"{TIMELINE_ARTIFACT}: duplicate task id {t.id!r}")
        task_ids.add(t.id)
        if t.target_kind == "DEVELOPMENT":
            if t.target_id not in edges:
                raise ExchangeExportError(
                    f"{TIMELINE_ARTIFACT} task {t.id!r}: development target {t.target_id!r} is "
                    "not an exported network edge"
                )
            ref = ExchangeTargetReference(kind="NETWORK_EDGE", id=t.target_id)
        else:
            ref = ExchangeTargetReference(
                kind="ENTITY",
                id=production_entity(
                    str(t.target_kind), t.target_id, f"{TIMELINE_ARTIFACT} task {t.id!r}"
                ),
            )
        tasks.append(
            ExchangeTimelineTask(
                task_id=t.id,
                task_type=str(t.task_type.value),
                target_kind=str(t.target_kind),
                target_id=t.target_id,
                target_reference=ref,
                start_day=t.start_day,
                end_day=t.end_day,
                duration_days=t.duration_days,
                dependencies=list(t.dependencies),
                basis=ExchangeTaskBasis(
                    quantity=t.basis.quantity,
                    quantity_unit=t.basis.quantity_unit,
                    rate=t.basis.rate,
                    rate_unit=t.basis.rate_unit,
                ),
            )
        )
    for task in tasks:
        for dep in task.dependencies:
            if dep not in task_ids:
                raise ExchangeExportError(
                    f"{TIMELINE_ARTIFACT} task {task.task_id!r}: dependency {dep!r} is not a task"
                )

    developments: list[ExchangeDevelopmentProgress] = []
    seen_edges: set[str] = set()
    for d in payload.developments:
        where = f"{TIMELINE_ARTIFACT} development {d.edge_id!r}"
        edge = edges.get(d.edge_id)
        if edge is None:
            raise ExchangeExportError(f"{where}: not an exported network edge")
        if d.edge_id in seen_edges:
            raise ExchangeExportError(f"{where}: duplicate development entry")
        seen_edges.add(d.edge_id)
        if d.task_id not in task_ids:
            raise ExchangeExportError(f"{where}: task {d.task_id!r} is not a task")
        try:
            owner = resolve_owning_centerline(
                d.geometry_ref.model_dump(by_alias=True),
                edge_type=edge.type,
                smoothed_payload=ramp_doc,
                levels_payload=levels_doc,
                accesses_payload=accesses_doc,
                shafts_payload=shafts_doc,
            )
        except GeometryRefError as err:
            raise ExchangeExportError(f"{where}: {err}") from err
        geometry_id = refs.get((owner.artifact, owner.segment_index))
        if geometry_id is None or geometry_id != edge.geometry_entity_id:
            raise ExchangeExportError(
                f"{where}: geometryRef resolves to {geometry_id!r} but the exported edge owns "
                f"{edge.geometry_entity_id!r}"
            )
        if d.excavation_start_node not in (edge.source_node_id, edge.target_node_id):
            raise ExchangeExportError(
                f"{where}: excavationStartNode {d.excavation_start_node!r} is not an end node "
                f"of the edge ({edge.source_node_id!r} / {edge.target_node_id!r})"
            )
        if d.excavation_start_node not in node_ids:
            raise ExchangeExportError(
                f"{where}: excavationStartNode {d.excavation_start_node!r} is not an exported node"
            )
        developments.append(
            ExchangeDevelopmentProgress(
                edge_id=d.edge_id,
                edge_type=d.edge_type,
                geometry_entity_id=geometry_id,
                task_id=d.task_id,
                initial_state=str(d.initial_state.value),
                transitions=[
                    ExchangeStateTransition(day=x.day, state=str(x.state.value))
                    for x in d.transitions
                ],
                progress_start_day=d.progress_start_day,
                progress_end_day=d.progress_end_day,
                point_chainage_fractions=list(d.point_chainage_fractions),
                excavation_start_node=d.excavation_start_node,
                progress_direction=d.progress_direction,
            )
        )

    states: list[ExchangeProductionState] = []
    seen_states: set[str] = set()

    def add_state(kind: str, source_id: str, initial: str, transitions: Any, where: str) -> None:
        entity_id = production_entity(kind, source_id, where)
        if entity_id in seen_states:
            raise ExchangeExportError(f"{where}: duplicate production state for {entity_id!r}")
        seen_states.add(entity_id)
        states.append(
            ExchangeProductionState(
                entity_id=entity_id,
                source_id=source_id,
                target_kind=kind,
                initial_state=initial,
                transitions=[
                    ExchangeStateTransition(day=x.day, state=str(x.state.value))
                    for x in transitions
                ],
            )
        )

    for st in payload.stopes:
        add_state(
            "STOPE",
            st.stope_id,
            str(st.initial_state.value),
            st.transitions,
            f"{TIMELINE_ARTIFACT} stopes[{st.stope_id!r}]",
        )
    if payload.production is not None:
        for u in payload.production.units:
            add_state(
                str(payload.production.target_kind),
                u.unit_id,
                str(u.initial_state.value),
                u.transitions,
                f"{TIMELINE_ARTIFACT} production.units[{u.unit_id!r}]",
            )

    metrics = (
        ExchangeTimelineMetrics.model_validate(
            payload.metrics.model_dump(mode="json", by_alias=True)
        )
        if payload.metrics is not None
        else None
    )
    # E1 (rule 232): the cutFillFillCycles extension — copied, never
    # recomputed; every cut is an exported CUT entity, both owned tasks exist
    fill_cycles: list[ExchangeFillCycleState] | None = None
    block = payload.production
    if block is not None and block.fill_cycles is not None:
        fill_cycles = []
        for cycle in block.fill_cycles:
            where = f"{TIMELINE_ARTIFACT} fillCycles[{cycle.cycle_id!r}]"
            for task_id in (cycle.prep_task_id, cycle.cure_task_id):
                if task_id not in task_ids:
                    raise ExchangeExportError(f"{where}: task {task_id!r} is not a task")
            fill_cycles.append(
                ExchangeFillCycleState(
                    cycle_id=cycle.cycle_id,
                    block_id=cycle.block_id,
                    panel_id=cycle.panel_id,
                    lift_index_in_block=cycle.lift_index_in_block,
                    cemented=cycle.cemented,
                    cut_ids=list(cycle.cut_ids),
                    cut_entity_ids=[
                        production_entity(str(block.target_kind), cid, where)
                        for cid in cycle.cut_ids
                    ],
                    prep_task_id=cycle.prep_task_id,
                    cure_task_id=cycle.cure_task_id,
                    release_day=cycle.release_day,
                )
            )
    return ExchangeTimeline(
        mine_exchange_version=MINE_EXCHANGE_VERSION,
        source_artifact=TIMELINE_ARTIFACT,
        source_revision=revision,
        start_day=payload.start_day,
        end_day=payload.end_day,
        tasks=tasks,
        developments=developments,
        production_states=states,
        metrics=metrics,
        fill_cycle_mode=None if block is None else block.fill_cycle_mode,
        fill_cycles=fill_cycles,
    )


# --------------------------------------------------------------------------- #
# mining method + production (1.1.0, Phase 21A)
# --------------------------------------------------------------------------- #

STOPE_VERTEX_COUNT = 8
STOPE_TRIANGLE_COUNT = 12
#: the exporter's independent signed volume must agree with the artifact's
#: geometric volume (both exact for a prism; tolerance covers float noise)
STOPE_VOLUME_REL_TOLERANCE = 1e-6


def stope_entity_id(stope_id: str) -> str:
    """Deterministic, authoritative-id-based STOPE entity id (never an index)."""
    return f"stope:{stope_id}"


def check_method_authority(inputs: ExchangeInputs) -> None:
    """Fail closed on a disagreement between the mining-method authorities
    (directive §20): the scenario's requested method, the method
    ``levels.json`` declares its production development for, and the method
    ``stopes.json`` was generated for — including a SUCCESS stopes artifact
    for a method the registry does not implement (longhole geometry must
    never be exported under an unsupported method's name, §29)."""
    requested = inputs.scenario.mining.method
    plan = plan_for(requested)
    levels = inputs.levels.document if inputs.levels is not None else None
    pd = levels.get("productionDevelopment") if isinstance(levels, dict) else None
    if isinstance(pd, dict):
        if str(pd.get("method")) != requested.value:
            raise ExchangeExportError(
                f"mining-method authority mismatch: scenario requests {requested.value} but "
                f"{LEVELS_ARTIFACT} declares production development for {pd.get('method')!r}"
            )
        if str(pd.get("status")) != plan.implementation_status:
            raise ExchangeExportError(
                f"mining-method authority mismatch: {LEVELS_ARTIFACT} records production "
                f"development {pd.get('status')!r} but the registry implements "
                f"{requested.value} as {plan.implementation_status}"
            )
    if isinstance(levels, dict) and plan.implementation_status != "IMPLEMENTED":
        # PR #46 review B1: an unsupported method must never carry longhole
        # production geometry. The typed status alone is not evidence — the
        # developments themselves and every count that would betray a
        # station lattice are checked, and any trace fails the export closed.
        crosscuts = [
            str(d.get("id"))
            for d in levels.get("developments", [])
            if isinstance(d, dict) and str(d.get("kind")) == "CROSSCUT"
        ]
        if crosscuts:
            raise ExchangeExportError(
                f"{LEVELS_ARTIFACT} carries {len(crosscuts)} CROSSCUT development(s) "
                f"({crosscuts[0]}, …) although {requested.value} is {plan.implementation_status}"
                " — longhole production geometry is never exported under an unsupported method"
            )
        metrics = levels.get("metrics")
        if isinstance(metrics, dict):
            for key in ("crosscutCount", "stationsPerLevel"):
                if metrics.get(key) not in (None, 0):
                    raise ExchangeExportError(
                        f"{LEVELS_ARTIFACT} metrics.{key} = {metrics.get(key)!r} although "
                        f"{requested.value} is {plan.implementation_status}"
                    )
        for lvl in levels.get("levels", []):
            if isinstance(lvl, dict) and lvl.get("crosscutCount") not in (None, 0):
                raise ExchangeExportError(
                    f"{LEVELS_ARTIFACT} level {lvl.get('levelId')!r} reports "
                    f"crosscutCount = {lvl.get('crosscutCount')!r} although "
                    f"{requested.value} is {plan.implementation_status}"
                )
    stopes = inputs.stopes.document if inputs.stopes is not None else None
    if isinstance(stopes, dict):
        if str(stopes.get("method")) != requested.value:
            raise ExchangeExportError(
                f"mining-method authority mismatch: scenario requests {requested.value} but "
                f"{STOPES_ARTIFACT} was generated for {stopes.get('method')!r}"
            )
        if stopes.get("status") == "SUCCESS" and plan.implementation_status != "IMPLEMENTED":
            raise ExchangeExportError(
                f"{STOPES_ARTIFACT} is SUCCESS for {requested.value}, which the registry does "
                "not implement — stope geometry is never exported under an unsupported method"
            )
        # 1.2.0: the payload SHAPE must be the method's typed payload (a
        # Longhole-shaped document under a Cut & Fill scenario, or vice versa,
        # is a corrupted artifact, never re-interpreted)
        expected_cls = production_payload_class(requested)
        try:
            parsed = parse_production_payload(stopes)
        except (ValueError, TypeError) as err:
            raise ExchangeExportError(
                f"{STOPES_ARTIFACT} does not parse as the {requested.value} production payload: "
                f"{err}"
            ) from err
        if not isinstance(parsed, expected_cls):
            raise ExchangeExportError(
                f"{STOPES_ARTIFACT} carries a {type(parsed).__name__} although {requested.value} "
                f"persists a {expected_cls.__name__}"
            )


_STOPE_NOTES = (
    "authoritative planned stope prism (stopes.json geometry, canonical frame); "
    "shares a boundary face with its vertical neighbour; not unioned",
    "planning volume, never a reserve or resource",
)
_CUT_NOTES = (
    "authoritative planned Cut & Fill cut prism (active production artifact, canonical "
    "frame); shares boundary faces with its strike / lift neighbours; not unioned",
    "planning volume, never a reserve or resource; its 1:1 backfill references this solid",
)
_BENCH_NOTES = (
    "authoritative planned Room & Pillar extraction unit (HEADING / BENCH) prism; shares "
    "boundary faces with its room's other stages; not unioned",
    "planning volume, never a reserve or resource",
)
_PILLAR_NOTES = (
    "retained pillar prism (material left in place); planning geometry, never a "
    "geotechnical pillar design or certification; never scheduled",
)
_RIB_PILLAR_NOTES = (
    "retained Cut & Fill rib pillar prism between two panels of one block (material left "
    "in place); planning geometry, never a geotechnical pillar design or certification; "
    "never scheduled, never planned tonnes",
)

#: production omission group / semantics document per typed payload class
_PRODUCTION_KIND: dict[type, ProductionKind] = {
    StopesPayload: "STOPES",
    CutFillPayload: "CUT_FILL",
    RoomPillarPayload: "ROOM_PILLAR",
}


@dataclass(frozen=True)
class ProductionExport:
    """What the production projection exported: the kind (omission group),
    every production entity id in bundle order, the primary-unit count and
    the STOPE count (1.1.0 field, 0 for every non-Longhole method)."""

    kind: ProductionKind
    entity_ids: list[str]
    unit_count: int
    stope_count: int


def _stope_file(
    eid: str,
    revision: str | None,
    geometry: GeometryQa,
    path: str,
    data: bytes,
    glb: GlbFrame | None = None,
    semantic_type: str = "STOPE_SOLID",
    notes: tuple[str, ...] = _STOPE_NOTES,
) -> BundleFile:
    """One production-solid bundle file (STL / OBJ / GLB share every attribute)."""
    return BundleFile(
        path,
        data,
        semantic_type=semantic_type,
        representation="AUTHORITATIVE_CLOSED_MESH",
        source_entity_ids=[eid],
        source_artifact=STOPES_ARTIFACT,
        source_revision=revision,
        derived=False,
        geometry=geometry,
        glb=glb,
        notes=list(notes),
    )


def _flat_triples(eid: str, field: str, values: Any, dtype: type) -> NDArray[Any]:
    """A persisted flat coordinate / index list as an ``(n, 3)`` array. A
    list whose length is not a multiple of three, or that is not a flat
    numeric list, is a TYPED refusal — never NumPy's bare ``ValueError`` from
    ``reshape`` (rule 190: malformed artifacts answer 409, never 500)."""
    if not isinstance(values, list) or len(values) % 3 != 0:
        n = len(values) if isinstance(values, list) else type(values).__name__
        raise ExchangeExportError(
            f"{eid}: geometry.{field} must be a flat list of coordinate triples, got {n}"
        )
    try:
        arr: NDArray[Any] = np.asarray(values, dtype=dtype)
    except (TypeError, ValueError) as exc:
        raise ExchangeExportError(f"{eid}: geometry.{field} is not numeric ({exc})") from exc
    if arr.ndim != 1 or (dtype is np.float64 and not np.all(np.isfinite(arr))):
        raise ExchangeExportError(f"{eid}: geometry.{field} is not a finite flat list")
    return arr.reshape(-1, 3)


def _export_prism(
    eid: str,
    kind: str,
    source_id: str,
    id_key: str,
    rec: dict[str, Any],
    revision: str | None,
    directory: str,
    semantic_type: str,
    notes: tuple[str, ...],
    files: list[BundleFile],
) -> tuple[list[str], float]:
    """Export ONE authoritative 8-vertex / 12-triangle prism (STL / OBJ /
    GLB) from ``rec['geometry']`` verbatim, QA'd INDEPENDENTLY (closed solid,
    positive volume agreeing with ``rec['geometricVolumeM3']``). Returns the
    three file paths and the declared volume. A defect is a typed refusal."""
    geom = rec["geometry"]
    positions = _flat_triples(eid, "vertices", geom["vertices"], np.float64)
    triangles = _flat_triples(eid, "triangleIndices", geom["triangleIndices"], np.int64)
    if positions.shape[0] != STOPE_VERTEX_COUNT or triangles.shape[0] != STOPE_TRIANGLE_COUNT:
        raise ExchangeExportError(
            f"{eid}: {kind.lower()} prism must carry {STOPE_VERTEX_COUNT} vertices / "
            f"{STOPE_TRIANGLE_COUNT} triangles, got {positions.shape[0]} / "
            f"{triangles.shape[0]}"
        )
    qa = mesh_qa(positions, triangles)
    if not qa.closed_solid:
        raise ExchangeExportError(f"{eid}: closed-solid QA failed ({'; '.join(qa.problems)})")
    declared = float(rec["geometricVolumeM3"])
    if not np.isfinite(declared) or declared <= 0.0:
        raise ExchangeExportError(f"{eid}: non-positive geometric volume {declared!r}")
    if abs(qa.signed_volume - declared) > STOPE_VOLUME_REL_TOLERANCE * declared:
        raise ExchangeExportError(
            f"{eid}: exported mesh volume {qa.signed_volume:.6f} m³ disagrees with the "
            f"artifact's geometric volume {declared:.6f} m³"
        )
    stem = entity_file_stem(eid)
    stl_path = f"{directory}/{stem}.stl"
    obj_path = f"{directory}/{stem}.obj"
    glb_path = f"{directory}/{stem}.glb"
    geometry = GeometryQa(
        closed=True,
        watertight=True,
        manifold=True,
        unioned=False,
        overlapping_at_junctions=False,
        triangle_count=qa.triangle_count,
        vertex_count=qa.vertex_count,
        signed_volume_m3=qa.signed_volume,
    )
    files.append(
        _stope_file(
            eid,
            revision,
            geometry,
            stl_path,
            write_binary_stl(positions, triangles, f"MineExchange {eid} LOCAL_ENU_Z_UP m"),
            semantic_type=semantic_type,
            notes=notes,
        )
    )
    files.append(
        _stope_file(
            eid,
            revision,
            geometry,
            obj_path,
            write_obj(positions, triangles, eid).encode("utf-8"),
            semantic_type=semantic_type,
            notes=notes,
        )
    )
    files.append(
        _stope_file(
            eid,
            revision,
            geometry,
            glb_path,
            write_mesh_glb(
                positions,
                [(eid, triangles, {"entityId": eid, "kind": kind, id_key: source_id})],
                name=eid,
                node_extras={
                    "mineExchangeVersion": MINE_EXCHANGE_VERSION,
                    "sourceFrame": COORDINATE_FRAME,
                    "sceneFrame": GLTF_FRAME,
                    "sourceArtifact": STOPES_ARTIFACT,
                },
            ),
            glb=_glb_frame(),
            semantic_type=semantic_type,
            notes=notes,
        )
    )
    return [stl_path, obj_path, glb_path], declared


def _local_bounds(b: dict[str, Any]) -> ExchangeStopeBounds:
    return ExchangeStopeBounds(
        u_min=float(b["uMin"]),
        u_max=float(b["uMax"]),
        v_min=float(b["vMin"]),
        v_max=float(b["vMax"]),
        w_min=float(b["wMin"]),
        w_max=float(b["wMax"]),
    )


def _grade(value: object) -> float | None:
    """A planning grade proxy: ``None`` stays ``None``; anything else must be a
    finite number (READ ≠ TRUST — never coerced from text)."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ExchangeExportError(f"grade proxy {value!r} is not a number")
    return float(value)


def _production(
    inputs: ExchangeInputs,
    centerlines: list[CenterlineEntity],
    files: list[BundleFile],
    entities: list[ExchangeEntity],
    omissions: list[ExchangeOmission],
    network_node_ids: set[str] | None,
) -> ProductionExport:
    """Project the ACTIVE production artifact (``derived/stopes.json``, the
    method-typed ``ProductionPayload``). The omission group / semantics
    document is the one of the scenario's method (STOPES / CUT_FILL /
    ROOM_PILLAR) — exactly one production kind is ever reported. Dispatch is
    on the TYPED payload class (the persisted discriminated union), never on
    an ``if method ==`` of its own; ``check_method_authority`` has already
    proven the payload class matches the scenario's method."""
    kind = _PRODUCTION_KIND[production_payload_class(inputs.scenario.mining.method)]
    if inputs.stopes is None:
        omissions.append(
            ExchangeOmission(
                group=kind,
                reason_code="ARTIFACT_ABSENT",
                detail="stopes.json is not generated",
                source_artifact=STOPES_ARTIFACT,
            )
        )
        return ProductionExport(kind, [], 0, 0)
    doc = inputs.stopes.document
    if doc.get("status") != "SUCCESS":
        omissions.append(_source_not_success(kind, STOPES_ARTIFACT, doc))
        return ProductionExport(kind, [], 0, 0)
    payload: ProductionPayload = parse_production_payload(doc)
    if isinstance(payload, CutFillPayload):
        ids = _cut_fill(inputs, doc, centerlines, files, entities)
        return ProductionExport(kind, ids, len(doc["cuts"]), 0)
    if isinstance(payload, RoomPillarPayload):
        ids = _room_pillar(inputs, doc, centerlines, files, entities)
        return ProductionExport(kind, ids, len(doc["extractionUnits"]), 0)
    ids = _stopes(inputs, files, entities, omissions, network_node_ids)
    return ProductionExport(kind, ids, len(ids), len(ids))


def _crosscut_entity_by_source(centerlines: list[CenterlineEntity]) -> dict[str, str]:
    return {c.source_id: c.entity_id for c in centerlines if c.kind == "CROSSCUT"}


def cut_entity_id(cut_id: str) -> str:
    return f"cut:{cut_id}"


def backfill_entity_id(backfill_id: str) -> str:
    return f"backfill:{backfill_id}"


def room_entity_id(room_id: str) -> str:
    return f"room:{room_id}"


def bench_entity_id(unit_id: str) -> str:
    return f"bench:{unit_id}"


def pillar_entity_id(pillar_id: str) -> str:
    return f"pillar:{pillar_id}"


def _cut_fill_parameters(scenario: Scenario) -> ExchangeCutFillParameters:
    mp = scenario.mining.method_parameters
    if not isinstance(mp, CutFillParameters):
        raise ExchangeExportError("scenario carries no CutFillParameters for CUT_AND_FILL")
    return ExchangeCutFillParameters(
        lift_height_m=mp.lift_height_m,
        cut_length_m=mp.cut_length_m,
        stoping_direction=mp.stoping_direction,
        block_order=mp.block_order,
        panel_length_m=mp.panel_length_m,
        rib_pillar_width_m=mp.rib_pillar_width_m,
        max_concurrent_panels=mp.max_concurrent_panels,
        sill_mat_cure_days=mp.sill_mat_cure_days,
        fill_cycle=(
            None
            if mp.fill_cycle is None
            else ExchangeFillCycleParameters(
                mode=mp.fill_cycle.mode,
                preparation_days_per_cycle=mp.fill_cycle.preparation_days_per_cycle,
                max_cycle_strike_m=mp.fill_cycle.max_cycle_strike_m,
            )
        ),
    )


def _room_pillar_parameters(scenario: Scenario) -> ExchangeRoomPillarParameters:
    mp = scenario.mining.method_parameters
    if not isinstance(mp, RoomPillarParameters):
        raise ExchangeExportError("scenario carries no RoomPillarParameters for ROOM_AND_PILLAR")
    return ExchangeRoomPillarParameters(
        room_width_m=mp.room_width_m,
        pillar_width_m=mp.pillar_width_m,
        heading_height_m=mp.heading_height_m,
        bench_count=int(mp.bench_count),
        boundary_pillar_m=mp.boundary_pillar_m,
    )


def _method_parameters(scenario: Scenario) -> ExchangeMethodParameters | None:
    mp = scenario.mining.method_parameters
    if mp is None:
        return None
    if isinstance(mp, CutFillParameters):
        return _cut_fill_parameters(scenario)
    return _room_pillar_parameters(scenario)


def _cut_fill(
    inputs: ExchangeInputs,
    doc: dict[str, Any],
    centerlines: list[CenterlineEntity],
    files: list[BundleFile],
    entities: list[ExchangeEntity],
) -> list[str]:
    """CUT entities (one closed prism each under ``production/cut_fill/cuts/``)
    + BACKFILL entities (semantic, 1:1, referencing the cut; no geometry
    file) + 1.3.1 PILLAR entities for the retained rib pillars (one closed
    prism each under ``production/cut_fill/pillars/``) + the semantic blocks /
    panels / sequencing + ``production/cut_fill.json``. Persisted order (the
    panel start order, then the panel's own lifts bottom → top, cuts in a
    snake) is the bundle order."""
    assert inputs.stopes is not None
    revision = inputs.stopes.revision
    _check_fill_cycle_authority(inputs.scenario, doc)
    crosscut_entities = _crosscut_entity_by_source(centerlines)
    backfill_by_cut: dict[str, dict[str, Any]] = {}
    for bf in doc.get("backfills", []):
        cid = str(bf["sourceCutId"])
        if cid in backfill_by_cut:
            raise ExchangeExportError(f"{STOPES_ARTIFACT}: cut {cid!r} has two backfills")
        backfill_by_cut[cid] = bf
    seen: set[str] = set()
    cuts_out: list[ExchangeCut] = []
    backfills_out: list[ExchangeBackfill] = []
    ids: list[str] = []
    for rec in doc.get("cuts", []):
        cid = str(rec["id"])
        if cid in seen:
            raise ExchangeExportError(f"{STOPES_ARTIFACT}: duplicate cut id {cid!r}")
        seen.add(cid)
        bf = backfill_by_cut.pop(cid, None)
        if bf is None:
            raise ExchangeExportError(f"{STOPES_ARTIFACT}: cut {cid!r} has no backfill")
        eid = cut_entity_id(cid)
        bid = backfill_entity_id(str(bf["id"]))
        paths, declared = _export_prism(
            eid,
            "CUT",
            cid,
            "cutId",
            rec,
            revision,
            "production/cut_fill/cuts",
            "CUT_SOLID",
            _CUT_NOTES,
            files,
        )
        cut_files = [*paths, "production/cut_fill.json"]
        access_dev = str(rec["accessDevelopmentId"])
        entities.append(
            ExchangeEntity(
                entity_id=eid,
                kind="CUT",
                level_id=str(rec["lowerLevelId"]),
                source_artifact=STOPES_ARTIFACT,
                source_id=cid,
                files=cut_files,
            )
        )
        entities.append(
            ExchangeEntity(
                entity_id=bid,
                kind="BACKFILL",
                level_id=str(rec["lowerLevelId"]),
                source_artifact=STOPES_ARTIFACT,
                source_id=str(bf["id"]),
                parent_entity_id=eid,
                files=["production/cut_fill.json"],
            )
        )
        ids.extend([eid, bid])
        cuts_out.append(
            ExchangeCut(
                entity_id=eid,
                cut_id=cid,
                method=str(rec["method"]),
                lift_index=int(rec["liftIndex"]),
                cut_index=int(rec["cutIndex"]),
                lower_level_id=str(rec["lowerLevelId"]),
                upper_level_id=str(rec["upperLevelId"]),
                block_id=str(rec["blockId"]),
                panel_id=str(rec["panelId"]),
                panel_index=int(rec["panelIndex"]),
                lift_index_in_block=int(rec["liftIndexInBlock"]),
                access_development_id=access_dev,
                access_entity_id=crosscut_entities.get(access_dev),
                backfill_entity_id=bid,
                local_bounds=_local_bounds(rec["localBounds"]),
                strike_length=float(rec["strikeLength"]),
                down_dip_span=float(rec["downDipSpan"]),
                vertical_height=float(rec["verticalHeight"]),
                thickness=float(rec["thickness"]),
                geometric_volume_m3=declared,
                tonnes=float(rec["tonnes"]),
                mean_grade_proxy=_grade(rec.get("meanGradeProxy")),
                planned_state=str(rec.get("plannedState", "PLANNED")),
                files=cut_files,
            )
        )
        bf_volume = float(bf["volumeM3"])
        if abs(bf_volume - declared) > STOPE_VOLUME_REL_TOLERANCE * declared:
            raise ExchangeExportError(
                f"{bid}: backfill volume {bf_volume:.6f} m³ disagrees with its cut's "
                f"{declared:.6f} m³"
            )
        backfills_out.append(
            ExchangeBackfill(
                entity_id=bid,
                backfill_id=str(bf["id"]),
                source_cut_id=cid,
                source_cut_entity_id=eid,
                volume_m3=bf_volume,
                cemented=bool(bf["cemented"]),
            )
        )
    if backfill_by_cut:
        orphan = sorted(backfill_by_cut)[0]
        raise ExchangeExportError(f"{STOPES_ARTIFACT}: backfill references unknown cut {orphan!r}")
    lifts = [
        ExchangeCutFillLift(
            lift_index=int(lf["liftIndex"]),
            lower_level_id=str(lf["lowerLevelId"]),
            upper_level_id=str(lf["upperLevelId"]),
            v_min=float(lf["vMin"]),
            v_max=float(lf["vMax"]),
            vertical_height=float(lf["verticalHeight"]),
            cut_entity_ids=[cut_entity_id(str(c)) for c in lf["cutIds"]],
            block_id=str(lf["blockId"]),
            lift_index_in_block=int(lf["liftIndexInBlock"]),
        )
        for lf in doc.get("lifts", [])
    ]
    cut_entity_ids = {c.entity_id for c in cuts_out}
    for lf in lifts:
        for ceid in lf.cut_entity_ids:
            if ceid not in cut_entity_ids:
                raise ExchangeExportError(f"lift {lf.lift_index} references unknown cut {ceid!r}")
    # 1.3.1: blocks / panels (semantic) — every reference re-verified
    block_ids = {str(b["id"]) for b in doc.get("blocks", [])}
    panel_ids = {str(pn["id"]) for pn in doc.get("panels", [])}
    if len(block_ids) != len(doc.get("blocks", [])):
        raise ExchangeExportError(f"{STOPES_ARTIFACT}: duplicate block ids")
    if len(panel_ids) != len(doc.get("panels", [])):
        raise ExchangeExportError(f"{STOPES_ARTIFACT}: duplicate panel ids")
    blocks_out = []
    for b in doc.get("blocks", []):
        for pn in b["panelIds"]:
            if str(pn) not in panel_ids:
                raise ExchangeExportError(f"block {b['id']} references unknown panel {pn!r}")
        blocks_out.append(
            ExchangeCutFillBlock(
                block_id=str(b["id"]),
                lower_level_id=str(b["lowerLevelId"]),
                upper_level_id=str(b["upperLevelId"]),
                start_order=int(b["startOrder"]),
                v_min=float(b["vMin"]),
                v_max=float(b["vMax"]),
                vertical_height=float(b["verticalHeight"]),
                panel_ids=[str(pn) for pn in b["panelIds"]],
                lift_indices=[int(i) for i in b["liftIndices"]],
                sill_mat_required=bool(b["sillMatRequired"]),
            )
        )
    panels_out = []
    for pn in doc.get("panels", []):
        if str(pn["blockId"]) not in block_ids:
            raise ExchangeExportError(
                f"panel {pn['id']} references unknown block {pn['blockId']!r}"
            )
        panel_cut_eids = [cut_entity_id(str(c)) for c in pn["cutIds"]]
        for ceid in panel_cut_eids:
            if ceid not in cut_entity_ids:
                raise ExchangeExportError(f"panel {pn['id']} references unknown cut {ceid!r}")
        access_dev = str(pn["accessDevelopmentId"])
        panels_out.append(
            ExchangeCutFillPanel(
                panel_id=str(pn["id"]),
                block_id=str(pn["blockId"]),
                panel_index=int(pn["panelIndex"]),
                lower_level_id=str(pn["lowerLevelId"]),
                upper_level_id=str(pn["upperLevelId"]),
                start_order=int(pn["startOrder"]),
                u_min=float(pn["uMin"]),
                u_max=float(pn["uMax"]),
                strike_length=float(pn["strikeLength"]),
                access_development_id=access_dev,
                access_entity_id=crosscut_entities.get(access_dev),
                cut_entity_ids=panel_cut_eids,
            )
        )
    for rec in doc.get("cuts", []):
        if str(rec["blockId"]) not in block_ids or str(rec["panelId"]) not in panel_ids:
            raise ExchangeExportError(
                f"cut {rec['id']} references unknown block / panel "
                f"{rec['blockId']!r} / {rec['panelId']!r}"
            )
    # 1.3.1: retained rib pillars — PILLAR entities with their own closed prisms
    rib_pillars_out = []
    rib_seen: set[str] = set()
    for pl in doc.get("ribPillars", []):
        pid = str(pl["id"])
        if pid in rib_seen or pid in seen:
            raise ExchangeExportError(f"{STOPES_ARTIFACT}: duplicate rib pillar id {pid!r}")
        rib_seen.add(pid)
        if str(pl["blockId"]) not in block_ids:
            raise ExchangeExportError(f"rib pillar {pid} references unknown block")
        if str(pl["leftPanelId"]) not in panel_ids or str(pl["rightPanelId"]) not in panel_ids:
            raise ExchangeExportError(f"rib pillar {pid} references unknown panel")
        peid = pillar_entity_id(pid)
        paths, declared = _export_prism(
            peid,
            "PILLAR",
            pid,
            "pillarId",
            pl,
            revision,
            "production/cut_fill/pillars",
            "PILLAR_SOLID",
            _RIB_PILLAR_NOTES,
            files,
        )
        pillar_files = [*paths, "production/cut_fill.json"]
        entities.append(
            ExchangeEntity(
                entity_id=peid,
                kind="PILLAR",
                level_id=str(pl.get("lowerLevelId") or _block_lower_level(doc, pl["blockId"])),
                source_artifact=STOPES_ARTIFACT,
                source_id=pid,
                files=pillar_files,
            )
        )
        ids.append(peid)
        rib_pillars_out.append(
            ExchangeCutFillRibPillar(
                entity_id=peid,
                pillar_id=pid,
                block_id=str(pl["blockId"]),
                left_panel_id=str(pl["leftPanelId"]),
                right_panel_id=str(pl["rightPanelId"]),
                local_bounds=_local_bounds(pl["localBounds"]),
                geometric_volume_m3=declared,
                tonnes_equivalent=float(pl["tonnesEquivalent"]),
                mean_grade_proxy=_grade(pl.get("meanGradeProxy")),
                files=pillar_files,
            )
        )
    sequencing = doc.get("sequencing")
    if not isinstance(sequencing, dict):
        raise ExchangeExportError(
            f"{STOPES_ARTIFACT}: SUCCESS Cut & Fill payload has no sequencing"
        )
    for pid in sequencing["panelStartOrder"]:
        if str(pid) not in panel_ids:
            raise ExchangeExportError(f"panelStartOrder names unknown panel {pid!r}")
    for bid_ in sequencing["blockOrderIds"]:
        if str(bid_) not in block_ids:
            raise ExchangeExportError(f"blockOrderIds names unknown block {bid_!r}")
    doc_out = ExchangeProductionCutFill(
        mine_exchange_version=MINE_EXCHANGE_VERSION,
        source_artifact=STOPES_ARTIFACT,
        source_revision=revision,
        method=str(doc["method"]),
        parameters=_cut_fill_parameters(inputs.scenario),
        sequencing=ExchangeCutFillSequencing(
            stoping_direction=str(sequencing["stopingDirection"]),
            block_order=str(sequencing["blockOrder"]),
            panel_length_m=float(sequencing["panelLengthM"]),
            rib_pillar_width_m=float(sequencing["ribPillarWidthM"]),
            max_concurrent_panels=int(sequencing["maxConcurrentPanels"]),
            sill_mat_cure_days=float(sequencing["sillMatCureDays"]),
            block_order_ids=[str(x) for x in sequencing["blockOrderIds"]],
            panel_start_order=[str(x) for x in sequencing["panelStartOrder"]],
        ),
        blocks=blocks_out,
        panels=panels_out,
        lifts=lifts,
        cuts=cuts_out,
        backfills=backfills_out,
        rib_pillars=rib_pillars_out,
        metrics=_cut_fill_metrics(doc.get("metrics")),
        fill_cycle_plan=_fill_cycle_plan(doc, cut_entity_ids, crosscut_entities),
        notes=[
            "one authoritative closed prism per cut (production/cut_fill/cuts/); cuts share "
            "boundary faces along strike and between lifts; no union, no aggregate body",
            "a BACKFILL entity fills its source cut's void 1:1 and owns no geometry — its "
            "shape IS the cut solid (sourceCutEntityId); cemented = a cemented sill-mat fill "
            "(semantic flag, no fill mechanics)",
            "1.3.1: blocks (level intervals) and panels (strike partition) are semantic "
            "parents; cut order (panel start order — block order then centre-out — then "
            "lifts bottom → top, cuts in a snake) is the planned mining sequence; "
            "maxConcurrentPanels is a precedence rule, never a capacity",
            "1.3.1: retained rib pillars are PILLAR entities with one closed prism each "
            "(production/cut_fill/pillars/) — material left in place, never scheduled, "
            "never planned tonnes",
            "volume / tonnes / grade proxy are planning quantities, never reserves or resources",
        ],
    )
    files.append(
        BundleFile(
            "production/cut_fill.json",
            dumps(doc_out.model_dump(mode="json", by_alias=True)),
            "PRODUCTION_CUT_FILL",
            "DOCUMENT",
            ids,
            STOPES_ARTIFACT,
            revision,
            False,
        )
    )
    return ids


def _check_fill_cycle_authority(scenario: Scenario, doc: dict[str, Any]) -> None:
    """E1 (rule 232): a Cut & Fill production document is exported with fill
    cycles ONLY when the scenario's declared fill cycle and the artifact's
    persisted plan are the same one and the plan is the plan of the artifact's
    own cuts. A PANEL_LIFT_V2 input without its plan, a plan without its
    input, or a plan that disagrees with its cuts is a typed refusal — the
    cycle information is never dropped to let the export succeed. A
    PER_CUT_V1 pair (neither side names a cycle) is not touched."""
    mp = scenario.mining.method_parameters
    declared = mp.fill_cycle if isinstance(mp, CutFillParameters) else None
    if declared is None and doc.get("fillCyclePlan") is None:
        return
    mismatch = fill_cycle_mismatch(scenario, doc)
    if mismatch is not None:
        raise ExchangeExportError(f"{STOPES_ARTIFACT}: {mismatch}")
    try:
        integrity = cut_fill_integrity(doc)
    except (KeyError, TypeError, ValueError, IndexError) as err:
        raise ExchangeExportError(
            f"{STOPES_ARTIFACT}: the Cut & Fill fill-cycle plan cannot be verified "
            f"({type(err).__name__}: {err})"
        ) from err
    if integrity is not None:
        raise ExchangeExportError(f"{STOPES_ARTIFACT}: {integrity}")


def _fill_cycle_plan(
    doc: dict[str, Any],
    cut_entity_ids: set[str],
    crosscut_entities: dict[str, str],
) -> ExchangeFillCyclePlan | None:
    """The verified ``fillCyclePlan`` of the artifact as the extension DTO
    (``_check_fill_cycle_authority`` has already held it to its cuts); every
    cut / backfill reference is bound to an entity of THIS bundle."""
    plan = doc.get("fillCyclePlan")
    if plan is None:
        return None
    cycles: list[ExchangeFillCycle] = []
    for c in plan["cycles"]:
        cut_eids = [cut_entity_id(str(x)) for x in c["cutIds"]]
        for eid in cut_eids:
            if eid not in cut_entity_ids:
                raise ExchangeExportError(
                    f"fill cycle {c['id']!r} references {eid!r}, which is not an exported cut"
                )
        access = str(c["accessDevelopmentId"])
        cycles.append(
            ExchangeFillCycle(
                cycle_id=str(c["id"]),
                block_id=str(c["blockId"]),
                panel_id=str(c["panelId"]),
                panel_index=int(c["panelIndex"]),
                lift_index=int(c["liftIndex"]),
                lift_index_in_block=int(c["liftIndexInBlock"]),
                lower_level_id=str(c["lowerLevelId"]),
                upper_level_id=str(c["upperLevelId"]),
                access_development_id=access,
                access_entity_id=crosscut_entities.get(access),
                cemented=bool(c["cemented"]),
                cut_ids=[str(x) for x in c["cutIds"]],
                cut_entity_ids=cut_eids,
                backfill_ids=[str(x) for x in c["backfillIds"]],
                backfill_entity_ids=[backfill_entity_id(str(x)) for x in c["backfillIds"]],
                local_bounds=_local_bounds(c["localBounds"]),
                strike_length=float(c["strikeLength"]),
                down_dip_span=float(c["downDipSpan"]),
                vertical_height=float(c["verticalHeight"]),
                thickness=float(c["thickness"]),
                geometric_volume_m3=float(c["geometricVolumeM3"]),
                tonnes=float(c["tonnes"]),
                prep_task_id=str(c["prepTaskId"]),
                cure_task_id=str(c["cureTaskId"]),
            )
        )
    return ExchangeFillCyclePlan(
        mode=plan["mode"],
        preparation_days_per_cycle=float(plan["preparationDaysPerCycle"]),
        max_cycle_strike_m=float(plan["maxCycleStrikeM"]),
        cycle_count=int(plan["cycleCount"]),
        cemented_cycle_count=int(plan["cementedCycleCount"]),
        max_cuts_per_cycle=int(plan["maxCutsPerCycle"]),
        max_cycle_strike_length=float(plan["maxCycleStrikeLength"]),
        max_cycle_volume_m3=float(plan["maxCycleVolumeM3"]),
        cycles=cycles,
    )


def _block_lower_level(doc: dict[str, Any], block_id: str) -> str:
    for b in doc.get("blocks", []):
        if str(b["id"]) == str(block_id):
            return str(b["lowerLevelId"])
    raise ExchangeExportError(f"rib pillar references unknown block {block_id!r}")


def _cut_fill_metrics(metrics: object) -> ExchangeCutFillMetrics | None:
    if not isinstance(metrics, dict):
        return None
    return ExchangeCutFillMetrics(
        cut_count=int(metrics["cutCount"]),
        backfill_count=int(metrics["backfillCount"]),
        lift_count=int(metrics["liftCount"]),
        level_interval_count=int(metrics["levelIntervalCount"]),
        total_geometric_volume_m3=float(metrics["totalGeometricVolumeM3"]),
        total_tonnes=float(metrics["totalTonnes"]),
        geometric_extraction_fraction_of_orebody=float(
            metrics["geometricExtractionFractionOfOrebody"]
        ),
        weighted_mean_grade_proxy=_grade(metrics.get("weightedMeanGradeProxy")),
        actual_mean_lift_height=float(metrics["actualMeanLiftHeight"]),
        actual_mean_cut_length=float(metrics["actualMeanCutLength"]),
        block_count=int(metrics["blockCount"]),
        panel_count=int(metrics["panelCount"]),
        rib_pillar_count=int(metrics["ribPillarCount"]),
        cemented_backfill_count=int(metrics["cementedBackfillCount"]),
        cemented_backfill_volume_m3=float(metrics["cementedBackfillVolumeM3"]),
        total_rib_pillar_volume_m3=float(metrics["totalRibPillarVolumeM3"]),
        total_rib_pillar_tonnes_equivalent=float(metrics["totalRibPillarTonnesEquivalent"]),
        actual_mean_panel_length=float(metrics["actualMeanPanelLength"]),
    )


def _room_pillar(
    inputs: ExchangeInputs,
    doc: dict[str, Any],
    centerlines: list[CenterlineEntity],
    files: list[BundleFile],
    entities: list[ExchangeEntity],
) -> list[str]:
    """ROOM entities (semantic parents, no geometry) + BENCH entities (one
    closed prism each under ``production/room_pillar/benches/``) + PILLAR
    entities (``production/room_pillar/pillars/``) + ``production/room_pillar.json``.
    Persisted order (row-major grid) is the bundle order."""
    assert inputs.stopes is not None
    revision = inputs.stopes.revision
    crosscut_entities = _crosscut_entity_by_source(centerlines)
    units_by_room: dict[str, list[dict[str, Any]]] = {}
    unit_ids_seen: set[str] = set()
    for u in doc.get("extractionUnits", []):
        uid = str(u["id"])
        if uid in unit_ids_seen:
            raise ExchangeExportError(f"{STOPES_ARTIFACT}: duplicate extraction unit id {uid!r}")
        unit_ids_seen.add(uid)
        units_by_room.setdefault(str(u["roomId"]), []).append(u)
    ids: list[str] = []
    rooms_out: list[ExchangeRoom] = []
    benches_out: list[ExchangeBench] = []
    pillars_out: list[ExchangePillar] = []
    room_ids_seen: set[str] = set()
    for room in doc.get("rooms", []):
        rid = str(room["id"])
        if rid in room_ids_seen:
            raise ExchangeExportError(f"{STOPES_ARTIFACT}: duplicate room id {rid!r}")
        room_ids_seen.add(rid)
        reid = room_entity_id(rid)
        members = units_by_room.pop(rid, [])
        declared_units = [str(x) for x in room["extractionUnitIds"]]
        if [str(u["id"]) for u in members] != declared_units:
            raise ExchangeExportError(
                f"{reid}: extractionUnitIds {declared_units} do not match the units "
                f"referencing the room {[str(u['id']) for u in members]}"
            )
        access_dev = str(room["accessDevelopmentId"])
        b = room["localPlanBounds"]
        entities.append(
            ExchangeEntity(
                entity_id=reid,
                kind="ROOM",
                level_id=None,
                source_artifact=STOPES_ARTIFACT,
                source_id=rid,
                source_member_ids=declared_units,
                files=["production/room_pillar.json"],
            )
        )
        ids.append(reid)
        bench_eids: list[str] = []
        for u in members:
            uid = str(u["id"])
            beid = bench_entity_id(uid)
            paths, declared = _export_prism(
                beid,
                "BENCH",
                uid,
                "unitId",
                u,
                revision,
                "production/room_pillar/benches",
                "BENCH_SOLID",
                _BENCH_NOTES,
                files,
            )
            bench_files = [*paths, "production/room_pillar.json"]
            entities.append(
                ExchangeEntity(
                    entity_id=beid,
                    kind="BENCH",
                    level_id=None,
                    source_artifact=STOPES_ARTIFACT,
                    source_id=uid,
                    parent_entity_id=reid,
                    files=bench_files,
                )
            )
            ids.append(beid)
            bench_eids.append(beid)
            benches_out.append(
                ExchangeBench(
                    entity_id=beid,
                    unit_id=uid,
                    room_entity_id=reid,
                    stage=str(u["stage"]),
                    bench_index=int(u["benchIndex"]),
                    local_bounds=_local_bounds(u["localBounds"]),
                    geometric_volume_m3=declared,
                    tonnes=float(u["tonnes"]),
                    mean_grade_proxy=_grade(u.get("meanGradeProxy")),
                    planned_state=str(u.get("plannedState", "PLANNED")),
                    files=bench_files,
                )
            )
        rooms_out.append(
            ExchangeRoom(
                entity_id=reid,
                room_id=rid,
                row_index=int(room["rowIndex"]),
                column_index=int(room["columnIndex"]),
                local_plan_bounds=ExchangePlanBounds(
                    u_min=float(b["uMin"]),
                    u_max=float(b["uMax"]),
                    v_min=float(b["vMin"]),
                    v_max=float(b["vMax"]),
                ),
                access_development_id=access_dev,
                access_entity_id=crosscut_entities.get(access_dev),
                extraction_unit_entity_ids=bench_eids,
            )
        )
    if units_by_room:
        orphan = sorted(units_by_room)[0]
        raise ExchangeExportError(
            f"{STOPES_ARTIFACT}: extraction units reference unknown room {orphan!r}"
        )
    pillar_ids_seen: set[str] = set()
    for pl in doc.get("pillars", []):
        pid = str(pl["id"])
        if pid in pillar_ids_seen:
            raise ExchangeExportError(f"{STOPES_ARTIFACT}: duplicate pillar id {pid!r}")
        pillar_ids_seen.add(pid)
        peid = pillar_entity_id(pid)
        paths, declared = _export_prism(
            peid,
            "PILLAR",
            pid,
            "pillarId",
            pl,
            revision,
            "production/room_pillar/pillars",
            "PILLAR_SOLID",
            _PILLAR_NOTES,
            files,
        )
        pillar_files = [*paths, "production/room_pillar.json"]
        entities.append(
            ExchangeEntity(
                entity_id=peid,
                kind="PILLAR",
                level_id=None,
                source_artifact=STOPES_ARTIFACT,
                source_id=pid,
                files=pillar_files,
            )
        )
        ids.append(peid)
        pillars_out.append(
            ExchangePillar(
                entity_id=peid,
                pillar_id=pid,
                row_index=int(pl["rowIndex"]),
                column_index=int(pl["columnIndex"]),
                local_bounds=_local_bounds(pl["localBounds"]),
                geometric_volume_m3=declared,
                tonnes_equivalent=float(pl["tonnesEquivalent"]),
                mean_grade_proxy=_grade(pl.get("meanGradeProxy")),
                files=pillar_files,
            )
        )
    doc_out = ExchangeProductionRoomPillar(
        mine_exchange_version=MINE_EXCHANGE_VERSION,
        source_artifact=STOPES_ARTIFACT,
        source_revision=revision,
        method=str(doc["method"]),
        parameters=_room_pillar_parameters(inputs.scenario),
        rooms=rooms_out,
        extraction_units=benches_out,
        pillars=pillars_out,
        metrics=_room_pillar_metrics(doc.get("metrics")),
        notes=[
            "a ROOM is the semantic parent of its extraction units and owns no geometry; "
            "BENCH solids (HEADING / BENCH_1 / BENCH_2) are one closed prism each, sharing "
            "boundary faces within a room; no union, no aggregate body",
            "PILLAR solids are retained material — planning geometry, never a geotechnical "
            "pillar design, never scheduled",
            "volume / tonnes / grade proxy are planning quantities, never reserves or "
            "resources; the extraction fraction is a geometric planning fraction",
        ],
    )
    files.append(
        BundleFile(
            "production/room_pillar.json",
            dumps(doc_out.model_dump(mode="json", by_alias=True)),
            "PRODUCTION_ROOM_PILLAR",
            "DOCUMENT",
            ids,
            STOPES_ARTIFACT,
            revision,
            False,
        )
    )
    return ids


def _room_pillar_metrics(metrics: object) -> ExchangeRoomPillarMetrics | None:
    if not isinstance(metrics, dict):
        return None
    return ExchangeRoomPillarMetrics(
        room_count=int(metrics["roomCount"]),
        extraction_unit_count=int(metrics["extractionUnitCount"]),
        pillar_count=int(metrics["pillarCount"]),
        heading_count=int(metrics["headingCount"]),
        bench_count=int(metrics["benchCount"]),
        total_mined_volume_m3=float(metrics["totalMinedVolumeM3"]),
        total_pillar_volume_m3=float(metrics["totalPillarVolumeM3"]),
        panel_volume_m3=float(metrics["panelVolumeM3"]),
        total_mined_tonnes=float(metrics["totalMinedTonnes"]),
        geometric_extraction_fraction=float(metrics["geometricExtractionFraction"]),
        weighted_mean_grade_proxy=_grade(metrics.get("weightedMeanGradeProxy")),
    )


def _stopes(
    inputs: ExchangeInputs,
    files: list[BundleFile],
    entities: list[ExchangeEntity],
    omissions: list[ExchangeOmission],
    network_node_ids: set[str] | None,
) -> list[str]:
    """Project a SUCCESS ``stopes.json`` into one STOPE entity + one closed
    prism (STL / OBJ / GLB) per stope and the ``production/stopes.json``
    semantic document. Returns the exported stope entity ids in bundle
    order (sorted by authoritative stope id — never list order).

    The geometry is the artifact's own ``StopeGeometry`` (8 vertices, 12
    outward triangles) in the canonical frame — never re-derived, never
    unioned. Every exported body is QA'd INDEPENDENTLY (finite, valid
    indices, non-degenerate, manifold, watertight, outward, positive volume
    agreeing with the artifact's geometric volume); a defect is a typed
    refusal, never trusted from the source report."""
    if inputs.stopes is None:
        omissions.append(
            ExchangeOmission(
                group="STOPES",
                reason_code="ARTIFACT_ABSENT",
                detail="stopes.json is not generated",
                source_artifact=STOPES_ARTIFACT,
            )
        )
        return []
    doc = inputs.stopes.document
    if doc.get("status") != "SUCCESS":
        omissions.append(_source_not_success("STOPES", STOPES_ARTIFACT, doc))
        return []
    revision = inputs.stopes.revision
    records = sorted(doc.get("stopes", []), key=lambda s: str(s["id"]))
    seen: set[str] = set()
    exported: list[ExchangeStope] = []
    for rec in records:
        sid = str(rec["id"])
        if sid in seen:
            raise ExchangeExportError(f"{STOPES_ARTIFACT}: duplicate stope id {sid!r}")
        seen.add(sid)
        eid = stope_entity_id(sid)
        paths, declared = _export_prism(
            eid,
            "STOPE",
            sid,
            "stopeId",
            rec,
            revision,
            "production/stopes",
            "STOPE_SOLID",
            _STOPE_NOTES,
            files,
        )
        stl_path, obj_path, glb_path = paths
        upper_node, lower_node = str(rec["upperAccessNodeId"]), str(rec["lowerAccessNodeId"])
        if network_node_ids is not None:
            for node in (upper_node, lower_node):
                if node not in network_node_ids:
                    raise ExchangeExportError(
                        f"{eid}: access node {node!r} is not a node of the exported network"
                    )
        stope_files = [stl_path, obj_path, glb_path, "production/stopes.json"]
        entities.append(
            ExchangeEntity(
                entity_id=eid,
                kind="STOPE",
                level_id=None,
                source_artifact=STOPES_ARTIFACT,
                source_id=sid,
                files=stope_files,
            )
        )
        exported.append(
            ExchangeStope(
                entity_id=eid,
                stope_id=sid,
                method=str(rec["method"]),
                station_index=int(rec["stationIndex"]),
                station_u=float(rec["stationU"]),
                upper_level_id=str(rec["upperLevelId"]),
                lower_level_id=str(rec["lowerLevelId"]),
                upper_access_node_id=upper_node,
                lower_access_node_id=lower_node,
                local_bounds=_local_bounds(rec["localBounds"]),
                strike_length=float(rec["strikeLength"]),
                down_dip_span=float(rec["downDipSpan"]),
                vertical_height=float(rec["verticalHeight"]),
                thickness=float(rec["thickness"]),
                geometric_volume_m3=declared,
                tonnes=float(rec["tonnes"]),
                mean_grade_proxy=(
                    float(rec["meanGradeProxy"]) if rec.get("meanGradeProxy") is not None else None
                ),
                planned_state=str(rec.get("plannedState", "PLANNED")),
                files=stope_files,
            )
        )
    doc_out = ExchangeProductionStopes(
        mine_exchange_version=MINE_EXCHANGE_VERSION,
        source_artifact=STOPES_ARTIFACT,
        source_revision=revision,
        method=str(doc["method"]),
        stopes=exported,
        metrics=_stopes_metrics(doc.get("metrics")),
        notes=[
            "one authoritative closed prism per stope; vertically adjacent stopes share a "
            "boundary face; no union, no aggregate body",
            "upper/lower access node ids are MineNetwork STOPE_ACCESS node ids (the link to "
            "the network); a stope is a production volume, never a network edge",
            "volume / tonnes / grade proxy are deterministic planning quantities, never "
            "reserves or resources",
        ],
    )
    ids = [st.entity_id for st in exported]
    files.append(
        BundleFile(
            "production/stopes.json",
            dumps(doc_out.model_dump(mode="json", by_alias=True)),
            "PRODUCTION_STOPES",
            "DOCUMENT",
            ids,
            STOPES_ARTIFACT,
            revision,
            False,
        )
    )
    return ids


def _stopes_metrics(metrics: object) -> ExchangeStopesMetrics | None:
    """Explicit internal → external projection of the stope metrics (review
    B2): every field is named here, nothing is passed through."""
    if not isinstance(metrics, dict):
        return None
    grade = metrics.get("weightedMeanGradeProxy")
    return ExchangeStopesMetrics(
        stope_count=int(metrics["stopeCount"]),
        level_interval_count=int(metrics["levelIntervalCount"]),
        stations_per_interval=int(metrics["stationsPerInterval"]),
        total_geometric_volume_m3=float(metrics["totalGeometricVolumeM3"]),
        total_tonnes=float(metrics["totalTonnes"]),
        geometric_extraction_fraction_of_orebody=float(
            metrics["geometricExtractionFractionOfOrebody"]
        ),
        weighted_mean_grade_proxy=float(grade) if grade is not None else None,
    )


def _mining_method(
    inputs: ExchangeInputs,
    centerlines: list[CenterlineEntity],
    production_export: ProductionExport,
    files: list[BundleFile],
) -> None:
    """``semantics/mining_method.json`` — always present (the scenario is its
    first authority); production-development and production sections
    reference the exported CROSSCUT / STOPE entities and duplicate no
    geometry. ``check_method_authority`` has already refused mismatches."""
    scenario = inputs.scenario
    plan = plan_for(scenario.mining.method)
    levels = inputs.levels.document if inputs.levels is not None else None
    pd = levels.get("productionDevelopment") if isinstance(levels, dict) else None
    crosscut_ids = [c.entity_id for c in centerlines if c.kind == "CROSSCUT"]
    if isinstance(pd, dict) and inputs.levels is not None:
        pd_status = str(pd["status"])
        if pd_status not in ("IMPLEMENTED", "UNSUPPORTED_METHOD"):
            raise ExchangeExportError(
                f"levels.json productionDevelopment.status {pd_status!r} is not a known status"
            )
        development = ExchangeProductionDevelopmentStatus(
            status="IMPLEMENTED" if pd_status == "IMPLEMENTED" else "UNSUPPORTED_METHOD",
            reason=pd.get("reason"),
            source_artifact=LEVELS_ARTIFACT,
            source_revision=inputs.levels.revision,
            entity_ids=crosscut_ids,
        )
    else:
        development = ExchangeProductionDevelopmentStatus(
            status="NOT_GENERATED",
            reason=None,
            source_artifact=LEVELS_ARTIFACT if inputs.levels is not None else None,
            source_revision=inputs.levels.revision if inputs.levels is not None else None,
            entity_ids=crosscut_ids,
        )
    stope_ids = production_export.entity_ids
    stopes = inputs.stopes.document if inputs.stopes is not None else None
    if isinstance(stopes, dict) and inputs.stopes is not None:
        st_status = str(stopes["status"])
        if st_status not in ("SUCCESS", "FAILED"):
            raise ExchangeExportError(f"stopes.json status {st_status!r} is not a known status")
        production = ExchangeProductionStatus(
            status="SUCCESS" if st_status == "SUCCESS" else "FAILED",
            failure_reason=stopes.get("failureReason"),
            source_artifact=STOPES_ARTIFACT,
            source_revision=inputs.stopes.revision,
            stope_count=production_export.stope_count,
            entity_ids=stope_ids,
            production_kind=production_export.kind,
            unit_count=production_export.unit_count,
        )
    else:
        production = ExchangeProductionStatus(
            status="NOT_GENERATED",
            failure_reason=None,
            source_artifact=None,
            source_revision=None,
            stope_count=0,
            entity_ids=[],
            production_kind=production_export.kind,
            unit_count=0,
        )
    doc = ExchangeMiningMethod(
        mine_exchange_version=MINE_EXCHANGE_VERSION,
        requested_method=scenario.mining.method.value,
        display_name=plan.display_name,
        implementation_status=plan.implementation_status,
        parameters=ExchangeMiningParameters(
            sublevel_interval=float(scenario.mining.sublevel_interval),
            stope_length=float(scenario.mining.stope_length),
            minimum_pillar=float(scenario.mining.minimum_pillar),
            method_parameters=_method_parameters(scenario),
        ),
        production_development=development,
        production=production,
        scenario_revision=inputs.scenario_revision,
        notes=[
            "requestedMethod is the scenario's persisted configuration authority; "
            "implementationStatus is what this MineGen version implements for it",
            "production development geometry is the exported CROSSCUT entities "
            "(levels.json owns it); production geometry is the exported STOPE / CUT / "
            "BENCH / PILLAR entities of the ACTIVE method (the production artifact owns "
            "it) — nothing is duplicated here",
            "an unsupported method never receives longhole geometry; its production "
            "artifacts are typed UNSUPPORTED_METHOD outcomes",
        ],
    )
    files.append(
        BundleFile(
            "semantics/mining_method.json",
            dumps(doc.model_dump(mode="json", by_alias=True)),
            "MINING_METHOD",
            "DOCUMENT",
            [*crosscut_ids, *stope_ids],
            # singular provenance (review S1): the scenario is the primary
            # authority of this document; levels / stopes provenance lives in
            # the typed nested productionDevelopment / production blocks
            "scenario.json",
            inputs.scenario_revision,
            False,
        )
    )


# --------------------------------------------------------------------------- #
# semantics
# --------------------------------------------------------------------------- #


def _capability(
    inputs: ExchangeInputs, files: list[BundleFile], omissions: list[ExchangeOmission]
) -> None:
    if inputs.capability is None:
        omissions.append(
            ExchangeOmission(
                group="CAPABILITY",
                reason_code="ARTIFACT_ABSENT",
                detail="capability_graph.json is not generated",
                source_artifact=CAPABILITY_GRAPH_ARTIFACT,
            )
        )
        return
    cap = inputs.capability.document
    if cap.get("status") != "SUCCESS":
        # a PRESENT, VALID, non-SUCCESS capability graph (PR #44 correction
        # B2): no capability.json, an explicit omission; STALE / MALFORMED
        # were already refused by the validated read upstream
        omissions.append(_source_not_success("CAPABILITY", CAPABILITY_GRAPH_ARTIFACT, cap))
        return
    advisory = cap.get("egressAdvisory")
    doc = ExchangeCapability(
        mine_exchange_version=MINE_EXCHANGE_VERSION,
        source_artifact=CAPABILITY_GRAPH_ARTIFACT,
        source_revision=inputs.capability.revision,
        capabilities=[str(c) for c in cap.get("capabilities", [])],
        edges=[
            ExchangeCapabilityEdge(
                edge_id=str(e["edgeId"]),
                capabilities=[str(c) for c in e["capabilities"]],
                restrictions=[str(c) for c in e.get("restrictions", [])],
                source=str(e.get("source")),
            )
            for e in cap.get("edges", [])
        ],
        nodes=[
            ExchangeCapabilityNode(
                node_id=str(n["nodeId"]),
                supports=[str(c) for c in n.get("supports", [])],
                surface=bool(n.get("surface")),
            )
            for n in cap.get("nodes", [])
        ],
        surface_node_ids=[str(s) for s in cap.get("surfaceNodeIds", [])],
        required_paths=[
            ExchangeRequiredPath(
                id=str(p["id"]),
                capability=str(p["capability"]),
                source_node_id=str(p["sourceNodeId"]),
                target_node_id=str(p["targetNodeId"]),
                rule=str(p["rule"]),
                physical_reachable=bool(p["physicalReachable"]),
                capability_reachable=bool(p["capabilityReachable"]),
                satisfied=bool(p["satisfied"]),
            )
            for p in cap.get("requiredPaths", [])
        ],
        egress_advisory=(
            ExchangeEgressAdvisory(
                capability=str(advisory["capability"]),
                criterion=str(advisory["criterion"]),
                required_routes=int(advisory["requiredRoutes"]),
                surface_node_ids=[str(s) for s in advisory.get("surfaceNodeIds", [])],
                per_node=list(advisory.get("perNode", [])),
            )
            if isinstance(advisory, dict)
            else None
        ),
        validation=cap.get("validation"),
    )
    files.append(
        BundleFile(
            "semantics/capability.json",
            dumps(doc.model_dump(mode="json", by_alias=True)),
            "CAPABILITY",
            "DOCUMENT",
            [e.edge_id for e in doc.edges],
            CAPABILITY_GRAPH_ARTIFACT,
            inputs.capability.revision,
            False,
            notes=[
                "capability ≠ capacity; egress advisory is a design advisory, "
                "not a statutory compliance determination"
            ],
        )
    )
