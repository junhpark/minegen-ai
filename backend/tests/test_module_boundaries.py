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
    """What-if, sensitivity, capacity, analysis and time series: neither the
    service methods nor their routes are writers; the economics PUT is."""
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
        if any(mb._io_call(c) for c in calls)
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
ENGINES: dict[str, str] = {
    **BASE_FILES,
    "analysis/evaluation.py": (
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
            "a private name of the evaluation entry",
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
            "from pkg.analysis.calculator import Factors, _scaled\n\n\n"
            "def evaluate_case(snapshot, factors):\n    return _scaled()\n"
        ),
    }
    through_the_entry = "from pkg.analysis.evaluation import Factors, evaluate_case\n"
    root = package(tmp_path / "entry", {**files, "experiments/run.py": through_the_entry})
    assert problems(root, virtual_policy(**PUBLIC)) == []
    # the same type taken from the module that defines it is the engine's
    # inside, and a private name stays private through the entry too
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
        "a private name of the evaluation entry",
        "BE-05: experiments/run.py:1 → analysis/evaluation.py (_scaled) [eager] — "
        "a private name of the evaluation entry",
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


def test_a2_12_the_real_entry_is_public_inside_the_boundary_and_needed_no_exception(
    policy: dict[str, Any], real: mb.Report
) -> None:
    assert policy["publicEvaluation"] == [ENTRY]
    assert ENTRY in policy["evaluation"]["modules"]
    assert real.problems == []
    # what A2 added is held against what A1 recorded: the same six exceptions,
    # four cycles and eighty writers — none of them names the new module
    assert len(policy["exceptions"]) == 6 and len(policy["lazyCycles"]) == 4
    assert len(real.writers) == 80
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
    experiments.mkdir()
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
            "a private name of the evaluation entry",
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
