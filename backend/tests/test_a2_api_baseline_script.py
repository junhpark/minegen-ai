"""``scripts/a2_api_baseline.py`` — the comparison that says two runs of the
existing what-if / sensitivity API are the same (directive §7, A1-10).

The script is run for real on the reference mines at the parent commit and at
the final commit; what is pinned here is the part a wrong answer would hide
in: when two values count as equal, that a difference is an exit code and not
a line of text, and that a copy of a mine is the same mine — every file with
its size, bytes AND modification time.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "a2_api_baseline.py"


@pytest.fixture(scope="module")
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("a2_api_baseline", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OUTCOME: dict[str, Any] = {
    "status": "AVAILABLE",
    "reason": None,
    "scheduleRebuilt": True,
    "planningNpv": 179155585.09,
    "planningIrr": {"status": "NOT_DEFINED", "annualRate": None, "reason": "no sign change"},
    "firstProductionDay": 325.882972,
    "npvDelta": None,
    "cases": [{"factor": 0.7, "npv": -1.5}, {"factor": 0.8, "npv": 2.5}],
}


@pytest.mark.parametrize(
    ("change", "exact", "tolerant"),
    [
        pytest.param({}, False, False, id="the same"),
        pytest.param({"planningNpv": 179155585.09 + 1e-4}, True, False, id="within the tolerance"),
        pytest.param({"planningNpv": 179155590.0}, True, True, id="outside the tolerance"),
        pytest.param({"reason": ""}, True, True, id="null against an empty text"),
        pytest.param({"npvDelta": 0.0}, True, True, id="null against zero"),
        pytest.param({"scheduleRebuilt": 1}, True, True, id="true against one"),
        pytest.param({"status": "FAILED"}, True, True, id="another status"),
        pytest.param({"firstProductionDay": "325.882972"}, True, True, id="a number as text"),
        pytest.param({"endDay": 1.0}, True, True, id="a field more"),
        pytest.param(
            {"cases": [{"factor": 0.8, "npv": 2.5}, {"factor": 0.7, "npv": -1.5}]},
            True,
            True,
            id="another order",
        ),
        pytest.param({"cases": [{"factor": 0.7, "npv": -1.5}]}, True, True, id="a case fewer"),
        pytest.param(
            {"cases": [{"factor": 0.7, "npv": 1.5}, {"factor": 0.8, "npv": 2.5}]},
            True,
            True,
            id="another sign",
        ),
    ],
)
def test_when_two_answers_are_the_same(
    script: ModuleType, change: dict[str, Any], exact: bool, tolerant: bool
) -> None:
    other = {**OUTCOME, **change}
    assert bool(script.differences(OUTCOME, other)) is exact
    assert bool(script.differences(OUTCOME, other, tolerant=True)) is tolerant
    assert bool(script.differences(other, OUTCOME, tolerant=True)) is tolerant


def test_a_removed_field_and_a_skipped_one(script: ModuleType) -> None:
    less = {k: v for k, v in OUTCOME.items() if k != "reason"}
    assert script.differences(OUTCOME, less, "L.BASE") == ["L.BASE.reason: only in the first"]
    assert script.differences(less, OUTCOME, "L.BASE") == ["L.BASE.reason: only in the second"]
    moved = {**OUTCOME, "sources": {"scenarioRevision": "b"}}
    here = {**OUTCOME, "sources": {"scenarioRevision": "a"}}
    assert script.differences(here, moved) == ["sources.scenarioRevision: 'a' against 'b'"]
    assert script.differences(here, moved, skip=frozenset({"sources"})) == []
    # a sign change across zero is a difference even inside the tolerance
    assert script.differences({"n": 4e-7}, {"n": -4e-7}, tolerant=True) == []
    assert script.differences({"n": 4e-6}, {"n": -4e-6}, tolerant=True) != []


def _run(root: Path, name: str, **over: Any) -> Path:
    run: dict[str, Any] = {
        "source": {"gitSha": name, "gitDirty": False},
        "rows": {
            "L": {
                "fileCount": 21,
                "whatIf": {"BASE": {"httpStatus": 200, "body": dict(OUTCOME)}},
                "sensitivityDefault": {"httpStatus": 200, "body": {"cases": [1, 2, 3]}},
            }
        },
        "additional": [{"setup": "no_timeline", "httpStatus": 200, "body": {"status": "x"}}],
        "openapi": {"sha256": "aa", "paths": 3},
        "problems": [],
        "storeUnchanged": True,
    }
    run.update(over)
    directory = root / name
    directory.mkdir()
    (directory / "responses.json").write_text(json.dumps(run), encoding="utf-8")
    return directory


def test_compare_is_an_exit_code(
    script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    parent = _run(tmp_path, "parent")
    same = _run(tmp_path, "same")
    assert script.main(["compare", str(parent), str(same)]) == 0
    out = capsys.readouterr().out
    assert "verdict EQUAL" in out
    assert "compared: 1 what-if responses, 1 default sensitivities (3 cases)" in out

    moved = json.loads((same / "responses.json").read_text(encoding="utf-8"))
    moved["rows"]["L"]["whatIf"]["BASE"]["body"]["planningNpv"] += 1e-4  # exact: no tolerance
    value = _run(tmp_path, "value", **{k: moved[k] for k in ("rows",)})
    assert script.main(["compare", str(parent), str(value)]) == 1
    out = capsys.readouterr().out
    assert "DIFFERENT rows.L.whatIf.BASE.body.planningNpv:" in out
    assert "verdict DIFFERENT (1)" in out

    status = _run(tmp_path, "status", additional=[{**moved["additional"][0], "httpStatus": 409}])
    assert script.main(["compare", str(parent), str(status)]) == 1
    assert "additional[0].httpStatus: 200 against 409" in capsys.readouterr().out

    api = _run(tmp_path, "api", openapi={"sha256": "bb", "paths": 3})
    assert script.main(["compare", str(parent), str(api)]) == 1
    assert "DIFFERENT openapi: aa against bb" in capsys.readouterr().out

    # a run that itself found a source file changed can never compare equal
    wrote = _run(tmp_path, "wrote", storeUnchanged=False, problems=["L: timeline.json changed"])
    assert script.main(["compare", str(parent), str(wrote)]) == 1
    assert "the second run reported problems" in capsys.readouterr().out


def test_collect_refuses_what_it_cannot_collect_from(
    script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    store.mkdir()
    out = tmp_path / "out"
    base = ["collect", "--store", str(store), "--output-dir", str(out)]
    assert script.main([*base, "--rows", "L,Z"]) == 2
    assert "--rows must name some of L, C1, C2, R" in capsys.readouterr().err
    assert script.main(base) == 2
    assert "has no e1-l-longhole" in capsys.readouterr().err
    (store / "e1-l-longhole").mkdir()
    (store / "e1-l-longhole" / "scenario.json").write_text("{}", encoding="utf-8")
    out.mkdir()
    (out / "responses.json").write_text("{}", encoding="utf-8")
    assert script.main([*base, "--rows", "L"]) == 2
    assert "is not empty" in capsys.readouterr().err
    with pytest.raises(SystemExit) as refused:
        script.main([*base, "--rows", "L", "--measure", "--repeat", "2"])
    assert refused.value.code == 2
    assert not (store / "e1-l-longhole" / "derived").exists()  # nothing was made in the store


def test_a_copy_is_the_same_mine_and_a_change_is_seen(script: ModuleType, tmp_path: Path) -> None:
    source = tmp_path / "mine"
    (source / "derived").mkdir(parents=True)
    (source / "scenario.json").write_text('{"id": "m"}', encoding="utf-8")
    (source / "derived" / "timeline.json").write_text('{"endDay": 1095.0}', encoding="utf-8")
    os.utime(source / "scenario.json", ns=(1_700_000_000_123_456_789, 1_700_000_000_123_456_789))
    before = script.tree_state(source)
    copied = script.copy_tree(source, tmp_path / "copy")
    # size, modification time to the nanosecond and hash: the revision is kept
    assert copied == before
    assert copied["scenario.json"][1] == 1_700_000_000_123_456_789
    assert script.changed(before, script.tree_state(tmp_path / "copy")) == []

    target = tmp_path / "copy" / "derived" / "timeline.json"
    stat = target.stat()
    target.write_text('{"endDay": 1095.5}', encoding="utf-8")
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))  # same size, same time
    assert script.changed(before, script.tree_state(tmp_path / "copy")) == ["derived/timeline.json"]
    target.write_text('{"endDay": 1095.0}', encoding="utf-8")  # same bytes, a later time
    assert script.changed(before, script.tree_state(tmp_path / "copy")) == ["derived/timeline.json"]
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert script.changed(before, script.tree_state(tmp_path / "copy")) == []
    (tmp_path / "copy" / "economics.json").write_text("{}", encoding="utf-8")
    (tmp_path / "copy" / "scenario.json").unlink()
    assert script.changed(before, script.tree_state(tmp_path / "copy")) == [
        "economics.json",
        "scenario.json",
    ]
