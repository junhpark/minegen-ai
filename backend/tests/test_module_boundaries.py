"""A1 — the backend's module boundaries, and the checker that reads them.

``module_boundary_support`` builds the import graph of ``src/minegen`` from
the AST and holds it against ``module_boundaries.policy.json``: one owner per
file, the direction rules BE-01 … BE-05, no import cycle but the recorded lazy
ones, the functions that can reach a write or a deletion pinned by name, and
the calculators held inside the evaluation boundary (EV-01: no store, no
file).

The first tests are the real tree. Every other test plants ONE thing in a
copy of it, or in a virtual package of a few files, and holds it through the
same ``verify`` the real test uses: it must fail with the rule and the path of
exactly that thing, and pass again once it is taken out. A failure that is
only a file that does not parse, or an import of a module that does not
exist, is reported as that — never counted as a boundary found.

Static only: a call through an object whose class is not declared in the
source (taken out of a container, passed as a function) is not followed and
nothing is claimed about it — ``test_capacity_api.py``, ``test_analysis_api.py``
and ``test_evaluation_snapshot.py`` hold the files themselves before and after.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from textwrap import dedent
from typing import Any

import pytest

from tests import module_boundary_support as mb

SRC = Path(__file__).resolve().parents[1] / "src"
POLICY_PATH = Path(__file__).with_name("module_boundaries.policy.json")
CHECKER = Path(mb.__file__)


@pytest.fixture(scope="module")
def policy() -> dict[str, Any]:
    return mb.load_policy(POLICY_PATH)


@pytest.fixture(scope="module")
def real(policy: dict[str, Any]) -> mb.Report:
    return mb.check(SRC, policy)


def problems(root: Path, policy: Mapping[str, Any]) -> list[str]:
    """What the shared entry reports ([] when it passes)."""
    try:
        mb.verify(root, policy)
    except mb.BoundaryProblems as found:
        return found.problems
    return []


def copy_of_src(tmp_path: Path) -> Path:
    root = tmp_path / "copy"
    shutil.copytree(SRC / "minegen", root / "minegen", ignore=shutil.ignore_patterns("__pycache__"))
    return root


def append(root: Path, rel: str, text: str) -> None:
    path = root / "minegen" / rel
    path.write_text(path.read_text(encoding="utf-8") + "\n" + dedent(text), encoding="utf-8")


def package(tmp_path: Path, files: Mapping[str, str]) -> Path:
    """A virtual package ``pkg``: the given files plus an empty ``__init__``
    in every directory that has none."""
    root = tmp_path / "virtual"
    base = root / "pkg"
    for rel, text in files.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dedent(text), encoding="utf-8")
    for directory in [base, *(d for d in base.rglob("*") if d.is_dir())]:
        init = directory / "__init__.py"
        if not init.exists():
            init.write_text("", encoding="utf-8")
    return root


def virtual_policy(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "package": "pkg",
        "owners": [
            {"owner": "root", "role": "core", "include": ["__init__.py"]},
            {"owner": "core", "role": "core", "include": ["core/**"]},
            {"owner": "analysis", "role": "domain", "include": ["analysis/**"]},
            {"owner": "design", "role": "domain", "include": ["design/**"]},
            {"owner": "mining", "role": "domain", "include": ["mining/**"]},
            {"owner": "adapters", "role": "adapter", "include": ["adapters/**"]},
            {"owner": "services", "role": "service", "include": ["services/**"]},
            {"owner": "api", "role": "api", "include": ["api/**"]},
            {"owner": "experiments", "role": "experiment", "include": ["experiments/**"]},
            {"owner": "optimization", "role": "optimization", "include": ["optimization/**"]},
        ],
        "publicEvaluation": [],
        "exceptions": [],
        "lazyCycles": [],
        "conditionalWriters": [],
        "writeAuthority": [],
    }
    base.update(over)
    return base


BASE_FILES: dict[str, str] = {
    "core/models.py": "class Model:\n    pass\n",
    "services/design_service.py": "class DesignService:\n    pass\n",
    "services/__init__.py": "from pkg.services.design_service import DesignService\n",
    "design/geometry.py": "from pkg.core.models import Model\n\nclass Ring(Model):\n    pass\n",
    "analysis/calc.py": "from pkg.core.models import Model\nfrom pkg.design.geometry import Ring\n",
}


# --------------------------------------------------------------------------- #
# the real tree
# --------------------------------------------------------------------------- #
def test_the_backend_satisfies_its_boundaries(policy: dict[str, Any]) -> None:
    report = mb.verify(SRC, policy)
    summary = report.summary()
    # anchored on this file: an empty scan never asserts ``[] == []``
    assert summary["files"] >= 200
    assert summary["unresolved"] == 0
    assert summary["eagerCycles"] == 0
    assert summary["problems"] == 0
    assert set(report.owners) == set(report.graph.files)


def test_what_the_baseline_records_is_what_the_tree_contains(
    real: mb.Report, policy: dict[str, Any]
) -> None:
    """The exceptions, cycles and writers of the policy are the ones of the
    tree — each used, none more (the directive's "no folder-wide exemption,
    no total-count limit")."""
    excepted = {(x["rule"], x["from"], x["to"], x["kind"]) for x in policy["exceptions"]}
    assert {v.key for v in real.violations} == excepted
    assert len(excepted) == len(policy["exceptions"]) == 6
    recorded = sorted(sorted(c["members"]) for c in policy["lazyCycles"])
    assert mb.cycles(real.graph) == recorded and len(recorded) == 4
    pinned = {f"{a['file']}::{f}" for a in policy["writeAuthority"] for f in a["functions"]}
    assert {w.function for w in real.writers} == pinned
    for needed in ("reason", "since", "resolveWhen"):
        assert all(str(x[needed]).strip() for x in [*policy["exceptions"], *policy["lazyCycles"]])


def test_the_read_only_analyses_reach_no_write(real: mb.Report) -> None:
    """What-if, sensitivity, capacity, analysis, time series, playback,
    schedule facts and the fill-cycle comparison: neither the service methods
    nor their routes are writers; the economics PUT is."""
    writing = {w.function for w in real.writers}
    service = "services/analysis_service.py::AnalysisService."
    for name in (
        "what_if",
        "sensitivity",
        "capacity",
        "capacity_baseline",
        "capacity_evaluation",
        "analyze",
        "timeseries",
        "playback",
        "schedule_facts",
        "fill_cycle_comparison",
        "layout_comparison",
        "_bound_inputs",
        "_sensitivity_inputs",
        "_verify_unmoved",
    ):
        assert service + name not in writing, name
    assert service + "put_economics_config" in writing
    routes = {w for w in writing if w.startswith("api/analysis.py::")}
    assert routes == {"api/analysis.py::put_economics_config"}
    # the only writer of the analysis package is the storage half of economics
    assert {w for w in writing if w.startswith("analysis/")} == {
        "analysis/economics.py::write_economics"
    }
    # a read that MIGRATES is recorded as what it is, and its callers are not
    assert "services/scenario_service.py::ScenarioStore.get" in writing
    assert "services/scenario_service.py::ScenarioStore.get_bound" not in writing


# --------------------------------------------------------------------------- #
# A1-01 — determinism; an empty root, a missing root and a parse failure
# --------------------------------------------------------------------------- #
def test_a1_01_two_scans_from_different_directories_are_the_same_evidence(
    policy: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = json.dumps(mb.check(SRC, policy).evidence(), sort_keys=True)
    monkeypatch.chdir(tmp_path)
    second = json.dumps(mb.check(SRC, policy).evidence(), sort_keys=True)
    assert first == second
    # nothing of this machine is in it: no absolute path, no time stamp
    assert str(SRC) not in first and str(Path.home()) not in first
    # the same tree somewhere else is the same evidence
    moved = json.dumps(mb.check(copy_of_src(tmp_path), policy).evidence(), sort_keys=True)
    assert moved == first
    # the script entry: exit 0, the same summary, the report where it is asked
    out = tmp_path / "evidence.json"
    done = subprocess.run(
        [sys.executable, str(CHECKER), "--report", str(out)],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == mb.check(SRC, policy).summary()
    assert json.dumps(json.loads(out.read_text()), sort_keys=True) == first


def test_a1_01_an_empty_root_a_missing_root_and_a_file_that_does_not_parse_fail_loudly(
    tmp_path: Path,
) -> None:
    with pytest.raises(mb.ScanError, match="no package directory"):
        mb.scan(tmp_path / "nowhere")
    (tmp_path / "empty" / "minegen").mkdir(parents=True)
    with pytest.raises(mb.ScanError, match="no Python files"):
        mb.scan(tmp_path / "empty")
    broken = package(tmp_path, {**BASE_FILES, "analysis/broken.py": "def f(:\n    pass\n"})
    with pytest.raises(mb.ScanError, match=r"analysis/broken\.py:1: does not parse"):
        mb.scan(broken, "pkg")
    # the script entry says which, and exits 2 — not the 1 of a boundary
    done = subprocess.run(
        [sys.executable, str(CHECKER), "--root", str(tmp_path / "empty")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2 and "no Python files" in done.stderr


def test_a1_01_an_import_that_cannot_be_placed_is_reported_as_that(tmp_path: Path) -> None:
    root = package(
        tmp_path,
        {
            **BASE_FILES,
            "analysis/odd.py": """
                import importlib
                from pkg.core.nothing import Missing
                NAME = "pkg.core.models"
                importlib.import_module(NAME)
                importlib.import_module("pkg.core.models")
            """,
        },
    )
    found = problems(root, virtual_policy())
    assert found == [
        "UNRESOLVED: analysis/odd.py:3: pkg.core.nothing.Missing (no such module in the "
        "scanned root)",
        "UNRESOLVED: analysis/odd.py:5: importlib.import_module(NAME) (dynamic)",
    ]
    # the literal dynamic import IS an edge, and none of this is a rule found
    graph = mb.scan(root, "pkg")
    assert ("analysis/odd.py", "core/models.py", "dynamic") in {
        (e.source, e.target, e.how) for e in graph.edges
    }
    assert not any(p.startswith("BE-") for p in found)


def test_a1_01_a_file_without_an_owner_or_with_two_is_a_problem(tmp_path: Path) -> None:
    root = package(tmp_path, {**BASE_FILES, "newthing/tool.py": "X = 1\n"})
    found = problems(root, virtual_policy())
    assert found == [
        "UNCLASSIFIED: newthing/__init__.py belongs to no owner of the policy",
        "UNCLASSIFIED: newthing/tool.py belongs to no owner of the policy",
    ]
    twice = virtual_policy()
    twice["owners"].append({"owner": "calc", "role": "domain", "include": ["analysis/calc.py"]})
    assert problems(package(tmp_path / "b", BASE_FILES), twice) == [
        "AMBIGUOUS: analysis/calc.py is claimed by analysis and calc"
    ]


# --------------------------------------------------------------------------- #
# A1-02 — a forbidden direction, however it is spelled
# --------------------------------------------------------------------------- #
FORBIDDEN_SPELLINGS: dict[str, tuple[str, list[str]]] = {
    "relative": (
        "from ..services.design_service import DesignService\n",
        [
            "BE-02: analysis/reach.py:1 → services/design_service.py (DesignService) [eager] — "
            "analysis (domain) → services (service)"
        ],
    ),
    "alias": (
        "import pkg.services.design_service as ds\n",
        [
            "BE-02: analysis/reach.py:1 → services/design_service.py [eager] — "
            "analysis (domain) → services (service)"
        ],
    ),
    "re-export": (
        "from pkg.services import DesignService as Svc\n",
        [
            "BE-02: analysis/reach.py:1 → services/__init__.py (DesignService) [eager] — "
            "analysis (domain) → services (service)",
            "BE-02: analysis/reach.py:1 → services/design_service.py (DesignService) [eager] — "
            "analysis (domain) → services (service), re-exported through services/__init__.py",
        ],
    ),
    "inside a function": (
        "def later():\n    from pkg.services.design_service import DesignService\n",
        [
            "BE-02: analysis/reach.py:2 → services/design_service.py (DesignService) [lazy] — "
            "analysis (domain) → services (service)"
        ],
    ),
    "the web framework": (
        "from fastapi import HTTPException\n",
        [
            "BE-02: analysis/reach.py:1 → ext:fastapi (HTTPException) [eager] — "
            "analysis (domain) imports the web framework"
        ],
    ),
}


@pytest.mark.parametrize("spelling", sorted(FORBIDDEN_SPELLINGS))
def test_a1_02_analysis_cannot_reach_the_design_service(spelling: str, tmp_path: Path) -> None:
    text, expected = FORBIDDEN_SPELLINGS[spelling]
    clean = package(tmp_path / "clean", BASE_FILES)
    assert problems(clean, virtual_policy()) == []
    planted = package(tmp_path / "planted", {**BASE_FILES, "analysis/reach.py": text})
    assert problems(planted, virtual_policy()) == expected
    # taken out again: the same checker passes
    (planted / "pkg" / "analysis" / "reach.py").unlink()
    assert problems(planted, virtual_policy()) == []


def test_a1_02_a_detour_through_another_domain_package_is_followed(tmp_path: Path) -> None:
    """``mining`` re-exports the service; ``analysis`` imports it from there."""
    root = package(
        tmp_path,
        {
            **BASE_FILES,
            "mining/__init__.py": "from pkg.services.design_service import DesignService\n",
            "analysis/reach.py": "from pkg.mining import DesignService\n",
        },
    )
    found = problems(root, virtual_policy())
    assert (
        "BE-02: analysis/reach.py:1 → services/design_service.py (DesignService) [eager] — "
        "analysis (domain) → services (service), re-exported through mining/__init__.py"
    ) in found
    assert any(
        p.startswith("BE-02: mining/__init__.py:1 → services/design_service.py") for p in found
    )


def test_a1_02_what_is_allowed_stays_allowed(tmp_path: Path) -> None:
    root = package(
        tmp_path,
        {
            **BASE_FILES,
            # domain → core and domain → domain; a type-only look upward
            "analysis/fine.py": """
                from typing import TYPE_CHECKING
                from pkg.core.models import Model
                from pkg.design import geometry
                from ..design.geometry import Ring as R

                if TYPE_CHECKING:
                    from pkg.services.design_service import DesignService
            """,
            # service → domain, API → service
            "services/reads.py": "from pkg.analysis.calc import Ring\n",
            "api/routes.py": (
                "from fastapi import APIRouter\nfrom pkg.services import DesignService\n"
            ),
        },
    )
    assert problems(root, virtual_policy()) == []
    kinds = {(e.source, e.target, e.kind) for e in mb.scan(root, "pkg").edges}
    assert ("analysis/fine.py", "services/design_service.py", "type") in kinds
    assert ("analysis/fine.py", "design/geometry.py", "eager") in kinds


def test_a1_02_the_real_tree_the_example_of_the_directive(
    policy: dict[str, Any], tmp_path: Path
) -> None:
    """``analysis/economics.py`` may keep its recorded ``ScenarioStore``
    import; the capacity queue taking the SAME store is a new violation."""
    root = copy_of_src(tmp_path)
    assert problems(root, policy) == []
    append(
        root,
        "analysis/capacity/queue.py",
        "from minegen.services.scenario_service import ScenarioStore as _Store\n",
    )
    found = problems(root, policy)
    assert len(found) == 1
    assert found[0].startswith("BE-02: analysis/capacity/queue.py:")
    assert "→ services/scenario_service.py (ScenarioStore) [eager]" in found[0]


# --------------------------------------------------------------------------- #
# A1-03 — cycles
# --------------------------------------------------------------------------- #
def test_a1_03_three_modules_that_import_each_other_on_import(tmp_path: Path) -> None:
    root = package(
        tmp_path,
        {
            "design/a.py": "from pkg.design import b\n",
            "design/b.py": "from pkg.design import c\n",
            "design/c.py": "from pkg.design import a\n",
        },
    )
    found = problems(root, virtual_policy())
    assert found[0] == (
        "CYCLE-EAGER: 3 modules import each other on import: "
        "design/a.py → design/b.py → design/c.py → design/a.py"
    )
    assert mb.cycles(mb.scan(root, "pkg"), {mb.EAGER}) == [
        ["design/a.py", "design/b.py", "design/c.py"]
    ]


def test_a1_03_a_lazy_cycle_is_a_cycle_but_not_an_import_time_one(tmp_path: Path) -> None:
    files = {
        "design/a.py": "from pkg.design import b\n",
        "design/b.py": "def later():\n    from pkg.design import a\n    return a\n",
    }
    root = package(tmp_path, files)
    found = problems(root, virtual_policy())
    assert found == ["CYCLE-NEW: 2 modules, e.g. design/a.py → design/b.py → design/a.py"]
    graph = mb.scan(root, "pkg")
    assert mb.cycles(graph, {mb.EAGER}) == [] and len(mb.cycles(graph)) == 1
    # recorded, member for member and edge for edge: it passes
    recorded = virtual_policy(
        lazyCycles=[
            {
                "members": ["design/a.py", "design/b.py"],
                "edges": [["design/a.py", "design/b.py"], ["design/b.py", "design/a.py"]],
                "reason": "test",
                "since": "test",
                "resolveWhen": "test",
            }
        ]
    )
    assert problems(root, recorded) == []
    # the lazy import moved to the top of the file: the same two files, and
    # now a cycle on import
    (root / "pkg" / "design" / "b.py").write_text("from pkg.design import a\n", encoding="utf-8")
    assert problems(root, recorded)[0].startswith("CYCLE-EAGER: 2 modules")


def test_a1_03_a_recorded_cycle_may_not_grow_or_gain_an_edge(tmp_path: Path) -> None:
    files = {
        "design/a.py": "from pkg.design import b\n",
        "design/b.py": "from pkg.design import c\n",
        "design/c.py": "def later():\n    from pkg.design import a\n",
    }
    members = ["design/a.py", "design/b.py", "design/c.py"]
    recorded = virtual_policy(
        lazyCycles=[
            {
                "members": members,
                "edges": [
                    [members[0], members[1]],
                    [members[1], members[2]],
                    [members[2], members[0]],
                ],
                "reason": "test",
                "since": "test",
                "resolveWhen": "test",
            }
        ]
    )
    root = package(tmp_path, files)
    assert problems(root, recorded) == []
    # the SAME three modules, one more edge inside
    inner = package(
        tmp_path / "inner",
        {
            **files,
            "design/b.py": (
                "from pkg.design import c\n\ndef back():\n    from pkg.design import a\n"
            ),
        },
    )
    assert problems(inner, recorded) == [
        "CYCLE-EDGE-NEW: design/b.py → design/a.py inside a recorded cycle"
    ]
    # a fourth module joins: the count of cycles is still one
    grown = package(
        tmp_path / "grown",
        {
            **files,
            "design/a.py": "from pkg.design import b\nfrom pkg.design import d\n",
            "design/d.py": "def later():\n    from pkg.design import a\n",
        },
    )
    found = problems(grown, recorded)
    assert found[0].startswith("CYCLE-GREW: 4 modules")
    assert any(p.startswith("CYCLE-GONE: the recorded cycle of design/a.py") for p in found)
    # a recorded cycle that no longer exists must leave the policy
    gone = package(tmp_path / "gone", {**files, "design/c.py": "X = 1\n"})
    assert problems(gone, recorded)[0].startswith("CYCLE-GONE:")


def test_a1_03_a_type_only_reference_is_no_cycle_and_a_self_import_is_one(tmp_path: Path) -> None:
    typed = package(
        tmp_path / "typed",
        {
            "design/a.py": "from pkg.design import b\n",
            "design/b.py": (
                "from typing import TYPE_CHECKING\n\n"
                "if TYPE_CHECKING:\n    from pkg.design import a\n"
            ),
        },
    )
    assert problems(typed, virtual_policy()) == []
    graph = mb.scan(typed, "pkg")
    assert ("design/b.py", "design/a.py", "type") in {
        (e.source, e.target, e.kind) for e in graph.edges
    }
    own = package(tmp_path / "own", {"design/a.py": "from pkg.design import a\n"})
    assert problems(own, virtual_policy())[0] == (
        "CYCLE-EAGER: 1 modules import each other on import: design/a.py → design/a.py"
    )


def test_a1_03_the_real_lazy_cycles_and_a_lazy_import_made_eager(
    policy: dict[str, Any], tmp_path: Path
) -> None:
    root = copy_of_src(tmp_path)
    graph = mb.scan(root)
    assert mb.cycles(graph, {mb.EAGER}) == []
    assert ["world/orebody.py", "world/warped_vein.py"] in mb.cycles(graph)
    # the import ``build_orebody`` makes inside the function, at the top
    append(root, "world/orebody.py", "from minegen.world import warped_vein as _eager\n")
    found = problems(root, policy)
    assert (
        "CYCLE-EAGER: 2 modules import each other on import: "
        "world/orebody.py → world/warped_vein.py → world/orebody.py"
    ) in found


# --------------------------------------------------------------------------- #
# A1-06 — exceptions are exact
# --------------------------------------------------------------------------- #
def _excepted(**over: Any) -> dict[str, Any]:
    return {
        "rule": "BE-02",
        "from": "analysis/old.py",
        "to": "services/design_service.py",
        "kind": "eager",
        "reason": "test",
        "since": "test",
        "resolveWhen": "test",
        **over,
    }


def test_a1_06_the_same_number_of_violations_somewhere_else_fails(tmp_path: Path) -> None:
    imports = "from pkg.services.design_service import DesignService\n"
    policy = virtual_policy(exceptions=[_excepted()])
    before = package(tmp_path / "before", {**BASE_FILES, "analysis/old.py": imports})
    assert problems(before, policy) == []
    # one violation removed, one added in another file: still exactly one
    after = package(
        tmp_path / "after",
        {**BASE_FILES, "analysis/old.py": "X = 1\n", "analysis/new.py": imports},
    )
    assert len(mb.violations(mb.scan(after, "pkg"), policy)) == len(
        mb.violations(mb.scan(before, "pkg"), policy)
    )
    assert problems(after, policy) == [
        "BE-02: analysis/new.py:1 → services/design_service.py (DesignService) [eager] — "
        "analysis (domain) → services (service)",
        "EXCEPTION-STALE: BE-02 analysis/old.py services/design_service.py eager matches no "
        "import any more — remove it",
    ]


def test_a1_06_an_exception_is_one_rule_one_edge_one_kind_and_named_symbols(tmp_path: Path) -> None:
    imports = "from pkg.services.design_service import DesignService\n"
    root = package(tmp_path, {**BASE_FILES, "analysis/old.py": imports})
    narrowed = virtual_policy(exceptions=[_excepted(symbols=["DesignService"])])
    assert problems(root, narrowed) == []
    # another name from the same file is not covered
    more = package(
        tmp_path / "more",
        {
            **BASE_FILES,
            "services/design_service.py": "class DesignService:\n    pass\n\nOTHER = 1\n",
            "analysis/old.py": "from pkg.services.design_service import DesignService, OTHER\n",
        },
    )
    assert problems(more, narrowed) == [
        "BE-02: analysis/old.py:1 → services/design_service.py (OTHER) [eager] — "
        "analysis (domain) → services (service) — the exception covers ['DesignService'] only"
    ]
    # the same two files, the import now inside a function: another kind
    lazy = package(
        tmp_path / "lazy",
        {**BASE_FILES, "analysis/old.py": "def f():\n    " + imports},
    )
    found = problems(lazy, virtual_policy(exceptions=[_excepted()]))
    assert any("[lazy]" in p and p.startswith("BE-02: analysis/old.py:2") for p in found)
    assert any(p.startswith("EXCEPTION-STALE: BE-02 analysis/old.py") for p in found)


def test_a1_06_a_duplicate_a_typo_an_unknown_rule_and_a_missing_reason(tmp_path: Path) -> None:
    root = package(
        tmp_path,
        {
            **BASE_FILES,
            "analysis/old.py": "from pkg.services.design_service import DesignService\n",
        },
    )
    assert problems(root, virtual_policy(exceptions=[_excepted(), _excepted()])) == [
        "EXCEPTION-DUPLICATE: BE-02 analysis/old.py services/design_service.py eager"
    ]
    typo = problems(root, virtual_policy(exceptions=[_excepted(**{"from": "analysis/odl.py"})]))
    assert "EXCEPTION-NO-SUCH-FILE: BE-02 analysis/odl.py services/design_service.py eager " in (
        typo[0] + " "
    )
    assert any(p.startswith("BE-02: analysis/old.py:1") for p in typo)
    assert any(p.startswith("EXCEPTION-STALE: BE-02 analysis/odl.py") for p in typo)
    unknown = problems(root, virtual_policy(exceptions=[_excepted(rule="BE-99")]))
    assert (
        unknown[0]
        == "EXCEPTION-UNKNOWN-RULE: BE-99 analysis/old.py services/design_service.py eager"
    )
    silent = problems(root, virtual_policy(exceptions=[_excepted(reason=" ")]))
    assert silent == [
        "EXCEPTION-INCOMPLETE: BE-02 analysis/old.py services/design_service.py eager has no reason"
    ]


def test_a1_06_on_the_real_policy_a_removed_import_leaves_a_stale_exception(
    policy: dict[str, Any], tmp_path: Path
) -> None:
    root = copy_of_src(tmp_path)
    store = root / "minegen" / "results" / "store.py"
    text = store.read_text(encoding="utf-8")
    line = "from minegen.services.scenario_service import ScenarioStore\n"
    assert text.count(line) == 1
    store.write_text(text.replace(line, "ScenarioStore = object\n"), encoding="utf-8")
    found = problems(root, policy)
    assert (
        "EXCEPTION-STALE: BE-04 results/store.py services/scenario_service.py eager matches no "
        "import any more — remove it"
    ) in found
    # … and one exception fewer is not made up by one more of another rule
    fewer = deepcopy(policy)
    fewer["exceptions"] = [x for x in fewer["exceptions"] if x["from"] != "results/store.py"]
    assert not any(p.startswith(("EXCEPTION", "BE-")) for p in problems(root, fewer))


# --------------------------------------------------------------------------- #
# A1-07 — who may reach a write
# --------------------------------------------------------------------------- #
def _unauthorized(found: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in found:
        if p.startswith("WRITE-UNAUTHORIZED: "):
            name, chain = p[len("WRITE-UNAUTHORIZED: ") :].split(" reaches a write or a deletion: ")
            out[name] = chain
    return out


def test_a1_07_the_calculation_calling_write_economics_under_an_alias(
    policy: dict[str, Any], tmp_path: Path
) -> None:
    root = copy_of_src(tmp_path)
    append(
        root,
        "analysis/sensitivity.py",
        """
        from minegen.analysis.economics import write_economics as _keep


        def remember(store, scenario_id, config):
            return _keep(store, scenario_id, config)
        """,
    )
    found = problems(root, policy)
    assert set(_unauthorized(found)) == {"analysis/sensitivity.py::remember"}
    chain = _unauthorized(found)["analysis/sensitivity.py::remember"]
    assert chain.startswith("analysis/economics.py::write_economics line ")
    assert "publish_text() line" in chain
    # the calculator is inside the evaluation boundary too: the import and the
    # call are each named by EV-01, and nothing else is reported
    imported, called = sorted(p for p in found if p.startswith("EV-01: "))
    assert imported.startswith("EV-01: analysis/sensitivity.py:")
    assert imported.endswith(
        " imports analysis/economics.py (write_economics) [eager] — "
        "analysis/economics.py::write_economics reads or writes the store"
    )
    assert called == (
        "EV-01: analysis/sensitivity.py::remember → analysis/economics.py::write_economics — "
        "analysis/economics.py::write_economics reads or writes the store"
    )
    assert len(found) == 3


def test_a1_07_a_new_function_of_the_same_module_publishing_or_deleting(
    policy: dict[str, Any], tmp_path: Path
) -> None:
    root = copy_of_src(tmp_path)
    append(
        root,
        "analysis/economics.py",
        """
        def export_copy(path, config):
            publish_text(path, canonical_json(config))


        def forget(store, scenario_id):
            economics_path(store, scenario_id).unlink()
        """,
    )
    found = _unauthorized(problems(root, policy))
    assert set(found) == {"analysis/economics.py::export_copy", "analysis/economics.py::forget"}
    assert found["analysis/economics.py::export_copy"].startswith("publish_text() line ")
    assert found["analysis/economics.py::forget"].startswith(
        "economics_path(store, scenario_id).unlink() line "
    )


def test_a1_07_a_local_wrapper_and_a_receiver_of_a_declared_class(
    policy: dict[str, Any], tmp_path: Path
) -> None:
    root = copy_of_src(tmp_path)
    append(
        root,
        "analysis/capacity/builder.py",
        """
        from minegen.analysis.economics import write_economics
        from minegen.services.scenario_service import ScenarioStore


        def _persist(store, scenario_id, config):
            write_economics(store, scenario_id, config)


        def evaluate_and_keep(store, scenario_id, config):
            _persist(store, scenario_id, config)


        def reset(store: ScenarioStore, scenario_id: str) -> None:
            store.clear_derived(scenario_id)


        class Keeper:
            def __init__(self, store: ScenarioStore) -> None:
                self.store = store

            def drop(self, scenario_id: str) -> None:
                self.store.delete(scenario_id)
        """,
    )
    found = problems(root, policy)
    names = set(_unauthorized(found))
    assert names == {
        "analysis/capacity/builder.py::_persist",
        "analysis/capacity/builder.py::evaluate_and_keep",
        "analysis/capacity/builder.py::reset",
        "analysis/capacity/builder.py::Keeper.drop",
    }
    wrapped = _unauthorized(found)["analysis/capacity/builder.py::evaluate_and_keep"]
    assert wrapped.startswith("analysis/capacity/builder.py::_persist line ")
    # the import of the store is a direction violation of its own, by its rule
    assert any(p.startswith("BE-02: analysis/capacity/builder.py:") for p in found)


def test_a1_07_using_a_rate_and_editing_the_assumptions_stay_allowed(
    policy: dict[str, Any], tmp_path: Path
) -> None:
    root = copy_of_src(tmp_path)
    append(
        root,
        "analysis/capacity/builder.py",
        """
        from minegen.analysis.economics import production_rate as _rate


        def rate_of(config, method):
            return _rate(config, method)
        """,
    )
    # reading the module that also DEFINES the writer is not a write
    assert problems(root, policy) == []


def test_a1_07_an_authority_that_no_longer_writes_must_leave_the_table(
    policy: dict[str, Any], tmp_path: Path
) -> None:
    root = copy_of_src(tmp_path)
    service = root / "minegen" / "services" / "analysis_service.py"
    text = service.read_text(encoding="utf-8")
    call = "revision = write_economics(self.store, scenario_id, config)"
    assert text.count(call) == 1
    service.write_text(text.replace(call, 'revision = "unchanged"'), encoding="utf-8")
    assert problems(root, policy) == [
        "WRITE-STALE: api/analysis.py::put_economics_config no longer reaches a write — remove it",
        "WRITE-STALE: services/analysis_service.py::AnalysisService.put_economics_config no "
        "longer reaches a write — remove it",
    ]


def test_a1_07_what_the_static_scan_does_not_follow(tmp_path: Path) -> None:
    """Said, not hidden: a receiver without a declared class and a function
    passed as a value are not followed — the no-change tests cover them."""
    root = package(
        tmp_path,
        {
            "core/publication.py": "def publish_text(path, text):\n    pass\n",
            "services/store.py": """
                from pkg.core.publication import publish_text


                class Store:
                    def save(self, path):
                        publish_text(path, "x")
            """,
            "services/uses.py": """
                from pkg.services.store import Store


                def typed(store: Store, path):
                    store.save(path)


                def untyped(store, path):
                    store.save(path)


                def pointer(store: Store, path):
                    action = store.save
                    action(path)


                def from_a_container(stores, path):
                    stores["a"].save(path)
            """,
        },
    )
    found = {w.function for w in mb.writers(mb.scan(root, "pkg"), virtual_policy())}
    assert found == {"services/store.py::Store.save", "services/uses.py::typed"}


# --------------------------------------------------------------------------- #
# EV-01 — the evaluation boundary (the directive's rule for the integration)
# --------------------------------------------------------------------------- #
def _ev(found: list[str]) -> list[str]:
    return [p for p in found if p.startswith("EV-01: ")]


EVALUATION = {
    "modules": ["analysis/evaluation.py"],
    "forbidden": ["api/**", "services/**", "core/publication.py"],
    "forbiddenSymbols": {"analysis/economics.py": ["observe", "save"]},
    "reason": "calculates from the data it is handed",
}

#: a virtual analysis package: models and a rate beside a read and a write of
#: the store in ONE module, as ``analysis/economics.py`` really is
EVALUATION_FILES = {
    "core/publication.py": "def publish_text(path, text):\n    pass\n",
    "services/store.py": """
        class Store:
            def path(self, scenario_id):
                return scenario_id
    """,
    "analysis/economics.py": """
        from pkg.core.publication import publish_text
        from pkg.services.store import Store


        def rate(config):
            return config["rate"]


        def observe(store: Store, scenario_id):
            return store.path(scenario_id).read_bytes()


        def save(store: Store, scenario_id, text):
            publish_text(store.path(scenario_id), text)
    """,
    "analysis/calculator.py": """
        from pkg.analysis.economics import rate


        def npv(inputs, factor):
            return rate(inputs) * factor
    """,
}
EVALUATION_BASE = {
    "exceptions": [
        {
            "rule": "BE-02",
            "from": "analysis/economics.py",
            "to": "services/store.py",
            "kind": "eager",
            "reason": "the virtual twin of the recorded exception",
            "since": "virtual",
            "resolveWhen": "never (a fixture)",
        }
    ],
    "writeAuthority": [
        {
            "file": "analysis/economics.py",
            "functions": ["save"],
            "target": "economics.json",
            "reason": "the assumption document",
        }
    ],
    "evaluation": EVALUATION,
}


def _evaluation_root(tmp_path: Path, evaluation: str, **extra: str) -> Path:
    return package(tmp_path, {**EVALUATION_FILES, "analysis/evaluation.py": evaluation, **extra})


def test_ev_01_an_evaluation_that_uses_what_it_is_handed_passes(tmp_path: Path) -> None:
    root = _evaluation_root(
        tmp_path,
        """
        from pkg.analysis.calculator import npv
        from pkg.analysis.economics import rate


        def evaluate_case(snapshot, factor):
            return npv(snapshot, factor) + rate(snapshot)
        """,
    )
    # the module beside it holds a read and a write of the store: importing a
    # RATE from it is neither
    assert problems(root, virtual_policy(**EVALUATION_BASE)) == []


@pytest.mark.parametrize(
    ("evaluation", "expected"),
    [
        pytest.param(
            """
            from pkg.services.store import Store


            def evaluate_case(snapshot, factor):
                return Store().path(snapshot)
            """,
            [
                "EV-01: analysis/evaluation.py::evaluate_case → services/store.py::Store.path — "
                "services/store.py is storage, service, API or application code",
                "EV-01: analysis/evaluation.py:2 imports services/store.py (Store) [eager] — "
                "services/store.py is storage, service, API or application code",
            ],
            id="the store, imported and called",
        ),
        pytest.param(
            """
            from typing import TYPE_CHECKING

            if TYPE_CHECKING:
                from pkg.services.store import Store


            def evaluate_case(snapshot: "Store", factor):
                return factor
            """,
            [
                "EV-01: analysis/evaluation.py:5 imports services/store.py (Store) [type] — "
                "services/store.py is storage, service, API or application code",
            ],
            id="the store as a type only",
        ),
        pytest.param(
            """
            import pkg.analysis.economics as assumptions


            def evaluate_case(snapshot, factor):
                return assumptions.observe(snapshot.store, snapshot.scenario_id)
            """,
            [
                "EV-01: analysis/evaluation.py::evaluate_case → analysis/economics.py::observe — "
                "analysis/economics.py::observe reads or writes the store",
            ],
            id="the read of the assumptions through a module alias",
        ),
        pytest.param(
            """
            from pkg.analysis.economics import save as _keep


            def _remember(snapshot, text):
                _keep(snapshot.store, snapshot.scenario_id, text)


            def evaluate_case(snapshot, factor):
                _remember(snapshot, str(factor))
                return factor
            """,
            [
                "EV-01: analysis/evaluation.py::_remember → analysis/economics.py::save — "
                "analysis/economics.py::save reads or writes the store",
                "EV-01: analysis/evaluation.py::evaluate_case → analysis/evaluation.py::_remember "
                "→ analysis/economics.py::save — analysis/economics.py::save reads or writes the "
                "store",
                "EV-01: analysis/evaluation.py:2 imports analysis/economics.py (save) [eager] — "
                "analysis/economics.py::save reads or writes the store",
            ],
            id="the write of the assumptions through an alias and a local wrapper",
        ),
        pytest.param(
            """
            import json
            from pathlib import Path


            def _cached(scenario_id):
                with open(f"/tmp/{scenario_id}.json") as handle:
                    return json.load(handle)


            def evaluate_case(snapshot, factor):
                if Path(snapshot).exists():
                    return _cached(snapshot)
                return factor
            """,
            [
                "EV-01: analysis/evaluation.py::_cached calls json.load() at "
                "analysis/evaluation.py:8 — file-system access from the evaluation",
                "EV-01: analysis/evaluation.py::_cached calls open() at "
                "analysis/evaluation.py:7 — file-system access from the evaluation",
                "EV-01: analysis/evaluation.py::evaluate_case calls Path(snapshot).exists() at "
                "analysis/evaluation.py:12 — file-system access from the evaluation",
                "EV-01: analysis/evaluation.py::evaluate_case → analysis/evaluation.py::_cached "
                "calls json.load() at analysis/evaluation.py:8 — file-system access from the "
                "evaluation",
                "EV-01: analysis/evaluation.py::evaluate_case → analysis/evaluation.py::_cached "
                "calls open() at analysis/evaluation.py:7 — file-system access from the evaluation",
            ],
            id="a file of its own",
        ),
    ],
)
def test_ev_01_the_evaluation_may_not_touch_the_store_or_a_file(
    evaluation: str, expected: list[str], tmp_path: Path
) -> None:
    root = _evaluation_root(tmp_path, evaluation)
    found = problems(root, virtual_policy(**EVALUATION_BASE))
    assert _ev(found) == sorted(expected)
    # taken out again, the same tree passes
    (root / "pkg" / "analysis" / "evaluation.py").write_text(
        "def evaluate_case(snapshot, factor):\n    return factor\n", encoding="utf-8"
    )
    assert problems(root, virtual_policy(**EVALUATION_BASE)) == []


def test_ev_01_a_file_read_two_calls_away_in_another_module_is_followed(tmp_path: Path) -> None:
    root = _evaluation_root(
        tmp_path,
        """
        from pkg.mining.plan import cycle_of


        def evaluate_case(snapshot, factor):
            return cycle_of(snapshot) * factor
        """,
        **{
            "mining/plan.py": """
                from pkg.mining.cache import load_cycle


                def cycle_of(production):
                    return load_cycle(production["id"])
            """,
            "mining/cache.py": """
                from pathlib import Path


                def load_cycle(key):
                    return Path(key).read_text()
            """,
        },
    )
    assert _ev(problems(root, virtual_policy(**EVALUATION_BASE))) == [
        "EV-01: analysis/evaluation.py::evaluate_case → mining/plan.py::cycle_of → "
        "mining/cache.py::load_cycle calls Path(key).read_text() at mining/cache.py:6 — "
        "file-system access from the evaluation"
    ]


def test_ev_01_has_no_exception_and_its_policy_is_checked(tmp_path: Path) -> None:
    root = _evaluation_root(
        tmp_path,
        """
        from pkg.services.store import Store


        def evaluate_case(snapshot, factor):
            return factor
        """,
    )
    excepted = deepcopy(EVALUATION_BASE)
    excepted["exceptions"].append(
        {
            "rule": "EV-01",
            "from": "analysis/evaluation.py",
            "to": "services/store.py",
            "kind": "eager",
            "reason": "an attempt to except the evaluation boundary",
            "since": "virtual",
            "resolveWhen": "never",
        }
    )
    found = problems(root, virtual_policy(**excepted))
    assert "EXCEPTION-UNKNOWN-RULE: EV-01 analysis/evaluation.py services/store.py eager" in found
    assert len(_ev(found)) == 1  # still reported
    broken = deepcopy(EVALUATION_BASE)
    broken["evaluation"] = {
        "modules": ["analysis/evaluate.py"],
        "forbidden": ["services/**"],
        "forbiddenSymbols": {"analysis/economy.py": ["save"]},
        "reason": " ",
    }
    assert [p for p in problems(root, virtual_policy(**broken)) if p.startswith("POLICY: ")] == [
        "POLICY: evaluation forbiddenSymbols names a missing file, analysis/economy.py",
        "POLICY: evaluation module analysis/evaluate.py does not exist",
        "POLICY: the evaluation boundary has no reason",
    ]


def test_ev_01_the_real_calculators_reach_no_store_and_no_file(
    policy: dict[str, Any], real: mb.Report, tmp_path: Path
) -> None:
    boundary = policy["evaluation"]
    assert boundary["modules"] == sorted(boundary["modules"])
    assert mb.evaluation_problems(real.graph, policy) == []
    # "nothing found" is said about a real walk: the in-memory reschedule and
    # the consistency checks are followed into their own packages
    reached = set(real.evaluation)
    assert {
        "analysis/sensitivity.py::evaluate_what_if",
        "analysis/builder.py::economics_ledger",
        "analysis/economics.py::production_rate",
        "analysis/integrity.py::verify_timeline",
        "scheduling/builder.py::MineTimelineBuilder.build",
        "mining/methods/fill_cycle_contract.py::expected_panel_lift_tasks",
    } <= reached
    assert not reached & {
        "analysis/economics.py::observe_economics",
        "analysis/economics.py::write_economics",
        "analysis/economics.py::economics_path",
    }
    assert not any(name.startswith(("services/", "api/", "core/publication")) for name in reached)
    # the three functions of analysis/economics.py that touch economics.json
    # are exactly the ones the boundary names: a fourth would be unguarded
    touching = {
        w.function.split("::")[1]
        for w in real.writers
        if w.function.startswith("analysis/economics.py::")
    }
    reading = {
        function
        for function, calls in real.graph.calls["analysis/economics.py"].items()
        if any(mb.file_access(c) for c in calls)
    }
    assert touching | reading | {"economics_path"} == set(
        boundary["forbiddenSymbols"]["analysis/economics.py"]
    )
    # the directive's example: the capacity builder may use the production
    # rate, and may not come to write the assumptions
    root = copy_of_src(tmp_path)
    append(
        root,
        "analysis/capacity/builder.py",
        """
        from minegen.analysis import economics as _assumptions


        def priced(store, scenario_id, config, method):
            rate = _assumptions.production_rate(config, method)
            _assumptions.write_economics(store, scenario_id, config)
            return rate
        """,
    )
    found = problems(root, policy)
    assert _ev(found) == [
        "EV-01: analysis/capacity/builder.py::priced → analysis/economics.py::write_economics — "
        "analysis/economics.py::write_economics reads or writes the store"
    ]
    assert set(_unauthorized(found)) == {"analysis/capacity/builder.py::priced"}


# --------------------------------------------------------------------------- #
# BE-05 (A1-08, backend half) — experiments and optimizers that do not exist yet
# --------------------------------------------------------------------------- #
#: BE-05, for a name taken through the public evaluation entry that its
#: ``__all__`` does not list (R4: the list is the one criterion)
NOT_PUBLIC = "not a public name of the evaluation entry (not in its __all__)"
ENGINES: dict[str, str] = {
    **BASE_FILES,
    "analysis/evaluation.py": (
        '__all__ = ["evaluate_case"]\n\n\n'
        "def evaluate_case(snapshot, factors):\n    return 0\n\n\ndef _internal():\n    return 1\n"
    ),
    "analysis/private.py": "def inner():\n    return 2\n",
    "services/store.py": "class Store:\n    pass\n",
    "experiments/run.py": (
        "from pkg.analysis.evaluation import evaluate_case\n\n\n"
        "def run_experiment(snapshot, factors):\n    return evaluate_case(snapshot, factors)\n"
    ),
    "optimization/search.py": "from pkg.experiments.run import run_experiment\n",
}
PUBLIC = {"publicEvaluation": ["analysis/evaluation.py"]}


def test_be_05_an_experiment_through_the_public_entry_and_an_optimizer_through_it(
    tmp_path: Path,
) -> None:
    assert problems(package(tmp_path, ENGINES), virtual_policy(**PUBLIC)) == []


@pytest.mark.parametrize(
    ("file", "text", "expected"),
    [
        (
            "experiments/run.py",
            "from pkg.services.store import Store\n",
            "BE-05: experiments/run.py:1 → services/store.py (Store) [eager] — "
            "experiments (experiment) → services (service)",
        ),
        (
            "experiments/run.py",
            "from pkg.design.geometry import Ring\n",
            "BE-05: experiments/run.py:1 → design/geometry.py (Ring) [eager] — "
            "experiments (experiment) → design (domain)",
        ),
        (
            "experiments/run.py",
            "from pkg.analysis.private import inner\n",
            "BE-05: experiments/run.py:1 → analysis/private.py (inner) [eager] — "
            "experiments (experiment) → analysis (domain)",
        ),
        (
            "experiments/run.py",
            "from pkg.analysis.evaluation import _internal\n",
            "BE-05: experiments/run.py:1 → analysis/evaluation.py (_internal) [eager] — "
            + NOT_PUBLIC,
        ),
        (
            "optimization/search.py",
            "from pkg.analysis.evaluation import evaluate_case\n",
            "BE-05: optimization/search.py:1 → analysis/evaluation.py (evaluate_case) [eager] — "
            "optimization (optimization) → analysis (domain)",
        ),
        (
            # … and the same engine function taken THROUGH the experiment module
            "optimization/search.py",
            "from pkg.experiments.run import evaluate_case\n",
            "BE-05: optimization/search.py:1 → analysis/evaluation.py (evaluate_case) [eager] — "
            "optimization (optimization) → analysis (domain), re-exported through "
            "experiments/run.py",
        ),
        (
            "design/geometry.py",
            "from pkg.core.models import Model\nfrom pkg.experiments import run\n\n"
            "class Ring(Model):\n    pass\n",
            "BE-02: design/geometry.py:2 → experiments/run.py (run) [eager] — "
            "design (domain) → experiments (experiment)",
        ),
    ],
)
def test_be_05_what_an_experiment_an_optimizer_and_an_engine_may_not_do(
    file: str, text: str, expected: str, tmp_path: Path
) -> None:
    found = problems(package(tmp_path, {**ENGINES, file: text}), virtual_policy(**PUBLIC))
    assert expected in found
    assert all(p.startswith(("BE-05", "BE-02")) for p in found), found


def test_be_05_a_name_the_public_entry_re_exports_is_part_of_its_contract(tmp_path: Path) -> None:
    files = {
        **ENGINES,
        "analysis/calculator.py": "class Factors:\n    pass\n\n\ndef _scaled():\n    return 1\n",
        "analysis/evaluation.py": (
            "from pkg.analysis.calculator import Factors, _scaled\n\n"
            '__all__ = ["Factors", "evaluate_case"]\n\n\n'
            "def evaluate_case(snapshot, factors):\n    return _scaled()\n"
        ),
    }
    through_the_entry = "from pkg.analysis.evaluation import Factors, evaluate_case\n"
    root = package(tmp_path / "entry", {**files, "experiments/run.py": through_the_entry})
    assert problems(root, virtual_policy(**PUBLIC)) == []
    # the same type taken from the module that defines it is the engine's
    # inside, and a name the entry does not list is not public through it:
    # refused at the entry, and where it really lives
    direct = package(
        tmp_path / "direct",
        {**files, "experiments/run.py": "from pkg.analysis.calculator import Factors\n"},
    )
    assert problems(direct, virtual_policy(**PUBLIC)) == [
        "BE-05: experiments/run.py:1 → analysis/calculator.py (Factors) [eager] — "
        "experiments (experiment) → analysis (domain)"
    ]
    private = package(
        tmp_path / "private",
        {**files, "experiments/run.py": "from pkg.analysis.evaluation import _scaled\n"},
    )
    assert problems(private, virtual_policy(**PUBLIC)) == [
        "BE-05: experiments/run.py:1 → analysis/calculator.py (_scaled) [eager] — "
        "experiments (experiment) → analysis (domain), re-exported through "
        "analysis/evaluation.py",
        "BE-05: experiments/run.py:1 → analysis/evaluation.py (_scaled) [eager] — " + NOT_PUBLIC,
    ]


def test_be_05_the_public_entry_must_exist(tmp_path: Path) -> None:
    found = problems(
        package(tmp_path, ENGINES), virtual_policy(publicEvaluation=["analysis/nowhere.py"])
    )
    assert "POLICY: public evaluation entry analysis/nowhere.py does not exist" in found


# --------------------------------------------------------------------------- #
# A2-12 — the REAL evaluation entry: inside the boundary, and the one door
# --------------------------------------------------------------------------- #
ENTRY = "analysis/evaluation.py"
#: Phase 24 (rule 237): the experiment store has its own writers — in these
#: files and nowhere else. The 80 of the tree before it are the same 80.
#: Phase 24C (rule 238) added the fourth file: the private roots design runs
#: work in have their own writers too, and they write nowhere else.
EXPERIMENT_FILES = (
    "api/experiments.py",
    "services/experiment_design.py",
    "services/experiment_service.py",
    "services/experiment_store.py",
)
#: … and the application's lifespan, which starts and stops that service
LIFESPAN = "main.py::create_app.lifespan"


def _writers_before_experiments(report: mb.Report) -> list[mb.Writer]:
    return [
        w
        for w in report.writers
        if w.function.split("::")[0] not in EXPERIMENT_FILES and w.function != LIFESPAN
    ]


def test_a2_12_the_real_entry_is_public_inside_the_boundary_and_needed_no_exception(
    policy: dict[str, Any], real: mb.Report
) -> None:
    assert policy["publicEvaluation"] == [ENTRY]
    assert ENTRY in policy["evaluation"]["modules"]
    assert real.problems == []
    # what A2 added is held against what A1 recorded: the same six exceptions,
    # four cycles and eighty writers — none of them names the new module.
    # Phase 24 added twenty writers of the experiment store beside them, and
    # the lifespan that starts the service; Phase 24C five more — the four of
    # the private roots of design runs and the definition of a design
    # experiment
    assert len(policy["exceptions"]) == 6 and len(policy["lazyCycles"]) == 4
    assert len(_writers_before_experiments(real)) == 80 and len(real.writers) == 106
    named = json.dumps([policy["exceptions"], policy["lazyCycles"], policy["writeAuthority"]])
    assert ENTRY not in named
    assert not any(v.source == ENTRY or v.target == ENTRY for v in real.violations)
    # it imports the calculator, the result models and TWO helpers of the
    # economics module — the canonical text of a configuration and the content
    # revision that is its hash, not its storage — and (R1: a record is
    # compared with the inputs by file name) the NAMES of the artifacts
    imported = {
        (e.target, e.symbol, e.kind)
        for e in real.graph.edges
        if e.source == ENTRY and e.internal and e.how != "package"
    }
    assert {target for target, _symbol, _kind in imported} == {
        "analysis/economics.py",
        "analysis/models.py",
        "analysis/sensitivity.py",
        "core/artifacts.py",
    }
    assert {symbol for target, symbol, _k in imported if target == "analysis/economics.py"} == {
        "canonical_json",
        "config_revision",
    }
    names = {symbol for target, symbol, _k in imported if target == "core/artifacts.py"}
    assert names and all(name.isupper() and name.endswith("_ARTIFACT") for name in names)
    assert real.graph.calls.get("core/artifacts.py", {}) == {}  # constants: nothing is called
    assert {kind for _t, _s, kind in imported} == {"eager"}
    # and what it calls is the existing calculator, down to the scheduler
    reached = set(real.evaluation)
    assert {
        f"{ENTRY}::evaluate_case",
        f"{ENTRY}::evaluate_sensitivity",
        "analysis/sensitivity.py::evaluate_what_if",
        "analysis/sensitivity.py::build_sensitivity",
        "analysis/sensitivity.py::verified_base",
        "scheduling/builder.py::MineTimelineBuilder.build",
    } <= reached
    # the capture is the service's, and it is not a writer
    writing = {w.function for w in real.writers}
    assert "services/analysis_service.py::AnalysisService.capture_evaluation" not in writing
    assert "services/scenario_service.py::ScenarioStore.read_bound" not in writing
    assert "services/scenario_service.py::ScenarioStore.get" in writing  # the read that migrates


@pytest.mark.parametrize(
    ("planted", "expected"),
    [
        pytest.param(
            """
            from minegen.services.scenario_service import ScenarioStore


            def refresh(snapshot: EvaluationSnapshot, store: ScenarioStore) -> WhatIfOutcome:
                store.get(snapshot.scenario_id)
                return evaluate_case(snapshot, WhatIfFactors())
            """,
            [
                "BE-02: {entry}:{line} → services/scenario_service.py (ScenarioStore) [eager] — "
                "analysis (domain) → services (service)",
                "EV-01: {entry}::refresh → services/scenario_service.py::ScenarioStore.get — "
                "services/scenario_service.py is storage, service, API or application code",
                "EV-01: {entry}:{line} imports services/scenario_service.py (ScenarioStore) "
                "[eager] — services/scenario_service.py is storage, service, API or application "
                "code",
            ],
            id="the scenario store",
        ),
        pytest.param(
            """
            def reader_of(store: object) -> object:
                from minegen.services.artifact_reader import ArtifactReader

                return ArtifactReader(store)
            """,
            [
                "BE-02: {entry}:{line} → services/artifact_reader.py (ArtifactReader) [lazy] — "
                "analysis (domain) → services (service)",
                "EV-01: {entry}::reader_of → services/artifact_reader.py::ArtifactReader.__init__ "
                "— services/artifact_reader.py is storage, service, API or application code",
                "EV-01: {entry}:{line} imports services/artifact_reader.py (ArtifactReader) "
                "[lazy] — services/artifact_reader.py is storage, service, API or application "
                "code",
            ],
            id="the artifact reader, imported on demand",
        ),
        pytest.param(
            """
            from typing import TYPE_CHECKING

            if TYPE_CHECKING:
                from minegen.services.analysis_service import AnalysisService
            """,
            [
                "EV-01: {entry}:{line} imports services/analysis_service.py (AnalysisService) "
                "[type] — services/analysis_service.py is storage, service, API or application "
                "code",
            ],
            id="the capturing service, as a type only",
        ),
        pytest.param(
            """
            from minegen.analysis import economics as _assumptions


            def current_assumptions(snapshot: EvaluationSnapshot, store: Any) -> object:
                return _assumptions.observe_economics(store, snapshot.scenario_id).config
            """,
            [
                "EV-01: {entry}::current_assumptions → analysis/economics.py::observe_economics — "
                "analysis/economics.py::observe_economics reads or writes the store",
            ],
            id="the assumptions read again, through a module alias",
        ),
        pytest.param(
            """
            def cached(snapshot: EvaluationSnapshot) -> object:
                with open(f"/tmp/{snapshot.scenario_id}.json", encoding="utf-8") as handle:
                    return json.load(handle)
            """,
            [
                "EV-01: {entry}::cached calls json.load() at {entry}:{after} — file-system "
                "access from the evaluation",
                "EV-01: {entry}::cached calls open() at {entry}:{line} — file-system access "
                "from the evaluation",
            ],
            id="a file of its own",
        ),
        pytest.param(
            """
            from minegen.api.deps import get_analysis_service


            def live(snapshot: EvaluationSnapshot) -> object:
                return get_analysis_service().what_if(snapshot.scenario_id, WhatIfFactors())
            """,
            [
                "BE-02: {entry}:{line} → api/deps.py (get_analysis_service) [eager] — "
                "analysis (domain) → composition (composition)",
                "EV-01: {entry}::live → api/deps.py::get_analysis_service — api/deps.py is "
                "storage, service, API or application code",
                # followed through the provider's declared return type
                "EV-01: {entry}::live → services/analysis_service.py::AnalysisService.what_if — "
                "services/analysis_service.py is storage, service, API or application code",
                "EV-01: {entry}:{line} imports api/deps.py (get_analysis_service) [eager] — "
                "api/deps.py is storage, service, API or application code",
            ],
            id="the live service through the composition root",
        ),
    ],
)
def test_a2_12_a_forbidden_access_planted_in_the_real_entry_fails(
    policy: dict[str, Any], tmp_path: Path, planted: str, expected: list[str]
) -> None:
    root = copy_of_src(tmp_path)
    path = root / "minegen" / ENTRY
    before = len(path.read_text(encoding="utf-8").splitlines())
    append(root, ENTRY, planted)
    text = path.read_text(encoding="utf-8").splitlines()
    forbidden = ("minegen.services", "minegen.api", "open(", "observe_economics(")
    line = next(i for i in range(before, len(text)) if any(f in text[i] for f in forbidden)) + 1
    found = problems(root, policy)
    wanted = sorted(e.format(entry=ENTRY, line=line, after=line + 1) for e in expected)
    assert [p for p in found if p.startswith(("BE-02", "EV-01"))] == wanted, found
    # an import of the composition root from below also closes an import-time
    # cycle, which is reported as that; nothing else is
    rest = [p for p in found if p not in wanted]
    assert all(p.startswith("CYCLE-") for p in rest), rest
    assert bool(rest) is ("minegen.api.deps" in planted), rest
    # the copy without the planted lines is the tree that passes
    path.write_text("\n".join(text[:before]) + "\n", encoding="utf-8")
    assert problems(root, policy) == []


def test_a2_12_an_experiment_uses_the_real_entry_and_nothing_behind_it(
    policy: dict[str, Any], tmp_path: Path
) -> None:
    root = copy_of_src(tmp_path)
    experiments = root / "minegen" / "experiments"
    experiments.mkdir(exist_ok=True)  # the package exists since Phase 24
    (experiments / "__init__.py").write_text("", encoding="utf-8")
    run = experiments / "run.py"
    allowed = dedent(
        """
        from minegen.analysis.evaluation import (
            EvaluationSnapshot,
            SensitivityPayload,
            WhatIfFactors,
            WhatIfOutcome,
            evaluate_case,
            evaluate_sensitivity,
        )
        from minegen.core.models import ApiModel


        class Compared(ApiModel):
            base: WhatIfOutcome
            faster: WhatIfOutcome


        def base_and_d120(snapshot: EvaluationSnapshot) -> Compared:
            return Compared(
                base=evaluate_case(snapshot, WhatIfFactors()),
                faster=evaluate_case(snapshot, WhatIfFactors(development_rate=1.2)),
            )


        def grid(snapshot: EvaluationSnapshot) -> SensitivityPayload:
            return evaluate_sensitivity(snapshot)
        """
    )
    run.write_text(allowed, encoding="utf-8")
    # the experiment that will exist in 24A passes today, with NO new exception
    assert problems(root, policy) == []

    for extra, expected in (
        (
            "from minegen.analysis.sensitivity import evaluate_what_if\n",
            "BE-05: experiments/run.py:{n} → analysis/sensitivity.py (evaluate_what_if) [eager] — "
            "experiments (experiment) → analysis (domain)",
        ),
        (
            "from minegen.analysis.evaluation import _content_id\n",
            "BE-05: experiments/run.py:{n} → analysis/evaluation.py (_content_id) [eager] — "
            + NOT_PUBLIC,
        ),
        (
            "from minegen.services.analysis_service import AnalysisService\n",
            "BE-05: experiments/run.py:{n} → services/analysis_service.py (AnalysisService) "
            "[eager] — experiments (experiment) → services (service)",
        ),
        (
            "from minegen.scheduling.builder import MineTimelineBuilder\n",
            "BE-05: experiments/run.py:{n} → scheduling/builder.py (MineTimelineBuilder) [eager] — "
            "experiments (experiment) → scheduling (domain)",
        ),
        (
            "from minegen.services.scenario_service import ScenarioStore\n",
            "BE-05: experiments/run.py:{n} → services/scenario_service.py (ScenarioStore) [eager] "
            "— experiments (experiment) → services (service)",
        ),
    ):
        run.write_text(allowed + extra, encoding="utf-8")
        n = len((allowed + extra).splitlines())
        assert problems(root, policy) == [expected.format(n=n)], extra
    # and the engines may not come to know the experiments
    run.write_text(allowed, encoding="utf-8")
    append(root, "analysis/sensitivity.py", "from minegen.experiments.run import grid as _grid\n")
    found = problems(root, policy)
    assert any(
        p.startswith("BE-02: analysis/sensitivity.py:")
        and "→ experiments/run.py (grid) [eager] — analysis (domain) → experiments (experiment)"
        in p
        for p in found
    ), found


# --------------------------------------------------------------------------- #
# R2 (PR #68 review) — a file access is what a call RESOLVES to, whatever it is
# called in the file: one classification for write authority and for EV-01
# --------------------------------------------------------------------------- #
def _lines_of(root: Path, rel: str, *needles: str) -> list[int]:
    text = (root / "minegen" / rel).read_text(encoding="utf-8").splitlines()
    return [next(i for i, line in enumerate(text, 1) if needle in line) for needle in needles]


#: planted in the REAL public evaluation entry: (source, the call as written,
#: what it resolves to — "" when the spelling is the name —, whether it writes)
R2_PLANTED: dict[str, tuple[str, str, str, bool]] = {
    "os.remove, as it was detected": (
        """
        import os


        def planted(p: str) -> None:
            os.remove(p)  # PLANTED
        """,
        "os.remove()",
        "",
        True,
    ),
    "the module under another name": (
        """
        import os as fs


        def planted(p: str) -> None:
            fs.remove(p)  # PLANTED
        """,
        "fs.remove()",
        "os.remove",
        True,
    ),
    "the function under another name": (
        """
        from os import remove as discard


        def planted(p: str) -> None:
            discard(p)  # PLANTED
        """,
        "discard()",
        "os.remove",
        True,
    ),
    "a path replaced by another": (
        """
        from pathlib import Path


        def planted(p: str, q: str) -> None:
            Path(p).replace(q)  # PLANTED
        """,
        "Path(p).replace()",
        "pathlib.Path.replace",
        True,
    ),
    "a file replaced through the aliased module": (
        """
        import os as fs


        def planted(p: str, q: str) -> None:
            fs.replace(p, q)  # PLANTED
        """,
        "fs.replace()",
        "os.replace",
        True,
    ),
    "open under another name": (
        """
        from builtins import open as read_file


        def planted(p: str) -> str:
            return read_file(p).read()  # PLANTED
        """,
        "read_file()",
        "builtins.open",
        False,
    ),
}


@pytest.mark.parametrize("case", sorted(R2_PLANTED))
def test_r2_a_file_access_planted_in_the_real_entry_under_any_name(
    case: str, policy: dict[str, Any], tmp_path: Path
) -> None:
    source, spelled, resolved, writes = R2_PLANTED[case]
    root = copy_of_src(tmp_path)
    path = root / "minegen" / ENTRY
    clean = path.read_text(encoding="utf-8")
    assert problems(root, policy) == []
    append(root, ENTRY, source)
    (line,) = _lines_of(root, ENTRY, "# PLANTED")
    found = problems(root, policy)
    named = f"{spelled} [{resolved}]" if resolved else spelled
    expected = [
        f"EV-01: {ENTRY}::planted calls {named} at {ENTRY}:{line} — file-system access "
        "from the evaluation"
    ]
    if writes:  # the write-authority table is reported first
        expected.insert(
            0,
            f"WRITE-UNAUTHORIZED: {ENTRY}::planted reaches a write or a deletion: "
            f"{named} line {line}",
        )
    assert found == expected
    # the tree without the planted lines passes again
    path.write_text(clean, encoding="utf-8")
    assert problems(root, policy) == []


PLANTED = "analysis/planted.py"
_EV_CALL = re.compile(
    rf"^EV-01: {re.escape(PLANTED)}::(\S+) (?:calls|names) (.+) at {re.escape(PLANTED)}:(\d+) — "
    r"file-system access from the evaluation$"
)
_WRITE_CALL = re.compile(
    rf"^WRITE-UNAUTHORIZED: {re.escape(PLANTED)}::(\S+) reaches a write or a deletion: "
    r"(.+) line (\d+)$"
)


def _accesses(
    tmp_path: Path, body: str, authority: Mapping[str, list[str]] | None = None, **extra: str
) -> dict[str, Any]:
    """What BOTH checks report for a virtual module that is inside the
    evaluation boundary and has no write authority: function → (the access
    as it is named, 'write' | 'io'). The write-authority check names the
    FIRST write of a function, by the text and the line EV-01 names it by; a
    function with more than one access gives the list of them in line order
    (the ones after its first write are ``'also'``)."""
    root = package(tmp_path, {**BASE_FILES, **extra, PLANTED: body})
    policy = virtual_policy(
        evaluation={"modules": [PLANTED], "forbidden": [], "reason": "a virtual evaluation"},
        writeAuthority=[
            {"file": file, "functions": functions, "target": "a file", "reason": "a fixture"}
            for file, functions in (authority or {}).items()
        ],
    )
    reads: dict[str, list[tuple[int, str]]] = {}
    writes: dict[str, tuple[int, str]] = {}
    for problem in problems(root, policy):
        ev, write = _EV_CALL.match(problem), _WRITE_CALL.match(problem)
        assert ev or write, problem
        if ev:
            reads.setdefault(ev.group(1), []).append((int(ev.group(3)), ev.group(2)))
        elif write:
            writes[write.group(1)] = (int(write.group(3)), write.group(2))
    assert set(writes) <= set(reads), sorted(set(writes) - set(reads))
    out: dict[str, Any] = {}
    for function, found in reads.items():
        first = writes.get(function)
        assert first is None or first in found, (function, first, found)
        kinds = [
            (
                text,
                "io"
                if first is None or (line, text) < first
                else "write"
                if (line, text) == first
                else "also",
            )
            for line, text in sorted(found)
        ]
        out[function] = kinds[0] if len(kinds) == 1 else kinds
    return out


def test_r2_every_way_of_naming_a_file_function_is_the_function(tmp_path: Path) -> None:
    found = _accesses(
        tmp_path,
        """
        import io
        import json as j
        import os
        import os as fs
        import os.path as osp
        import shutil as sh
        from builtins import open as read_file
        from io import open as io_open
        from json import load as parse_file
        from os import path as ospath
        from os import remove as discard
        from os import rename, replace
        from shutil import move, rmtree as wipe

        import numpy as xp

        erase = fs.unlink  # a name given to the function at module level


        def module_alias_remove(p): fs.remove(p)
        def module_alias_replace(p, q): fs.replace(p, q)
        def module_alias_rename(p, q): fs.rename(p, q)
        def module_alias_rmtree(p): sh.rmtree(p)
        def module_alias_move(p, q): sh.move(p, q)
        def plain_replace(p, q): os.replace(p, q)
        def plain_rename(p, q): os.rename(p, q)

        def function_alias_remove(p): discard(p)
        def function_alias_replace(p, q): replace(p, q)
        def function_alias_rename(p, q): rename(p, q)
        def function_alias_rmtree(p): wipe(p)
        def function_alias_move(p, q): move(p, q)
        def module_level_name(p): erase(p)


        def local_module_name(p):
            also = fs
            also.rmdir(p)


        def by_getattr(p):
            getattr(os, "unlink")(p)


        def imported_where_it_is_used(p):
            from os import removedirs as prune

            prune(p)


        def open_alias(p): read_file(p)
        def io_open_alias(p): io_open(p)
        def io_open_plain(p): io.open(p)
        def json_load_alias(p): parse_file(p)
        def json_module_alias(p): j.load(p)
        def numpy_alias(p): xp.load(p)
        def os_path_alias(p): osp.exists(p)
        def os_path_from(p): ospath.getsize(p)
        def os_path_through_the_alias(p): fs.path.isfile(p)
        def os_listdir_alias(p): fs.listdir(p)
        """,
    )
    assert found == {
        "module_alias_remove": ("fs.remove() [os.remove]", "write"),
        "module_alias_replace": ("fs.replace() [os.replace]", "write"),
        "module_alias_rename": ("fs.rename() [os.rename]", "write"),
        "module_alias_rmtree": ("sh.rmtree() [shutil.rmtree]", "write"),
        "module_alias_move": ("sh.move() [shutil.move]", "write"),
        "plain_replace": ("os.replace()", "write"),
        "plain_rename": ("os.rename()", "write"),
        "function_alias_remove": ("discard() [os.remove]", "write"),
        "function_alias_replace": ("replace() [os.replace]", "write"),
        "function_alias_rename": ("rename() [os.rename]", "write"),
        "function_alias_rmtree": ("wipe() [shutil.rmtree]", "write"),
        "function_alias_move": ("move() [shutil.move]", "write"),
        "module_level_name": ("erase() [os.unlink]", "write"),
        # … and the statement that gave it the name
        "<module>": ("fs.unlink [os.unlink] (handed on)", "write"),
        "local_module_name": ("also.rmdir() [os.rmdir]", "write"),
        "by_getattr": ("getattr(os, 'unlink')() [os.unlink]", "write"),
        "imported_where_it_is_used": ("prune() [os.removedirs]", "write"),
        "open_alias": ("read_file() [builtins.open]", "io"),
        "io_open_alias": ("io_open() [io.open]", "io"),
        "io_open_plain": ("io.open()", "io"),
        "json_load_alias": ("parse_file() [json.load]", "io"),
        "json_module_alias": ("j.load() [json.load]", "io"),
        "numpy_alias": ("xp.load() [numpy.load]", "io"),
        "os_path_alias": ("osp.exists() [os.path.exists]", "io"),
        "os_path_from": ("ospath.getsize() [os.path.getsize]", "io"),
        "os_path_through_the_alias": ("fs.path.isfile() [os.path.isfile]", "io"),
        "os_listdir_alias": ("fs.listdir() [os.listdir]", "io"),
    }


def test_r2_a_name_no_statement_of_the_file_spells(tmp_path: Path) -> None:
    """A star import, a module loaded by its name, the module table — and a
    function of the package under a name it was assigned to."""
    found = _accesses(
        tmp_path,
        """
        import importlib
        import sys
        from os import *
        from shutil import *

        import pkg.core.publication as pub
        from pkg.core.publication import publish_text

        keep = pub.publish_text


        def starred_remove(p): remove(p)
        def starred_move(p, q): move(p, q)
        def starred_listdir(p): listdir(p)
        def loaded(p): __import__("os").remove(p)
        def loaded_replace(p, q): __import__("os").replace(p, q)
        def loaded_by_name(p, q): importlib.import_module("shutil").move(p, q)
        def from_the_module_table(p, q): sys.modules["os"].rename(p, q)
        def assigned_function_of_the_package(p): keep(p, "x")


        def assigned_locally(p):
            mine = publish_text
            mine(p, "x")
        """,
        **{"core/publication.py": "def publish_text(path, text):\n    pass\n"},
    )
    assert found == {
        "starred_remove": ("remove() [os.remove]", "write"),
        "starred_move": ("move() [shutil.move]", "write"),
        "starred_listdir": ("listdir() [os.listdir]", "io"),
        "loaded": ("__import__('os').remove() [os.remove]", "write"),
        "loaded_replace": ("__import__('os').replace() [os.replace]", "write"),
        "loaded_by_name": ("importlib.import_module('shutil').move() [shutil.move]", "write"),
        "from_the_module_table": ("sys.modules['os'].rename() [os.rename]", "write"),
        "assigned_function_of_the_package": ("publish_text()", "write"),
        "assigned_locally": [("publish_text (handed on)", "write"), ("publish_text()", "also")],
        "<module>": ("pub.publish_text (handed on)", "write"),
    }


def test_r2_a_path_object_replaced_or_renamed_is_a_write(tmp_path: Path) -> None:
    found = _accesses(
        tmp_path,
        """
        import pathlib
        from pathlib import Path
        from pathlib import Path as P


        def where(root: Path, name: str) -> Path:
            return root / name


        class Holder:
            def __init__(self, target: Path) -> None:
                self.target = target

            def swap(self, other):
                self.target.replace(other)


        def constructed(p, q): Path(p).replace(q)
        def constructed_alias(p, q): P(p).rename(q)
        def constructed_dotted(p, q): pathlib.Path(p).replace(q)
        def declared(path: Path, q): path.replace(q)
        def declared_rename(path: Path, q): path.rename(q)
        def declared_optional(maybe: Path | None, q): maybe.replace(q)
        def joined(root: Path, q): (root / "a.json").replace(q)
        def parent(root: Path, q): root.parent.rename(q)
        def suffixed(root: Path, q): root.with_suffix(".bak").replace(q)
        def returned(root: Path, q): where(root, "b").rename(q)


        def assigned(root: Path, q):
            temp = root / "a.tmp"
            temp.replace(q)
        """,
    )
    assert found == {
        "Holder.swap": ("self.target.replace() [pathlib.Path.replace]", "write"),
        "constructed": ("Path(p).replace() [pathlib.Path.replace]", "write"),
        "constructed_alias": ("P(p).rename() [pathlib.Path.rename]", "write"),
        "constructed_dotted": ("pathlib.Path(p).replace() [pathlib.Path.replace]", "write"),
        "declared": ("path.replace() [pathlib.Path.replace]", "write"),
        "declared_rename": ("path.rename() [pathlib.Path.rename]", "write"),
        "declared_optional": ("maybe.replace() [pathlib.Path.replace]", "write"),
        "joined": ("(root / 'a.json').replace() [pathlib.Path.replace]", "write"),
        "parent": ("root.parent.rename() [pathlib.Path.rename]", "write"),
        "suffixed": ("root.with_suffix('.bak').replace() [pathlib.Path.replace]", "write"),
        "returned": ("where(root, 'b').rename() [pathlib.Path.rename]", "write"),
        "assigned": ("temp.replace() [pathlib.Path.replace]", "write"),
    }


def test_r2_what_only_shares_a_name_with_a_file_function_stays_allowed(tmp_path: Path) -> None:
    found = _accesses(
        tmp_path,
        """
        import dataclasses
        from dataclasses import dataclass, replace
        from os import remove as discard


        @dataclass(frozen=True)
        class Rates:
            mining: float = 1.0


        def rename(old, new):
            return {new: old}


        def remove(items, item):
            return [i for i in items if i != item]


        class Queue:
            def __init__(self) -> None:
                self.items: list[int] = []

            def replace(self, old: int, new: int) -> None:
                self.items[self.items.index(old)] = new

            def remove(self, item: int) -> None:
                self.items.remove(item)


        def strings(text: str, label):
            a = text.replace("a", "b")
            b = "x-y".replace("-", "_")
            c = label.replace(" ", "")
            return a, b, c


        def records(rates: Rates, queue: Queue, items: list[int]):
            faster = dataclasses.replace(rates, mining=2.0)
            slower = replace(rates, mining=0.5)
            queue.replace(1, 2)
            queue.remove(2)
            items.remove(3)
            return faster, slower, rename("a", "b"), remove(items, 4)


        def a_parameter_is_not_the_import(discard, p):
            discard(p)


        def a_local_value_is_not_the_import(p):
            discard = print
            discard(p)
        """,
    )
    assert found == {}


def test_r2_the_real_tree_keeps_its_writers_and_the_normal_edit(
    policy: dict[str, Any], real: mb.Report, tmp_path: Path
) -> None:
    """What the wider classification finds on the real tree is the SAME
    authority table (no entry added for it), and the two things that were
    allowed stay allowed: a wrapper is followed, the assumptions are edited
    by the function the table names."""
    assert real.problems == [] and len(_writers_before_experiments(real)) == 80
    assert len(policy["exceptions"]) == 6 and len(policy["conditionalWriters"]) == 2
    writing = {w.function: w.chain for w in real.writers}
    # the replacement of a file is now SEEN where it happens …
    assert writing["results/store.py::ResultStore.delete"][0].startswith("os.rename() line ")
    # … and the one normal edit of the assumptions is the table's
    chain = writing["services/analysis_service.py::AnalysisService.put_economics_config"]
    assert chain[0].startswith("analysis/economics.py::write_economics line ")
    root = copy_of_src(tmp_path)
    append(
        root,
        "analysis/capacity/builder.py",
        """
        import os as _fs


        def _swap(a, b):
            _fs.replace(a, b)


        def keep(a, b):
            _swap(a, b)
        """,
    )
    found = _unauthorized(problems(root, policy))
    assert set(found) == {
        "analysis/capacity/builder.py::_swap",
        "analysis/capacity/builder.py::keep",
    }
    assert found["analysis/capacity/builder.py::keep"].startswith(
        "analysis/capacity/builder.py::_swap line "
    )
    assert "_fs.replace() [os.replace] line " in found["analysis/capacity/builder.py::keep"]


def test_r2_a_file_function_named_without_being_called_is_an_access(tmp_path: Path) -> None:
    """Stored, returned, handed to something that will call it."""
    found = _accesses(
        tmp_path,
        """
        import os
        import os as fs
        from functools import partial
        from os import remove as discard
        from pathlib import Path

        from pkg.core.publication import publish_text


        def to_map(paths): return list(map(os.remove, paths))
        def to_partial(p): return partial(fs.replace, p)
        def returned(): return discard
        def opened(paths): return list(map(open, paths))
        def a_path_method(paths): return list(map(Path.unlink, paths))
        def a_publisher(paths): return [partial(publish_text, p) for p in paths]
        def by_getattr(): return getattr(fs, "rmdir")


        def stored_and_called(p):
            gone = os.remove
            gone(p)
        """,
        **{"core/publication.py": "def publish_text(path, text):\n    pass\n"},
    )
    assert found == {
        "to_map": ("os.remove (handed on)", "write"),
        "to_partial": ("fs.replace [os.replace] (handed on)", "write"),
        "returned": ("discard [os.remove] (handed on)", "write"),
        "opened": ("open (handed on)", "io"),
        "a_path_method": ("Path.unlink [pathlib.Path.unlink] (handed on)", "write"),
        "a_publisher": ("publish_text (handed on)", "write"),
        "by_getattr": ("getattr(fs, 'rmdir') [os.rmdir] (handed on)", "write"),
        "stored_and_called": [
            ("os.remove (handed on)", "write"),
            ("gone() [os.remove]", "also"),
        ],
    }


def test_r2_what_the_resolution_still_does_not_follow(tmp_path: Path) -> None:
    """Said, not hidden. A function of the PACKAGE handed on as a value is
    not followed to what it writes, a receiver nothing declares is not known
    to be a path, a callable taken out of a container is not known at all,
    and of the standard modules only the writing and the opening functions
    are followed when they are named without a call; the no-change and no-I/O
    tests of the real evaluation (``test_read_only_requests``,
    ``test_evaluation_snapshot``) hold those at run time."""
    found = _accesses(
        tmp_path,
        """
        import os

        from pkg.analysis.keeper import keep


        def a_function_of_the_package_as_a_value(paths):
            return list(map(keep, paths))


        def a_receiver_nothing_declares(thing, q):
            thing.replace(q)


        def from_a_container(table, p):
            table["remove"](p)


        def a_reading_function_as_a_value(paths):
            return sorted(paths, key=os.path.getsize)
        """,
        authority={"analysis/keeper.py": ["keep"]},
        **{
            "core/publication.py": "def publish_text(path, text):\n    pass\n",
            "analysis/keeper.py": (
                "from pkg.core.publication import publish_text\n\n\n"
                "def keep(path):\n    publish_text(path, 'x')\n"
            ),
        },
    )
    # the keeper is a declared writer; that the planted module hands it on is not seen
    assert found == {}


# --------------------------------------------------------------------------- #
# R4 (PR #68 review) — the public names of the evaluation entry are its
# ``__all__``: one criterion, for an import and for a member of the module
# --------------------------------------------------------------------------- #
def _experiment(tmp_path: Path, text: str) -> tuple[Path, Path]:
    root = copy_of_src(tmp_path)
    experiments = root / "minegen" / "experiments"
    experiments.mkdir(exist_ok=True)  # the package exists since Phase 24
    (experiments / "__init__.py").write_text("", encoding="utf-8")
    run = experiments / "run.py"
    run.write_text(dedent(text), encoding="utf-8")
    return root, run


def _declared_all(path: Path) -> list[str]:
    """``__all__`` as the file states it — read here, not by the checker."""
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "__all__":
            names: list[str] = ast.literal_eval(node.value)
            return names
    raise AssertionError(f"{path} declares no __all__")


def test_r4_the_public_names_are_the_entry_s_all_and_each_is_importable(
    policy: dict[str, Any], tmp_path: Path
) -> None:
    public = _declared_all(SRC / "minegen" / ENTRY)
    assert public == [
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
    names = ",\n            ".join(public)
    root, run = _experiment(
        tmp_path,
        f"""
        import minegen.analysis.evaluation
        from minegen.analysis import evaluation as engine
        from minegen.analysis.evaluation import (
            {names},
        )


        def use(snapshot):
            a = engine.evaluate_case(snapshot, engine.WhatIfFactors())
            b = minegen.analysis.evaluation.evaluate_sensitivity(snapshot)
            c = getattr(engine, "EvaluationSnapshot")
            return a, b, c
        """,
    )
    assert problems(root, policy) == []
    # a star import binds exactly the public names
    run.write_text("from minegen.analysis.evaluation import *\n", encoding="utf-8")
    assert problems(root, policy) == []


#: an internal of the calculation reached THROUGH the public module
R4_THROUGH_THE_ENTRY: dict[str, tuple[str, list[str]]] = {
    "the calculator, imported from the entry": (
        "from minegen.analysis.evaluation import evaluate_what_if\n",
        [
            "BE-05: experiments/run.py:1 → analysis/evaluation.py (evaluate_what_if) [eager] — "
            + NOT_PUBLIC,
            "BE-05: experiments/run.py:1 → analysis/sensitivity.py (evaluate_what_if) [eager] — "
            "experiments (experiment) → analysis (domain), re-exported through "
            "analysis/evaluation.py",
        ],
    ),
    "the verified baseline, imported from the entry": (
        "from minegen.analysis.evaluation import verified_base as base_of\n",
        [
            "BE-05: experiments/run.py:1 → analysis/evaluation.py (verified_base) [eager] — "
            + NOT_PUBLIC,
            "BE-05: experiments/run.py:1 → analysis/sensitivity.py (verified_base) [eager] — "
            "experiments (experiment) → analysis (domain), re-exported through "
            "analysis/evaluation.py",
        ],
    ),
    "a private name of the entry itself": (
        "from minegen.analysis.evaluation import _content_id\n",
        [
            "BE-05: experiments/run.py:1 → analysis/evaluation.py (_content_id) [eager] — "
            + NOT_PUBLIC,
        ],
    ),
    "a name without an underscore that the entry only uses": (
        "from minegen.analysis.evaluation import canonical_json, threading\n",
        [
            "BE-05: experiments/run.py:1 → analysis/economics.py (canonical_json) [eager] — "
            "experiments (experiment) → analysis (domain), re-exported through "
            "analysis/evaluation.py",
            "BE-05: experiments/run.py:1 → analysis/evaluation.py (canonical_json) [eager] — "
            + NOT_PUBLIC,
            "BE-05: experiments/run.py:1 → analysis/evaluation.py (threading) [eager] — "
            + NOT_PUBLIC,
        ],
    ),
    "a member of the module under an alias": (
        """
        from minegen.analysis import evaluation as engine


        def run(snapshot, factors):
            return engine.evaluate_what_if(snapshot.inputs(), factors)
        """,
        [
            "BE-05: experiments/run.py:6 → analysis/evaluation.py (evaluate_what_if) [eager] — "
            + NOT_PUBLIC
            + ", used as engine.evaluate_what_if",
        ],
    ),
    "a member of the dotted module, and one that is not called": (
        """
        import minegen.analysis.evaluation
        import minegen.analysis.evaluation as engine

        BASE_OF = engine.verified_base


        def run(inputs):
            return minegen.analysis.evaluation._content_id(inputs)
        """,
        [
            "BE-05: experiments/run.py:9 → analysis/evaluation.py (_content_id) [eager] — "
            + NOT_PUBLIC
            + ", used as minegen.analysis.evaluation._content_id",
            "BE-05: experiments/run.py:5 → analysis/evaluation.py (verified_base) [eager] — "
            + NOT_PUBLIC
            + ", used as engine.verified_base",
        ],
    ),
    "a second name for the module, and getattr": (
        """
        from minegen.analysis import evaluation as engine

        again = engine


        def run(inputs, factors):
            first = again.evaluate_what_if(inputs, factors)
            return first, getattr(engine, "build_sensitivity")(inputs)
        """,
        [
            "BE-05: experiments/run.py:9 → analysis/evaluation.py (build_sensitivity) [eager] — "
            + NOT_PUBLIC
            + ", used as getattr(engine, 'build_sensitivity')",
            "BE-05: experiments/run.py:8 → analysis/evaluation.py (evaluate_what_if) [eager] — "
            + NOT_PUBLIC
            + ", used as again.evaluate_what_if",
        ],
    ),
    "everything the module holds, by reflection": (
        """
        from minegen.analysis import evaluation as engine


        def run(inputs, factors):
            return engine.__dict__["evaluate_what_if"](inputs, factors)
        """,
        [
            "BE-05: experiments/run.py:6 → analysis/evaluation.py (__dict__) [eager] — "
            + NOT_PUBLIC
            + ", used as engine.__dict__",
        ],
    ),
    "the module loaded by its name": (
        """
        import importlib

        engine = importlib.import_module("minegen.analysis.evaluation")


        def run(inputs, factors):
            direct = importlib.import_module("minegen.analysis.evaluation").verified_base
            return engine.evaluate_what_if(inputs, factors), direct
        """,
        [
            "BE-05: experiments/run.py:9 → analysis/evaluation.py (evaluate_what_if) [eager] — "
            + NOT_PUBLIC
            + ", used as engine.evaluate_what_if",
            "BE-05: experiments/run.py:8 → analysis/evaluation.py (verified_base) [lazy] — "
            + NOT_PUBLIC
            + ", used as importlib.import_module('minegen.analysis.evaluation').verified_base",
        ],
    ),
    "the calculator taken from the table of loaded modules": (
        """
        import sys

        from minegen.analysis.evaluation import evaluate_case


        def run(inputs, factors):
            calculator = sys.modules["minegen.analysis.sensitivity"]
            return calculator.evaluate_what_if(inputs, factors), evaluate_case
        """,
        [
            "BE-05: experiments/run.py:9 → analysis/sensitivity.py (evaluate_what_if) [lazy] — "
            "experiments (experiment) → analysis (domain), used as calculator.evaluate_what_if",
        ],
    ),
    "the calculator behind the entry, through the package it was loaded into": (
        """
        import minegen
        from minegen.analysis.evaluation import evaluate_case


        def run(inputs, factors):
            return minegen.analysis.sensitivity.evaluate_what_if(inputs, factors), evaluate_case
        """,
        [
            "BE-05: experiments/run.py:7 → analysis/sensitivity.py (evaluate_what_if) [eager] — "
            "experiments (experiment) → analysis (domain), used as "
            "minegen.analysis.sensitivity.evaluate_what_if",
        ],
    ),
}


@pytest.mark.parametrize("case", sorted(R4_THROUGH_THE_ENTRY))
def test_r4_an_internal_reached_through_the_public_module_is_refused(
    case: str, policy: dict[str, Any], tmp_path: Path
) -> None:
    text, expected = R4_THROUGH_THE_ENTRY[case]
    root, run = _experiment(tmp_path, text)
    assert problems(root, policy) == expected
    # the same file with the public function instead passes
    run.write_text("from minegen.analysis.evaluation import evaluate_case\n", encoding="utf-8")
    assert problems(root, policy) == []


def test_r4_what_the_member_check_does_not_follow(policy: dict[str, Any], tmp_path: Path) -> None:
    """Said, not hidden: a public object is not looked INTO. Reflection on a
    function the entry exports reaches its module's globals; that is not an
    import and not a member of the module alias."""
    root, _run = _experiment(
        tmp_path,
        """
        from minegen.analysis.evaluation import evaluate_case


        def run(inputs, factors):
            return evaluate_case.__globals__["evaluate_what_if"](inputs, factors)
        """,
    )
    assert problems(root, policy) == []


def test_r4_what_was_refused_and_what_was_allowed_before_stays_so(
    policy: dict[str, Any], tmp_path: Path
) -> None:
    root, _run = _experiment(
        tmp_path, "from minegen.analysis.sensitivity import evaluate_what_if\n"
    )
    assert problems(root, policy) == [
        "BE-05: experiments/run.py:1 → analysis/sensitivity.py (evaluate_what_if) [eager] — "
        "experiments (experiment) → analysis (domain)"
    ]
    # the engines use each other's members as they always did
    assert not any(v.rule == "BE-05" for v in mb.check(SRC, policy).violations)


def test_r4_the_entry_declares_its_public_names_literally(tmp_path: Path) -> None:
    built: list[Path] = []

    def entry(text: str) -> list[str]:
        files = {**ENGINES, "analysis/evaluation.py": text}
        built.append(package(tmp_path / f"entry-{len(built)}", files))
        return problems(built[-1], virtual_policy(**PUBLIC))

    declared = dedent(
        """
        __all__ = ["evaluate_case"]


        def evaluate_case(snapshot, factors):
            return 0
        """
    )
    assert entry(declared) == []
    # no list, a computed one, one built up in steps: nothing is public, and
    # the experiment of ``ENGINES`` that imports ``evaluate_case`` is refused
    closed = [
        "BE-05: experiments/run.py:1 → analysis/evaluation.py (evaluate_case) [eager] — "
        + NOT_PUBLIC,
        "POLICY: public evaluation entry analysis/evaluation.py declares no literal __all__ "
        "— the list of its public names",
    ]
    assert entry(declared.replace('__all__ = ["evaluate_case"]\n', "")) == closed
    assert entry(declared.replace('["evaluate_case"]', "sorted(globals())")) == closed
    assert entry(declared + '\n__all__ += ["something_else"]\n') == closed
    assert entry(declared + '\n__all__ = ["evaluate_case"]\n') == closed  # stated twice
    assert entry(declared.replace('["evaluate_case"]', '["evaluate_case", "evaluate_cases"]')) == [
        "POLICY: public evaluation entry analysis/evaluation.py lists evaluate_cases in "
        "__all__ but does not define or import it"
    ]
    # an entry that stops listing a name has closed that door
    assert entry(declared.replace('["evaluate_case"]', "[]")) == closed[:1]


# --------------------------------------------------------------------------- #
# the entry a person or the CI runs
# --------------------------------------------------------------------------- #
def test_the_script_exits_1_with_the_rule_and_the_path_of_a_planted_violation(
    tmp_path: Path,
) -> None:
    root = copy_of_src(tmp_path)

    def run() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(CHECKER), "--root", str(root)],
            capture_output=True,
            text=True,
            check=False,
        )

    assert run().returncode == 0
    planted = root / "minegen" / "scheduling" / "planted.py"
    planted.write_text("from minegen.api.deps import get_scenario_store\n", encoding="utf-8")
    failed = run()
    assert failed.returncode == 1
    assert failed.stderr.splitlines() == [
        "BE-02: scheduling/planted.py:1 → api/deps.py (get_scenario_store) [eager] — "
        "scheduling (domain) → composition (composition)"
    ]
    planted.unlink()
    assert run().returncode == 0


def test_the_checker_is_not_part_of_the_product() -> None:
    """Test-only: the product imports neither the checker nor its policy, and
    the checker imports nothing of the product."""
    for path in sorted((SRC / "minegen").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert "module_boundary" not in text, path
    imported: set[str] = set()
    for node in ast.walk(ast.parse(CHECKER.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert "networkx" in imported and "minegen" not in imported


# --------------------------------------------------------------------------- #
# Phase 24 (rule 237) — A05, the static half: the REAL experiments package,
# the experiment store and who may write
# --------------------------------------------------------------------------- #
EXPERIMENTS = "experiments/"
STORE = "services/experiment_store.py"
SERVICE = "services/experiment_service.py"
#: Phase 24C: the design inputs of a mine (read) and the private roots of
#: design runs (written)
WORKSHOP = "services/experiment_design.py"
ROUTER = "api/experiments.py"


def test_a05_the_real_experiments_package_knows_the_public_entry_and_core_only(
    policy: dict[str, Any], real: mb.Report
) -> None:
    graph = real.graph
    files = sorted(f for f in graph.files if f.startswith(EXPERIMENTS))
    assert files == [
        "experiments/__init__.py",
        "experiments/definitions.py",
        "experiments/design.py",
        "experiments/errors.py",
        "experiments/export.py",
        "experiments/integrity.py",
        "experiments/objectives.py",
        "experiments/ports.py",
        "experiments/records.py",
        "experiments/runner.py",
        "experiments/views.py",
    ]
    assert {real.owners[f] for f in files} == {"experiments"}
    inside = [e for e in graph.edges if e.source.startswith(EXPERIMENTS) and e.internal]
    assert inside, "the scan saw no import of the experiments package"
    public = set(graph.exports[ENTRY] or ())
    through_the_entry = [e for e in inside if e.target == ENTRY or ENTRY in e.via]
    for edge in inside:
        if edge in through_the_entry:
            # of the engines: the entry, and only what its __all__ lists (a
            # name the entry re-exports is recorded where it is defined, with
            # the entry as the module it came through)
            assert edge.symbol in public, edge
        else:
            assert edge.target.startswith((EXPERIMENTS, "core/")), edge
    used = sorted({e.symbol for e in through_the_entry})
    assert used == [
        "EVALUATION_CONTRACT",
        "EvaluationBudget",
        "EvaluationBudgetExceededError",
        "EvaluationProvenance",
        "EvaluationSnapshot",
        "ObservedFile",
        "WhatIfFactors",
        "WhatIfOutcome",
        "evaluate_case",
    ]
    assert all(e.target == ENTRY or e.via == (ENTRY,) for e in through_the_entry), (
        "an engine was reached past the entry"
    )
    # it touches no file and no process: not one call of it is a file access
    for file in files:
        for function, calls in graph.calls.get(file, {}).items():
            assert [mb.spelled(c) for c in calls if mb.file_access(c)] == [], (file, function)
    assert not [w for w in real.writers if w.function.startswith(EXPERIMENTS)]
    # and nothing below the service layer knows it
    importers = sorted({e.source for e in graph.edges if e.target.startswith(EXPERIMENTS)})
    assert [f for f in importers if not f.startswith(EXPERIMENTS)] == [
        ROUTER,
        WORKSHOP,
        SERVICE,
        STORE,
    ]
    assert real.problems == []
    assert not any(
        EXPERIMENTS in json.dumps(e) or "experiment" in json.dumps(e) for e in policy["exceptions"]
    )


def test_a05_who_may_write_the_experiment_store_and_who_only_reads(real: mb.Report) -> None:
    writing = {w.function: w.chain for w in real.writers}
    ours = sorted(f for f in writing if f.split("::")[0] in EXPERIMENT_FILES or f == LIFESPAN)
    assert ours == [
        "api/experiments.py::cancel_run",
        "api/experiments.py::create_experiment",
        "api/experiments.py::start_run",
        LIFESPAN,
        "services/experiment_design.py::DesignWorkshop._restore",
        "services/experiment_design.py::DesignWorkshop.design",
        "services/experiment_design.py::DesignWorkspace.remove",
        "services/experiment_design.py::DesignWorkspace.sweep",
        "services/experiment_service.py::ExperimentService._create_design",
        "services/experiment_service.py::ExperimentService._keep",
        "services/experiment_service.py::ExperimentService._owner",
        "services/experiment_service.py::ExperimentService._recover",
        "services/experiment_service.py::ExperimentService.cancel_run",
        "services/experiment_service.py::ExperimentService.create",
        "services/experiment_service.py::ExperimentService.start",
        "services/experiment_service.py::ExperimentService.start_run",
        "services/experiment_store.py::ExperimentStore._appear",
        "services/experiment_store.py::ExperimentStore._publish",
        "services/experiment_store.py::ExperimentStore.claim_key",
        "services/experiment_store.py::ExperimentStore.create_run",
        "services/experiment_store.py::ExperimentStore.publish_case",
        "services/experiment_store.py::ExperimentStore.publish_experiment",
        "services/experiment_store.py::ExperimentStore.publish_final",
        "services/experiment_store.py::ExperimentStore.publish_snapshot",
        "services/experiment_store.py::ExperimentStore.put_blob",
        "services/experiment_store.py::ExperimentStore.write_progress",
    ]
    # every write of the service and of the routes goes THROUGH the store —
    # or, for a design run, through the workshop that owns the private roots:
    # neither the service nor a route reaches a write primitive by itself
    for function in ours:
        if not function.startswith((STORE, WORKSHOP)):
            assert any(
                link.startswith((f"{STORE}::ExperimentStore.", f"{WORKSHOP}::DesignWork"))
                for link in writing[function]
            ), (
                function,
                writing[function],
            )
    # the workshop installs the kept inputs through the shared primitive and
    # removes what it made — its two ways of changing a file system
    for function in ours:
        if function.startswith(WORKSHOP):
            assert writing[function][-1].startswith(("publish_bytes()", "shutil.rmtree()")), (
                function,
                writing[function],
            )
    # the store publishes through the shared primitive or makes a directory appear
    for function in ("ExperimentStore._publish", "ExperimentStore._appear"):
        assert writing[f"{STORE}::{function}"][-1].startswith(("publish_bytes()", "os.rename()"))
    # looking at an experiment is not on the list — the three GET routes, the
    # readers of the service, the restore of kept inputs
    for reader in (
        "api/experiments.py::get_experiment",
        "api/experiments.py::get_run",
        "api/experiments.py::list_experiments",
        "api/experiments.py::design_candidates",
        "api/experiments.py::export_run",
        "services/experiment_service.py::ExperimentService.get",
        "services/experiment_service.py::ExperimentService.get_run",
        "services/experiment_service.py::ExperimentService.list",
        "services/experiment_service.py::ExperimentService.design_candidates",
        "services/experiment_service.py::ExperimentService.export_run",
        "services/experiment_design.py::DesignInputs.capture",
        "services/experiment_design.py::DesignInputs.candidates",
        "services/experiment_design.py::DesignInputs.verify_unmoved",
        "services/artifact_reader.py::ArtifactReader.observe_with_stat",
        "services/experiment_service.py::ExperimentService.restore",
        "services/experiment_service.py::ExperimentService.wait",
        "services/experiment_store.py::ExperimentStore.read_blob",
        "services/experiment_store.py::ExperimentStore.read_cases",
        "services/analysis_service.py::AnalysisService.capture_evaluation_record",
        "services/analysis_service.py::AnalysisService.restore_evaluation",
        "services/analysis_service.py::AnalysisService.observe_evaluation_sources",
    ):
        assert reader not in writing, reader
    # the store names no scenario: it imports no scenario store and no reader
    store_imports = sorted({e.target for e in real.graph.edges if e.source == STORE and e.internal})
    assert store_imports == [
        "core/models.py",
        "core/publication.py",
        "experiments/design.py",
        "experiments/errors.py",
        "experiments/ports.py",
        "experiments/records.py",
    ]


@pytest.mark.parametrize(
    ("file", "planted", "expected"),
    [
        (
            "experiments/runner.py",
            "from minegen.analysis.sensitivity import evaluate_what_if as _inner\n",
            "BE-05: experiments/runner.py:{n} → analysis/sensitivity.py (evaluate_what_if)"
            " [eager] — "
            "experiments (experiment) → analysis (domain)",
        ),
        (
            "experiments/runner.py",
            "from minegen.analysis.evaluation import verified_base as _base\n",
            "BE-05: experiments/runner.py:{n} → analysis/evaluation.py (verified_base) [eager] — "
            + NOT_PUBLIC,
        ),
        (
            "experiments/records.py",
            "from minegen.analysis.sensitivity import SensitivityInputs as _Inputs\n",
            "BE-05: experiments/records.py:{n} → analysis/sensitivity.py (SensitivityInputs)"
            " [eager] — "
            "experiments (experiment) → analysis (domain)",
        ),
        (
            "experiments/definitions.py",
            "from minegen.services.scenario_service import ScenarioStore as _Store\n",
            "BE-05: experiments/definitions.py:{n} → services/scenario_service.py (ScenarioStore) "
            "[eager] — experiments (experiment) → services (service)",
        ),
        (
            "experiments/runner.py",
            "from minegen.services.experiment_store import ExperimentStore as _Files\n",
            "BE-05: experiments/runner.py:{n} → services/experiment_store.py (ExperimentStore) "
            "[eager] — experiments (experiment) → services (service)",
        ),
        (
            "experiments/views.py",
            "from minegen.api.deps import get_experiment_service as _provider\n",
            "BE-05: experiments/views.py:{n} → api/deps.py (get_experiment_service) [eager] — "
            "experiments (experiment) → composition (composition)",
        ),
        (
            "analysis/sensitivity.py",
            "from minegen.experiments.runner import difference as _difference\n",
            "BE-02: analysis/sensitivity.py:{n} → experiments/runner.py (difference) [eager] — "
            "analysis (domain) → experiments (experiment)",
        ),
        (
            "scheduling/builder.py",
            "from minegen.experiments.records import RunFinal as _Final\n",
            "BE-02: scheduling/builder.py:{n} → experiments/records.py (RunFinal) [eager] — "
            "scheduling (domain) → experiments (experiment)",
        ),
        (
            "core/models.py",
            "from minegen.experiments.errors import ExperimentError as _Error\n",
            "BE-01: core/models.py:{n} → experiments/errors.py (ExperimentError) [eager] — "
            "core (core) → experiments (experiment)",
        ),
    ],
)
def test_a05_an_import_across_the_experiment_boundary_fails_in_the_real_tree(
    policy: dict[str, Any], tmp_path: Path, file: str, planted: str, expected: str
) -> None:
    root = copy_of_src(tmp_path)
    assert problems(root, policy) == []
    append(root, file, planted)
    n = len((root / "minegen" / file).read_text(encoding="utf-8").splitlines())
    found = problems(root, policy)
    assert expected.format(n=n) in found, found
    # nothing else is reported but the cycle such an import may close
    rules = {p.split(":")[0] for p in found}
    cycles = {"CYCLE-NEW", "CYCLE-EAGER", "CYCLE-GREW", "CYCLE-GONE"}
    assert rules <= {"BE-01", "BE-02", "BE-05"} | cycles, found


def test_a05_a_write_outside_the_table_fails_wherever_it_is_put(
    policy: dict[str, Any], tmp_path: Path
) -> None:
    """Three plantings in the real tree, each a function that is NOT in the
    write-authority table coming to write: the run itself publishing with the
    shared primitive, a reader of the service keeping bytes, and the evaluation
    entry reaching the experiment store."""
    for file, planted, function, via in (
        (
            "experiments/runner.py",
            """
            from minegen.core.publication import publish_bytes as _publish


            def keep_beside(path, data):
                return _publish(path, data)
            """,
            "experiments/runner.py::keep_beside",
            "publish_bytes() line",
        ),
        (
            "services/experiment_service.py",
            """
            def peek(store: ExperimentStore, data: bytes) -> str:
                return store.put_blob(data)[0]
            """,
            "services/experiment_service.py::peek",
            "services/experiment_store.py::ExperimentStore.put_blob line",
        ),
        (
            "experiments/views.py",
            """
            import os as _files


            def tidy(path):
                _files.remove(path)
            """,
            "experiments/views.py::tidy",
            "_files.remove() [os.remove] line",
        ),
    ):
        root = copy_of_src(tmp_path / file.replace("/", "_"))
        append(root, file, planted)
        found = problems(root, policy)
        assert len(found) == 1, found
        assert found[0].startswith(
            f"WRITE-UNAUTHORIZED: {function} reaches a write or a deletion: {via}"
        ), found
    # … and the evaluation boundary may not come to know the store at all
    root = copy_of_src(tmp_path / "entry")
    append(
        root,
        ENTRY,
        "from minegen.services.experiment_store import ExperimentStore as _Kept\n",
    )
    found = problems(root, policy)
    assert any(p.startswith("BE-02: analysis/evaluation.py:") for p in found), found
    assert any(p.startswith("EV-01: analysis/evaluation.py") for p in found), found


def test_a05_what_the_static_check_says_about_where_a_writer_writes(
    policy: dict[str, Any], tmp_path: Path
) -> None:
    """Said, not hidden: the table pins WHO may reach a write, not WHERE the
    write lands. A function that is already a writer of the experiment store
    coming to write a scenario's assumptions is not a new writer — the static
    check passes, and it is the running half that sees it
    (``test_experiments_api.py``: every written path is below the experiment
    root, and the mine is byte for byte what it was)."""
    root = copy_of_src(tmp_path)
    text = (root / "minegen" / SERVICE).read_text(encoding="utf-8")
    marker = "    def _require_space(self, needed: int) -> None:\n"
    assert text.count(marker) == 1
    planted = text.replace(
        marker,
        "    def _keep_elsewhere(self, scenario_id: str) -> None:\n"
        "        from minegen.analysis.economics import write_economics\n\n"
        "        write_economics(self.analysis.store, scenario_id, "
        "None)  # type: ignore[arg-type]\n\n" + marker,
    ).replace(
        "            captured = self._capture(scenario_id, request)\n",
        "            captured = self._capture(scenario_id, request)\n"
        "            self._keep_elsewhere(scenario_id)\n",
    )
    assert planted != text
    (root / "minegen" / SERVICE).write_text(planted, encoding="utf-8")
    found = problems(root, policy)
    # the new helper IS a new writer and is named; ``create`` — already one — is not
    assert found == [
        "WRITE-UNAUTHORIZED: services/experiment_service.py::ExperimentService._keep_elsewhere "
        "reaches a write or a deletion: analysis/economics.py::write_economics line "
        + found[0].rsplit(" line ", 2)[1]
        + " line "
        + found[0].rsplit(" line ", 1)[1]
    ]
    # put the same write INSIDE the registered writer and nothing static is left to say
    inline = text.replace(
        "            captured = self._capture(scenario_id, request)\n",
        "            captured = self._capture(scenario_id, request)\n"
        "            from minegen.analysis.economics import write_economics\n\n"
        "            write_economics(self.analysis.store, scenario_id, "
        "None)  # type: ignore[arg-type]\n",
    )
    assert inline != text
    (root / "minegen" / SERVICE).write_text(inline, encoding="utf-8")
    assert problems(root, policy) == []
    # and a store reached as the ATTRIBUTE of a declared parameter is not
    # followed (``store: ExperimentStore`` is — see the test above)
    (root / "minegen" / SERVICE).write_text(
        text
        + "\n\ndef peek(service: ExperimentService, data: bytes) -> str:\n"
        + "    return service.store.put_blob(data)[0]\n",
        encoding="utf-8",
    )
    assert problems(root, policy) == []
