"""AC-01H: the CI workflow STRUCTURE, pinned semantically (W1–W7).

The release verdict of this repository is ONE job — ``Release Authority`` in
``.github/workflows/verify-full.yml`` — that re-judges the two component
summaries with ``scripts/verify.py authority``. These tests read the workflow
YAML and pin what makes that judgement trustworthy: the triggers are the ones
the retired ``ci.yml`` had (pull_request + push main — never narrowed), the
backend component keeps the full-history checkout AC-01G LAYER B needs, every
evidence upload can actually see the dotted ``.verification`` directory and
fails when it is empty, and the authority job depends on BOTH components, runs
even when one failed (``if: always()``), and publishes its verdict.

They pin structure, not formatting: keys are located through the parsed YAML,
so an indentation or comment change never fails them, while a removed
trigger, a dropped ``fetch-depth``, an artifact that could be silently empty
or an authority job that could be skipped does. FAST tier by construction.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
FULL = WORKFLOWS / "verify-full.yml"
FAST = WORKFLOWS / "verify-fast.yml"

#: the artifact names an independent reviewer downloads (AC-01H §23)
FULL_ARTIFACTS = {
    "full-backend": "verification-full-backend",
    "full-frontend": "verification-full-frontend",
    # PR #53 review round 3 B3: the guided-workflow browser e2e as its own
    # component (the backend job has no frontend toolchain and would skip it)
    "full-e2e": "verification-full-e2e",
    "release-authority": "verification-release-authority",
}
COMPONENT_JOBS = ("full-backend", "full-frontend", "full-e2e")
FAST_ARTIFACT = "verification-fast"


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), path
    return data


def _triggers(workflow: dict[str, Any]) -> dict[str, Any]:
    # PyYAML parses the bare key `on` as boolean True
    raw = workflow.get("on", workflow.get(True))
    assert raw is not None, "workflow has no trigger block"
    if isinstance(raw, list):
        return {k: None for k in raw}
    if isinstance(raw, str):
        return {raw: None}
    return dict(raw)


def _steps_using(job: dict[str, Any], action: str) -> list[dict[str, Any]]:
    return [s for s in job.get("steps", []) if str(s.get("uses", "")).startswith(action)]


def _run_steps(job: dict[str, Any]) -> list[str]:
    return [str(s["run"]) for s in job.get("steps", []) if "run" in s]


@pytest.fixture(scope="module")
def full() -> dict[str, Any]:
    return _load(FULL)


@pytest.fixture(scope="module")
def fast() -> dict[str, Any]:
    return _load(FAST)


# --------------------------------------------------------------------------- #
# W1 — trigger authority is not narrowed
# --------------------------------------------------------------------------- #


def test_w1_full_runs_on_every_pull_request_and_on_push_to_main(full: dict[str, Any]) -> None:
    """The retired ci.yml ran on ``pull_request`` and ``push: main``. The
    authoritative FULL keeps exactly that reach: never manual-only, label-only,
    main-only or path-filtered."""
    on = _triggers(full)
    assert "pull_request" in on, on
    assert "push" in on, on
    push = on["push"] or {}
    assert "main" in (push.get("branches") or []), push
    # no narrowing filter on either trigger
    for key in ("pull_request", "push"):
        cfg = on.get(key) or {}
        assert not cfg.get("paths") and not cfg.get("paths-ignore"), f"{key} is path-filtered"
        assert not cfg.get("types") or "labeled" not in cfg.get("types", []), (
            f"{key} is label-gated"
        )
    pr = on.get("pull_request") or {}
    assert not pr.get("branches"), "pull_request is restricted to some base branches"


def test_the_three_full_jobs_exist_with_their_public_names(full: dict[str, Any]) -> None:
    jobs = full["jobs"]
    assert set(FULL_ARTIFACTS) <= set(jobs), sorted(jobs)
    assert jobs["release-authority"]["name"] == "Release Authority"


# --------------------------------------------------------------------------- #
# W2 — the backend component keeps AC-01G's full-history checkout
# --------------------------------------------------------------------------- #


def test_w2_backend_component_checks_out_full_history(full: dict[str, Any]) -> None:
    """tests/test_layout_characterization.py extracts ``git archive
    <freeze-sha> backend/src`` on the runner and FAILS (never skips) when the
    commit is absent — a shallow clone would turn LAYER B red."""
    checkouts = _steps_using(full["jobs"]["full-backend"], "actions/checkout")
    assert checkouts, "backend component has no checkout step"
    assert (checkouts[0].get("with") or {}).get("fetch-depth") == 0


# --------------------------------------------------------------------------- #
# W3 / W4 / W6 / W7 — evidence uploads can see .verification and fail when empty
# --------------------------------------------------------------------------- #


def _upload(job: dict[str, Any], name: str) -> dict[str, Any]:
    uploads = [
        s
        for s in _steps_using(job, "actions/upload-artifact")
        if (s.get("with") or {}).get("name") == name
    ]
    assert len(uploads) == 1, f"expected exactly one upload named {name!r}, found {len(uploads)}"
    return uploads[0]


def _assert_evidence_upload(step: dict[str, Any]) -> None:
    with_ = step.get("with") or {}
    assert str(with_.get("path", "")).rstrip("/") == "backend/.verification", with_
    # the pre-AC-01H defect: a dotted directory with include-hidden-files false
    # uploads NOTHING and the step is still green
    assert with_.get("include-hidden-files") is True, with_
    assert with_.get("if-no-files-found") == "error", with_
    # evidence is uploaded on failure too, or a red run leaves no record
    assert step.get("if") == "always()", step


@pytest.mark.parametrize("job_id,artifact", sorted(FULL_ARTIFACTS.items()))
def test_w3_w4_w6_every_full_evidence_upload_is_real(
    full: dict[str, Any], job_id: str, artifact: str
) -> None:
    _assert_evidence_upload(_upload(full["jobs"][job_id], artifact))


def test_w7_fast_evidence_upload_is_real(fast: dict[str, Any]) -> None:
    jobs = fast["jobs"]
    assert len(jobs) == 1
    (job,) = jobs.values()
    _assert_evidence_upload(_upload(job, FAST_ARTIFACT))


# --------------------------------------------------------------------------- #
# W5 — the authority job depends on both components and fails closed
# --------------------------------------------------------------------------- #


def test_w5_release_authority_needs_both_components_and_always_runs(
    full: dict[str, Any],
) -> None:
    job = full["jobs"]["release-authority"]
    assert set(job.get("needs") or []) == set(COMPONENT_JOBS), job.get("needs")
    # a failed or missing component must produce a RECORDED withheld verdict,
    # never a skipped job — so the job runs regardless of upstream outcome
    assert job.get("if") == "always()"
    downloads = _steps_using(job, "actions/download-artifact")
    names = {(s.get("with") or {}).get("name") for s in downloads}
    assert names == {FULL_ARTIFACTS[j] for j in COMPONENT_JOBS}, names
    # a missing artifact must not abort before the verdict is written
    assert all(s.get("continue-on-error") is True for s in downloads), downloads
    runs = "\n".join(_run_steps(job))
    assert "scripts/verify.py authority" in runs
    # both component summaries are passed EVERY time; a missing path is a typed
    # reason inside the verdict (COMPONENT_SUMMARY_MISSING), not a smaller set
    for job_id in COMPONENT_JOBS:
        assert f"{job_id}/verification-summary.json" in runs, job_id


# --------------------------------------------------------------------------- #
# the components run through ONE runner implementation
# --------------------------------------------------------------------------- #


def test_components_run_verify_py_with_exactly_one_component_flag(full: dict[str, Any]) -> None:
    backend = "\n".join(_run_steps(full["jobs"]["full-backend"]))
    frontend = "\n".join(_run_steps(full["jobs"]["full-frontend"]))
    assert "scripts/verify.py full --backend-only" in backend
    assert "--frontend-only" not in backend
    assert "scripts/verify.py full --frontend-only" in frontend
    assert "--backend-only" not in frontend
    # the frontend summary is produced by the runner, never assembled by hand
    assert "verification-summary.json" not in frontend
    e2e = "\n".join(_run_steps(full["jobs"]["full-e2e"]))
    assert "scripts/verify.py full --e2e-only" in e2e
    assert "--backend-only" not in e2e and "--frontend-only" not in e2e
    assert "verification-summary.json" not in e2e
    for job_id in COMPONENT_JOBS:
        runs = _run_steps(full["jobs"][job_id])
        assert not any("verify.py authority" in r for r in runs), (
            f"{job_id} must not aggregate: the verdict belongs to release-authority only"
        )


def test_fast_is_a_pull_request_feedback_loop_not_a_release_gate(fast: dict[str, Any]) -> None:
    on = _triggers(fast)
    assert "pull_request" in on
    runs = "\n".join(_run_steps(next(iter(fast["jobs"].values()))))
    assert "scripts/verify.py fast" in runs
    assert "verify.py authority" not in runs


def test_the_e2e_component_prepares_the_full_toolchain_the_browser_test_needs(
    full: dict[str, Any],
) -> None:
    """Round 3 B3: the browser e2e is a REQUIRED gate, so its job must set up
    Python (backend + pytest), Node (the Vite dev server) and the Playwright
    Chromium — on the backend job the test skips for lack of node_modules,
    which is exactly the gap this job closes."""
    job = full["jobs"]["full-e2e"]
    assert _steps_using(job, "actions/setup-python"), "no Python setup"
    assert _steps_using(job, "actions/setup-node"), "no Node setup"
    runs = "\n".join(_run_steps(job))
    assert "npm ci" in runs
    assert 'pip install -e ".[dev]"' in runs
    assert "playwright install" in runs and "chromium" in runs
    _assert_evidence_upload(_upload(job, FULL_ARTIFACTS["full-e2e"]))


# --------------------------------------------------------------------------- #
# M1 — the pinned verification environment (reproducible gates)
# --------------------------------------------------------------------------- #

#: the ONE pinned set every Python verification install uses (CPython 3.12)
CONSTRAINTS_REL = "constraints/verify-py312.txt"
CONSTRAINTS = ROOT / "backend" / CONSTRAINTS_REL
PINNED_INSTALL = f'python -m pip install -e ".[dev]" -c {CONSTRAINTS_REL}'
#: every job that installs the backend to run a gate: (workflow, job id)
PYTHON_INSTALL_JOBS = (("fast", "fast"), ("full", "full-backend"), ("full", "full-e2e"))
#: tools and libraries a gate's result depends on — each must carry an exact pin
PINNED_PACKAGES = (
    "mypy",
    "ruff",
    "pytest",
    "types-networkx",
    "numpy",
    "scipy",
    "scikit-image",
    "networkx",
    "pydantic",
    "pydantic-core",
    "fastapi",
    "starlette",
    "uvicorn",
    "httpx",
    "pyyaml",
    "playwright",
)


def _pinned_install_problems(workflows: dict[str, dict[str, Any]]) -> list[str]:
    """What is wrong with the pinned install of the three Python jobs — empty
    when every job installs with the constraints, checks the result and keys
    its pip cache on BOTH inputs of the environment."""
    problems: list[str] = []
    for wf, job_id in PYTHON_INSTALL_JOBS:
        job = workflows[wf]["jobs"].get(job_id)
        if job is None:
            problems.append(f"{wf}:{job_id}: job missing")
            continue
        installs = [r for r in _run_steps(job) if "pip install" in r and ".[dev]" in r]
        if len(installs) != 1:
            problems.append(f"{wf}:{job_id}: {len(installs)} backend install steps")
            continue
        run = installs[0]
        step = next(s for s in job["steps"] if s.get("run") == run)
        if step.get("working-directory") != "backend":
            problems.append(f"{wf}:{job_id}: the install does not run in backend/")
        if PINNED_INSTALL not in run:
            problems.append(f"{wf}:{job_id}: the install does not apply {CONSTRAINTS_REL}")
        if "python -m pip check" not in run:
            problems.append(f"{wf}:{job_id}: the installed set is not checked (pip check)")
        if "--upgrade" in run or " -U " in run:
            problems.append(f"{wf}:{job_id}: the install upgrades past the pins")
        setups = _steps_using(job, "actions/setup-python")
        cache_inputs = str(setups[0].get("with", {}).get("cache-dependency-path", "")).split()
        for needed in ("backend/pyproject.toml", f"backend/{CONSTRAINTS_REL}"):
            if needed not in cache_inputs:
                problems.append(f"{wf}:{job_id}: pip cache key ignores {needed}")
        if str(setups[0].get("with", {}).get("python-version")) != "3.12":
            problems.append(f"{wf}:{job_id}: not the Python the pins were resolved for")
    return problems


def test_m1_every_python_gate_installs_the_same_pinned_set(
    full: dict[str, Any], fast: dict[str, Any]
) -> None:
    assert _pinned_install_problems({"full": full, "fast": fast}) == []


@pytest.mark.parametrize(("wf", "job_id"), PYTHON_INSTALL_JOBS)
def test_m1_an_install_without_the_pins_is_detected(wf: str, job_id: str) -> None:
    """Negative control: the same workflows with the constraints dropped from
    ONE job (and, separately, from its cache key) are reported for that job."""
    import copy

    def mutated(edit: Any) -> list[str]:
        workflows = {"full": copy.deepcopy(_load(FULL)), "fast": copy.deepcopy(_load(FAST))}
        edit(workflows[wf]["jobs"][job_id])
        return _pinned_install_problems(workflows)

    def drop_constraint(job: dict[str, Any]) -> None:
        for step in job["steps"]:
            if "pip install" in str(step.get("run", "")):
                step["run"] = str(step["run"]).replace(f" -c {CONSTRAINTS_REL}", "")

    def drop_check(job: dict[str, Any]) -> None:
        for step in job["steps"]:
            if "pip install" in str(step.get("run", "")):
                step["run"] = str(step["run"]).replace("python -m pip check", "true")

    def drop_cache_input(job: dict[str, Any]) -> None:
        for step in _steps_using(job, "actions/setup-python"):
            step["with"]["cache-dependency-path"] = "backend/pyproject.toml"

    here = f"{wf}:{job_id}"
    assert mutated(drop_constraint) == [f"{here}: the install does not apply {CONSTRAINTS_REL}"]
    assert mutated(drop_check) == [f"{here}: the installed set is not checked (pip check)"]
    assert mutated(drop_cache_input) == [f"{here}: pip cache key ignores backend/{CONSTRAINTS_REL}"]


def _pins() -> dict[str, str]:
    """name → exact version of every requirement line of the constraints file"""
    pins: dict[str, str] = {}
    for raw in CONSTRAINTS.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        requirement = line.split(";", 1)[0].strip()
        name, sep, version = requirement.partition("==")
        assert sep == "==" and version, f"not an exact pin: {raw!r}"
        assert name not in pins, f"pinned twice: {name}"
        pins[name.lower().replace("_", "-")] = version
    return pins


def test_m1_the_constraints_file_pins_every_gate_tool_exactly_and_nothing_local() -> None:
    assert CONSTRAINTS.is_file(), f"{CONSTRAINTS_REL} is part of the repository (M1)"
    text = CONSTRAINTS.read_text(encoding="utf-8")
    pins = _pins()
    for name in PINNED_PACKAGES:
        assert name in pins, f"{name} carries no pin"
    # a portable statement of versions: nothing of the machine that generated it
    requirement_lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    for line in requirement_lines:
        assert not line.startswith(("-", "/", ".")), f"an option or a path: {line!r}"
        assert "file:" not in line and " @ " not in line, f"a local source: {line!r}"
        assert "://" not in line, f"a URL: {line!r}"
    assert "minegen" not in pins, "the project itself is never pinned"
    # the header says how the file was produced (the refresh command is reproducible)
    assert "uv pip compile pyproject.toml --extra dev --python-version 3.12" in text
    assert "--exclude-newer" in text


def test_m1_the_pins_satisfy_what_pyproject_supports() -> None:
    """pyproject.toml stays the statement of the supported range: every direct
    dependency (runtime and dev) is pinned, at or above its declared floor."""
    import tomllib

    project = tomllib.loads((ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8"))
    declared = [*project["project"]["dependencies"]]
    declared += project["project"]["optional-dependencies"]["dev"]
    pins = _pins()

    def key(version: str) -> tuple[int, ...]:
        return tuple(int(p) for p in version.split(".") if p.isdigit())

    for spec in declared:
        name = spec.split(">=")[0].split("[")[0].strip().lower().replace("_", "-")
        assert name in pins, f"{name} (declared in pyproject) is not pinned"
        if ">=" in spec:
            floor = spec.split(">=")[1].strip()
            assert key(pins[name]) >= key(floor), f"{name}=={pins[name]} is below the floor {floor}"


def test_m1_local_setup_and_docs_use_the_same_pinned_install() -> None:
    backend_script = (ROOT / "scripts" / "bin" / "backend").read_text(encoding="utf-8")
    # the same command CI runs, the same check, re-run when EITHER input changes
    assert 'python -m pip install -e ".[dev]" -c "$constraints"' in backend_script
    assert f'constraints="{CONSTRAINTS_REL}"' in backend_script
    assert "python -m pip check" in backend_script
    assert 'want="$(sha256_of pyproject.toml) $(sha256_of "$constraints") $mode"' in backend_script
    # the stamp is dropped BEFORE the install and written only after install + check
    order = [
        backend_script.index('rm -f "$stamp"'),
        backend_script.index('python -m pip install -e ".[dev]" -c "$constraints"'),
        backend_script.index("python -m pip check"),
        backend_script.index('printf \'%s\\n\' "$want" >"$stamp"'),
    ]
    assert order == sorted(order)
    assert "set -euo pipefail" in backend_script
    # no unconditional upgrade of pip past what the interpreter ships
    assert "--upgrade pip" not in backend_script
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert PINNED_INSTALL in readme and "python -m pip check" in readme
    verification = (ROOT / "docs" / "verification.md").read_text(encoding="utf-8")
    assert PINNED_INSTALL in verification
    assert "uv pip compile pyproject.toml --extra dev --python-version 3.12" in verification


def test_m1_the_runtime_image_gets_the_pins_and_no_dev_tools() -> None:
    dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY constraints ./constraints" in dockerfile
    assert f"pip install --no-cache-dir -e . -c {CONSTRAINTS_REL}" in dockerfile
    assert "[dev]" not in dockerfile
