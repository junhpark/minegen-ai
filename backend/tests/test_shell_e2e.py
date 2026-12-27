"""Hardening H1 §4.5 — the guided-workflow shell, end to end in a real browser.

One BASELINE mine is driven through the shell exactly as a user would:
Setup (Create mine → Method) → Layout (Option 1, Activate) → Levels →
Excavation → Network → Capability → Production → Schedule → Communication →
Sensors → Analysis → Export (MineExchange download). Then "Reset from here"
on Levels: the confirm dialog lists the backend reset plan verbatim, the
closure is deleted, and Levels regenerates from that stage. At every stop at
most ONE enabled primary button exists in the DOM.

Hardening PR-2 (§5 header: "e2e: BASELINE + CUT_AND_FILL 데모
Setup→Analysis→Export"): the stack also carries the CUT_AND_FILL demo, baked
into the temporary data directory through the application's own routes
(``minegen.demos.bake``) before the servers start, and a second test opens
it from File › Demos — read-only demo mode (badge, demo panel, ONE primary
"Clone to edit", 4D Loop on, the 4D results card), the full-window Analysis
workspace (no canvas, KPI tiles, Show 3D context) and the Export download.

Hardening PR-10 (R0 review B1 / B2): the same stack also serves the
PRODUCTION bundle of this tree (``npm run build`` + ``vite preview``), where
the lazily loaded parts of the shell are real chunks. Each of those tests
starts in a NEW browser context, registers its request interception BEFORE
the first navigation, takes the chunk file names from the build output and
asserts the interception really fired: the Analysis chunk HELD (the stage
must not complete before the workspace is shown), and the Analysis, 4D
results, shared charting and Walk runtime chunks REFUSED (the failure stays
in its own place, the shell keeps working, and a retry is a new request).

The stack is real: a uvicorn backend on a temporary data directory and the
Vite dev server pointed at it, both on free ports; the browser is the
Playwright Chromium (``MINEGEN_E2E_CHROMIUM`` or the Playwright default).
Every server (backend, dev, preview) runs in its own process group and is
stopped as a group at teardown (``_stop_process_group``): ``npm`` / ``npx``
only launch the ``node`` process that serves.
The test is skipped — never silently passed — when Playwright, Node or the
browser are unavailable — unless ``MINEGEN_E2E_REQUIRED=1`` (the FULL e2e
release gate, PR #53 review round 3 B3), where every such condition is a
FAILURE: a required gate never skips. Marker ``e2e`` + ``slow`` (FULL only).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

#: round 3 B3 — under the release gate a missing prerequisite fails the test
REQUIRED = os.environ.get("MINEGEN_E2E_REQUIRED") == "1"


def _unavailable(reason: str) -> None:
    """Skip, or FAIL when the e2e is a required gate (a skip is not evidence)."""
    if REQUIRED:
        pytest.fail(f"required browser e2e cannot run: {reason}")
    pytest.skip(reason)


if REQUIRED:
    import playwright.sync_api as playwright  # a missing Playwright fails collection
else:
    playwright = pytest.importorskip("playwright.sync_api")

REPO = Path(__file__).resolve().parents[2]
FRONTEND = REPO / "frontend"
BACKEND_SRC = REPO / "backend" / "src"

# troika-three-text (drei <Text>) resolves fallback fonts from a CDN; without
# network the pending resolution stalls React commits, so the test serves a
# hermetic resolver + a local TTF through a request route when one exists.
LOCAL_FONTS = [
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/usr/share/fonts/truetype/freefont/FreeSans.ttf"),
]
FONT_CDN = "https://cdn.jsdelivr.net/**"

JOB_TIMEOUT_MS = 420_000


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_http(url: str, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    last: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as res:
                if res.status < 500:
                    return
        except Exception as e:
            last = e
        time.sleep(0.25)
    raise RuntimeError(f"{url} not reachable: {last}")


def _signal_group(pgid: int, sig: int) -> bool:
    """Send ``sig`` to a process group (``0`` only probes it). ``False`` when no
    member is left to signal: ESRCH, or EPERM — how macOS answers for a group
    whose members have all exited and are not reaped yet."""
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _stop_process_group(proc: subprocess.Popen[bytes], timeout: float = 10.0) -> None:
    """Stop a server that was started with ``start_new_session=True``: SIGTERM
    to its whole process group, a bounded wait, SIGKILL for what is still there.

    The GROUP, because ``npm`` / ``npx`` only launch the server: it is their
    ``node`` child, and terminating the launcher alone leaves that child
    serving — one orphaned ``vite`` (parent PID 1) per run of this module. The
    wait covers the group for the same reason. Measured on the dev server: the
    launcher is reaped ≈ 4 ms after the signal, the server exits 0.1–0.2 s
    after the signal — a wait on the launcher alone returns while the server
    is still there, and its kill fallback could never reach the server.

    An exited member counts until its new parent reaps it: at once under a
    real init; where PID 1 never reaps, the wait runs to its bound and the
    SIGKILL finds nothing to kill."""
    _signal_group(proc.pid, signal.SIGTERM)
    deadline = time.monotonic() + timeout
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=timeout)  # reaps the launcher, the group leader
    while _signal_group(proc.pid, 0):
        if time.monotonic() >= deadline:
            _signal_group(proc.pid, signal.SIGKILL)
            return
        time.sleep(0.05)


def _chromium_path() -> str | None:
    explicit = os.environ.get("MINEGEN_E2E_CHROMIUM")
    if explicit and Path(explicit).exists():
        return explicit
    root = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if root and (Path(root) / "chromium").exists():
        return str(Path(root) / "chromium")
    return None


#: hardening PR-2 H4 — the demo the second test opens (baked in-process)
DEMO_ID = "demo-tabular-cut-fill"


def _bake_cut_fill_demo(demos_dir: Path) -> None:
    """Bake the CUT_AND_FILL demo recipe into ``demos_dir`` exactly as
    ``scripts/bake_demos.py`` does (the same baker, the same routes), so the
    backend started on this data directory serves it read-only."""
    sys.path.insert(0, str(BACKEND_SRC))
    from minegen.demos.bake import DEMO_RECIPES, DemoBaker, write_index

    recipe = next(r for r in DEMO_RECIPES if r.id == DEMO_ID)
    baker = DemoBaker(demos_dir)
    try:
        entry = baker.bake(recipe)
    finally:
        baker.close()
    write_index(demos_dir, [entry], "shell-e2e")


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    if shutil.which("npm") is None or not (FRONTEND / "node_modules").exists():
        _unavailable("frontend toolchain (npm + node_modules) not available")
    data_dir = tmp_path_factory.mktemp("shell-e2e-data")
    _bake_cut_fill_demo(data_dir / "demos")
    api_port, web_port, production_port = _free_port(), _free_port(), _free_port()
    api = f"http://127.0.0.1:{api_port}"
    web = f"http://127.0.0.1:{web_port}"
    # hardening PR-10: the production bundle is served on its own origin
    production_web = f"http://127.0.0.1:{production_port}"
    env = {
        **os.environ,
        "MINEGEN_DATA_DIR": str(data_dir),
        "MINEGEN_CORS_ORIGINS": json.dumps([web, production_web]),
        # PR #54 review B1: the e2e bakes its one demo itself (above); the
        # server under test must not start baking the other two
        "MINEGEN_DEMOS_AUTOBAKE": "0",
    }
    backend = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "minegen.main:app",
            "--app-dir",
            str(BACKEND_SRC),
            "--host",
            "127.0.0.1",
            "--port",
            str(api_port),
            "--log-level",
            "warning",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        # its own process group, stopped as a group in the teardown below
        start_new_session=True,
    )
    frontend = subprocess.Popen(
        [
            "npm",
            "run",
            "--silent",
            "dev",
            "--",
            "--host",
            "127.0.0.1",
            "--port",
            str(web_port),
            "--strictPort",
        ],
        cwd=FRONTEND,
        # PR-3 round 4: the UI defaults to Korean; this test reads the ENGLISH
        # source strings, so the dev server is pinned to `en` and the Korean
        # default is exercised explicitly through the language switch below
        env={**os.environ, "VITE_API_BASE_URL": api, "VITE_DEFAULT_LOCALE": "en"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        # its own process group: terminating `npm` alone leaves its node child
        # (the dev server itself) serving
        start_new_session=True,
    )
    try:
        _wait_http(f"{api}/api/v1/health", 60)
        _wait_http(web, 60)
        yield {
            "api": api,
            "web": web,
            "data_dir": data_dir,
            "production_web": production_web,
            "production_port": production_port,
        }
    finally:
        for proc in (frontend, backend):
            _stop_process_group(proc)


def _route_font_cdn(page: Any) -> None:
    """Serve the 3D label font resolver hermetically (see ``LOCAL_FONTS``)."""
    font = next((f for f in LOCAL_FONTS if f.exists()), None)
    if font is None:
        return
    font_bytes = font.read_bytes()

    def route_cdn(route: Any, request: Any) -> None:
        url = request.url
        if "codepoint-index" in url:
            body = '[1,{"en":{"latin":"' + "o" * 43 + '"}}]'
            route.fulfill(status=200, content_type="application/json", body=body)
        elif "font-meta" in url:
            body = (
                '[1,{"id":"latin","typeforms":{"sans-serif":{"normal":[400]}},"ranges":"0-FFFF"}]'
            )
            route.fulfill(status=200, content_type="application/json", body=body)
        elif "font-files" in url:
            route.fulfill(status=200, content_type="font/ttf", body=font_bytes)
        else:
            route.abort()

    page.route(FONT_CDN, route_cdn)


@pytest.fixture(scope="module")
def chromium() -> Iterator[Any]:
    """ONE Playwright Chromium for the module: the dev-server page of the two
    flow tests and the fresh contexts of the production-build tests."""
    exe = _chromium_path()
    with playwright.sync_playwright() as p:
        try:
            launched = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        except Exception as e:
            _unavailable(f"Playwright Chromium not available: {str(e)[:120]}")
            raise
        yield launched
        launched.close()


@pytest.fixture(scope="module")
def browser(stack: dict[str, Any], chromium: Any) -> Iterator[tuple[Any, list[str]]]:
    pg = chromium.new_page(viewport={"width": 1600, "height": 950})
    _route_font_cdn(pg)
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(stack["web"])
    pg.wait_for_selector('[data-testid="flow-graph"]', timeout=60_000)
    yield pg, errors


# --------------------------------------------------------------------------- #
# shell helpers (DOM contracts of the shell — data-testid / data-* only)
# --------------------------------------------------------------------------- #


def _primaries(page: Any) -> int:
    return int(page.locator('button[data-variant="primary"]:enabled').count())


def _current_stage(page: Any) -> str | None:
    loc = page.locator('[data-testid="flow-graph"] [aria-current="step"]')
    return str(loc.get_attribute("data-stage")) if loc.count() else None


def _assert_single_primary(page: Any, where: str) -> None:
    n = _primaries(page)
    assert n <= 1, f"{n} enabled primary buttons at {where}"


def _glyphs(page: Any) -> dict[str, str]:
    return {
        str(e.get_attribute("data-stage")): str(e.get_attribute("data-glyph"))
        for e in page.locator('[data-testid="flow-graph"] button').all()
    }


def _wait_glyph(page: Any, stage: str, glyph: str, timeout: int = JOB_TIMEOUT_MS) -> None:
    try:
        page.wait_for_selector(
            f'[data-testid="flow-graph"] [data-stage="{stage}"][data-glyph="{glyph}"]',
            timeout=timeout,
        )
    except playwright.TimeoutError as e:
        # the failure names the flow graph as it IS, not only the glyph it waited for
        raise AssertionError(f"{stage} never became {glyph}; flow = {_glyphs(page)}") from e


def _click_stage(page: Any, stage: str) -> None:
    page.click(f'[data-testid="flow-graph"] [data-stage="{stage}"]')
    page.wait_for_selector(
        f'[data-testid="flow-graph"] [data-stage="{stage}"][aria-current="step"]'
    )
    _assert_single_primary(page, f"stage {stage}")


def _controls(page: Any, text: str) -> Any:
    return page.locator('[data-testid="controls-host"] button', has_text=text)


def _generate(page: Any, stage: str, button: str, timeout: int = JOB_TIMEOUT_MS) -> None:
    _click_stage(page, stage)
    _controls(page, button).first.click()
    _wait_glyph(page, stage, "DONE", timeout)
    _assert_single_primary(page, f"after {stage}")


# --------------------------------------------------------------------------- #
# the flow
# --------------------------------------------------------------------------- #


def test_baseline_setup_to_export_single_primary_and_reset(
    browser: tuple[Any, list[str]], stack: dict[str, Any]
) -> None:
    page, errors = browser
    # 1 Setup › Scenario: ONE primary — Create mine (create + world in one step)
    assert _current_stage(page) == "SCENARIO"
    assert _primaries(page) == 1
    _controls(page, "Create mine").click()
    _wait_glyph(page, "SCENARIO", "DONE", 180_000)
    page.wait_for_selector('[data-testid="flow-graph"] [data-stage="METHOD"][aria-current="step"]')
    _assert_single_primary(page, "Method")
    # the mine exists on disk under the temporary data dir
    scenarios = list((stack["data_dir"] / "scenarios").iterdir())
    assert len(scenarios) == 1
    assert (scenarios[0] / "arrays.npz").exists()

    # 1 Setup › Access (PR #54 review B3): the access strategy is declared
    # BEFORE the layout — Ramp only is done already; Ramp + Shaft is applied
    # through the scenario PUT behind the reset-plan confirmation and makes
    # Shafts a real (waiting) stage instead of an optional one
    _wait_glyph(page, "ACCESS", "DONE")
    _wait_glyph(page, "SHAFTS", "OPTIONAL")
    _click_stage(page, "ACCESS")
    assert _primaries(page) == 0  # a clean declaration offers no primary action
    page.check('[data-testid="access-ramp-shaft"]')
    page.wait_for_selector('[data-testid="shaft-editor"] [data-testid="shaft-spec"]')
    suggest = page.locator('[data-testid="shaft-editor"] button:has-text("Suggest collar")')
    assert suggest.count() == 0  # no level development yet: the planner derives the collar
    _assert_single_primary(page, "Access with a dirty declaration")
    _controls(page, "Apply access strategy").click()
    page.wait_for_selector('[data-testid="access-will-delete"], [role="dialog"]')
    page.click('[role="dialog"] button:has-text("Apply access strategy")')
    _wait_glyph(page, "ACCESS", "DONE", 180_000)
    _wait_glyph(page, "SHAFTS", "WAITING")
    assert _primaries(page) == 0
    page.wait_for_selector('[data-testid="access-ramp-shaft"]:checked')

    # 2 Design › Layout: Generate → Option 1 → Activate
    _click_stage(page, "LAYOUT")
    _controls(page, "Generate candidates").click()
    page.wait_for_selector(
        '[data-testid="controls-host"] button:has-text("Option 1")', timeout=JOB_TIMEOUT_MS
    )
    rows = page.locator('[data-testid="controls-host"] [aria-label="layout candidates"] button')
    assert rows.first.inner_text().startswith("Option 1")
    _controls(page, "Activate").first.click()
    _wait_glyph(page, "LAYOUT", "DONE")
    _assert_single_primary(page, "after activate")

    # Levels, Excavation (ramp mesh first, then development mesh)
    _generate(page, "LEVELS", "Generate level development")
    _click_stage(page, "EXCAVATION")
    _controls(page, "Generate ramp tunnel mesh").click()
    page.wait_for_selector(
        '[data-testid="controls-host"] button:has-text("Regenerate ramp tunnel mesh"):enabled',
        timeout=JOB_TIMEOUT_MS,
    )
    _assert_single_primary(page, "between the two meshes")
    _controls(page, "Generate development mesh").click()
    _wait_glyph(page, "EXCAVATION", "DONE")

    # Shafts (PR #54 review B3): PLAN the declared shaft, then its mesh — the
    # stage is done only with both; the declaration itself is not editable here
    _click_stage(page, "SHAFTS")
    assert page.locator('[data-testid="controls-host"] [data-testid="shaft-editor"]').count() == 0
    _controls(page, "Plan shafts").click()
    page.wait_for_selector(
        '[data-testid="controls-host"] button:has-text("Generate shaft mesh"):enabled',
        timeout=JOB_TIMEOUT_MS,
    )
    _wait_glyph(page, "SHAFTS", "NEXT")  # the plan alone is not the stage: still next
    _assert_single_primary(page, "between the shaft plan and its mesh")
    _controls(page, "Generate shaft mesh").click()
    _wait_glyph(page, "SHAFTS", "DONE")
    assert (scenarios[0] / "derived" / "shaft_mesh.glb").exists()

    # 3 Network · 4 Mining · 5 Systems
    _generate(page, "NETWORK", "Build network")
    _generate(page, "CAPABILITY", "Build capabilities")
    _generate(page, "PRODUCTION", "Generate Stopes")
    _generate(page, "SCHEDULE", "Schedule development")
    _generate(page, "COMMUNICATION", "Plan communication")
    _generate(page, "SENSORS", "Place sensors")

    # 6 Analysis is NEXT once the Systems stages are done (review round 2 S2:
    # the guided flow has no dead end). Round 3 B1: opened from the 4D VIEW it
    # must still show the centre workspace — the stage click alone never
    # completes it, the shown workspace does
    _wait_glyph(page, "ANALYSIS", "NEXT")
    _wait_glyph(page, "EXPORT", "WAITING")
    page.click('[data-testid="view-switcher"] button:has-text("4D")')
    page.wait_for_selector('[data-testid="flow-graph"]')
    assert page.locator('[data-testid="analysis-center"]').count() == 0
    # PR-2 H3 §7: the 4D view carries Restart / Play / Loop / speed and the
    # backend time-series results card in the right column
    for tid in ("timeline-restart", "timeline-play", "timeline-loop", "timeline-speed-20"):
        assert page.locator(f'[data-testid="{tid}"]').count() == 1, tid
    page.wait_for_selector('[data-testid="fourd-results"]')
    _click_stage(page, "ANALYSIS")
    page.wait_for_selector('[data-testid="analysis-center"]')
    assert _primaries(page) == 0
    # PR-2 H3 §8.3: the Analysis workspace is full-window — no canvas unless
    # "Show 3D context" is on — and heads every tab with the KPI tiles
    assert page.locator("canvas").count() == 0
    page.wait_for_selector('[data-testid="analysis-kpis"]')
    page.check('[data-testid="analysis-show-3d"]')
    page.wait_for_selector("canvas")
    assert page.locator('[data-testid="analysis-center"][data-split="true"]').count() == 1
    page.uncheck('[data-testid="analysis-show-3d"]')
    page.wait_for_selector("canvas", state="detached")
    _wait_glyph(page, "ANALYSIS", "DONE")
    _wait_glyph(page, "EXPORT", "NEXT")

    # 7 Export: the MineExchange bundle downloads, which completes the stage
    _click_stage(page, "EXPORT")
    with page.expect_download(timeout=JOB_TIMEOUT_MS) as dl:
        _controls(page, "Export MineExchange").click()
    assert dl.value.suggested_filename.endswith(".zip")
    _wait_glyph(page, "EXPORT", "DONE")

    # Reset from Levels: the dialog lists the backend plan; the closure is deleted
    derived = scenarios[0] / "derived"
    assert (derived / "levels.json").exists() and (derived / "network.json").exists()
    _click_stage(page, "LEVELS")
    page.click('[data-testid="reset-from-here"]')
    page.wait_for_selector('[data-testid="reset-will-delete"]')
    listed = page.locator('[data-testid="reset-will-delete"] li').all_inner_texts()
    assert "levels.json" in listed and "network.json" in listed and "timeline.json" in listed
    assert "shafts.json" in listed and "shaft_mesh.json" in listed  # planned on the levels
    assert "layout_v2_selected.json" not in listed  # upstream is never part of the closure
    page.click('[role="dialog"] button:has-text("Delete")')
    _wait_glyph(page, "LEVELS", "NEXT")
    # review round 2 S1 / S2: Excavation waits for Levels (the tunnel survives
    # the reset, rule 74, but the stage is not next), and the viewer-completed
    # Analysis / Export wait again behind the broken chain
    _wait_glyph(page, "EXCAVATION", "WAITING")
    _wait_glyph(page, "ANALYSIS", "WAITING")
    _wait_glyph(page, "EXPORT", "WAITING")
    assert not (derived / "levels.json").exists()
    assert not (derived / "network.json").exists()
    assert (derived / "layout_v2_selected.json").exists()
    _assert_single_primary(page, "after reset")
    # …and the stage regenerates from here
    _controls(page, "Generate level development").click()
    _wait_glyph(page, "LEVELS", "DONE")
    assert (derived / "levels.json").exists()
    # round 3 B2: rebuilding the whole chain on the NEW mine state brings
    # Analysis back as NEXT — the completions established on the previous
    # mine never revive (Export stays WAITING behind it) — and showing the
    # workspace again completes it for the new revision
    _click_stage(page, "EXCAVATION")
    _controls(page, "Generate development mesh").click()
    _wait_glyph(page, "EXCAVATION", "DONE")
    # the declared shaft survives the reset (it is the scenario's), its plan does not
    _wait_glyph(page, "SHAFTS", "NEXT")
    _click_stage(page, "SHAFTS")
    _controls(page, "Plan shafts").click()
    page.wait_for_selector(
        '[data-testid="controls-host"] button:has-text("Generate shaft mesh"):enabled',
        timeout=JOB_TIMEOUT_MS,
    )
    _controls(page, "Generate shaft mesh").click()
    _wait_glyph(page, "SHAFTS", "DONE")
    _generate(page, "NETWORK", "Build network")
    _generate(page, "CAPABILITY", "Build capabilities")
    _generate(page, "PRODUCTION", "Generate Stopes")
    _generate(page, "SCHEDULE", "Schedule development")
    _generate(page, "COMMUNICATION", "Plan communication")
    _generate(page, "SENSORS", "Place sensors")
    _wait_glyph(page, "ANALYSIS", "NEXT")
    _wait_glyph(page, "EXPORT", "WAITING")
    _click_stage(page, "ANALYSIS")
    page.wait_for_selector('[data-testid="analysis-center"]')
    _wait_glyph(page, "ANALYSIS", "DONE")
    _wait_glyph(page, "EXPORT", "NEXT")

    # PR-3 — the ribbon: the Analysis tab's band carries the workspace tabs and
    # the band's quick access carries the two ways back on every tab
    assert page.locator('[data-testid="ribbon-band"][data-tab="ANALYSIS"]').count() == 1
    assert page.locator('[data-tool="analysis-ECONOMICS"]').count() == 1
    assert page.locator('[data-testid="ribbon-quick-access"] [data-tool="reset-mine"]').count() == 1
    # the View tab changes no stage (the band shows the viewport tools)
    page.click('[data-testid="ribbon-tabs"] [data-step="VIEW"]')
    page.wait_for_selector('[data-testid="ribbon-band"][data-tab="VIEW"]')
    assert _current_stage(page) == "ANALYSIS"
    # PR-3 round 4 — the UI language: Korean renders the same contract (the
    # app tree remounts, stage and artifacts untouched), English comes back
    page.click('[data-testid="locale-switch"] [data-locale="ko"]')
    page.wait_for_selector('[data-testid="ribbon-tabs"] [data-step="SETUP"]:has-text("설정")')
    assert page.locator("html").get_attribute("lang") == "ko"
    assert _current_stage(page) == "ANALYSIS"
    page.click('[data-testid="locale-switch"] [data-locale="en"]')
    page.wait_for_selector('[data-testid="ribbon-tabs"] [data-step="SETUP"]:has-text("Setup")')
    assert page.locator("html").get_attribute("lang") == "en"
    # a flow-dock node is the way back to a stage: Design › Layout
    page.click('[data-testid="flow-graph"] [data-stage="LAYOUT"]')
    page.wait_for_selector('[data-testid="ribbon-band"][data-tab="DESIGN"]')
    assert _current_stage(page) == "LAYOUT"
    _assert_single_primary(page, "Layout from the flow dock")

    # PR-3 — "Reset mine": the backend from=WORLD plan is listed, confirming
    # regenerates the world from the same seed and clears every design
    # artifact (rules 40 / 46 / 119); the world itself stays, Layout is NEXT
    assert (scenarios[0] / "arrays.npz").exists()
    page.click('[data-tool="reset-mine"]')
    page.wait_for_selector('[data-testid="reset-mine-will-delete"]')
    listed = page.locator('[data-testid="reset-mine-will-delete"] li').all_inner_texts()
    assert "layout_v2.json" in listed and "levels.json" in listed and "timeline.json" in listed
    page.click('[role="dialog"] button:has-text("Clear design & regenerate world")')
    _wait_glyph(page, "LAYOUT", "NEXT", timeout=JOB_TIMEOUT_MS)
    page.wait_for_selector('[role="dialog"]', state="detached")
    _wait_glyph(page, "SCENARIO", "DONE")
    _wait_glyph(page, "LEVELS", "WAITING")
    assert not (derived / "layout_v2.json").exists()
    assert not (derived / "levels.json").exists()
    assert (scenarios[0] / "arrays.npz").exists()
    assert _current_stage(page) == "LAYOUT"
    _assert_single_primary(page, "after Reset mine")
    assert errors == []


def test_cut_fill_demo_opens_read_only_then_analysis_and_export(
    browser: tuple[Any, list[str]], stack: dict[str, Any]
) -> None:
    """Hardening PR-2 H4 — File › Demos › the CUT_AND_FILL demo: read-only
    demo mode, then Analysis (full-window) and the Export download."""
    page, errors = browser
    demos_dir = stack["data_dir"] / "demos"
    before = {
        str(p.relative_to(demos_dir)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(demos_dir.rglob("*"))
        if p.is_file()
    }
    page.click('header button:has-text("File")')
    page.click('[role="menu"] [role="menuitem"]:has-text("Demos")')
    page.wait_for_selector('[data-testid="demo-list"] button:not([disabled])')
    page.click('[data-testid="demo-list"] button:not([disabled])')
    # demo mode: the badge, the demo panel instead of the controls host,
    # exactly ONE primary ("Clone to edit"), no "Reset from here"
    page.wait_for_selector('[data-testid="demo-badge"]')
    page.wait_for_selector('[data-testid="demo-panel"]')
    assert page.locator('[data-testid="controls-host"]').count() == 0
    assert page.locator('[data-testid="reset-from-here"]').count() == 0
    # PR-3: the ribbon band is there, its quick-access reset tools are not (viewer-only)
    page.wait_for_selector('[data-testid="ribbon-band"]')
    assert page.locator('[data-testid="ribbon-quick-access"]').count() == 0
    assert page.locator('[data-tool="reset-mine"]').count() == 0
    assert _primaries(page) == 1
    # text_content, not inner_text: the button's `plate` style upper-cases its rendering
    primary = page.locator('button[data-variant="primary"]:enabled').text_content() or ""
    assert primary.strip() == "Clone to edit", primary
    assert page.locator('[data-testid="demo-auto-tour"]').is_checked()
    # every baked stage reads DONE in the flow graph (the demo's artifacts)
    for stage in ("SCENARIO", "LAYOUT", "LEVELS", "NETWORK", "PRODUCTION", "SCHEDULE"):
        _wait_glyph(page, stage, "DONE")
    # 4D: Loop is on for a demo; the results card reads the backend series
    page.click('[data-testid="view-switcher"] button:has-text("4D")')
    page.wait_for_selector('[data-testid="timeline-loop"]')
    # Loop is a toggle BUTTON (aria-pressed), on for a demo
    assert page.locator('[data-testid="timeline-loop"]').get_attribute("aria-pressed") == "true"
    page.wait_for_selector('[data-testid="fourd-results"]')
    # Analysis: full-window, KPI tiles, the Sensitivity tab's what-if label
    _click_stage(page, "ANALYSIS")
    page.wait_for_selector('[data-testid="analysis-center"]')
    assert page.locator("canvas").count() == 0
    page.wait_for_selector('[data-testid="analysis-kpis"]')
    page.click('[data-testid="analysis-center"] button:has-text("Sensitivity")')
    page.wait_for_selector('[data-testid="what-if-label"]', timeout=JOB_TIMEOUT_MS)
    assert page.locator('[data-testid="what-if-form"]').count() == 1
    # Export stays available for a demo (its controls host is shown there)
    _click_stage(page, "EXPORT")
    with page.expect_download(timeout=JOB_TIMEOUT_MS) as dl:
        _controls(page, "Export MineExchange").click()
    assert dl.value.suggested_filename.endswith(".zip")
    # nothing in the demo directory moved: byte- and stat-identical
    after = {
        str(p.relative_to(demos_dir)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(demos_dir.rglob("*"))
        if p.is_file()
    }
    assert after == before
    assert errors == []


# --------------------------------------------------------------------------- #
# hardening PR-10 (R0 review B1 / B2) — the lazy chunks of the PRODUCTION build,
# held and refused
# --------------------------------------------------------------------------- #

VIEW = '[data-testid="view-switcher"] button[data-view="{}"]'
ANALYSIS_WORKSPACE = '[data-testid="analysis-workspace"]'
LAZY_ERROR = '[data-testid="lazy-error"][data-area="{}"]'
WALK_NOTICE = '[data-testid="walk-unavailable"]'
#: the Walk HUD's position readout — written by the running player only
WALK_READOUT_JS = "document.body.innerText.match(/RL\\s+-?\\d+\\s+m\\s+CH\\s+\\d+\\s+m/) !== null"
#: the 4D day readout has left the first day
DAY_ADVANCED_JS = """() => {
    const m = document.body.innerText.match(/day (\\d+\\.\\d) \\/ \\d+/)
    return m !== null && Number(m[1]) > 0
}"""
#: gives a WRONG state time to show up before a negative assertion — never a pass criterion
SETTLE_MS = 1500


@pytest.fixture(scope="module")
def production(
    stack: dict[str, Any], tmp_path_factory: pytest.TempPathFactory
) -> Iterator[dict[str, Any]]:
    """The production bundle of THIS tree, built into a temporary directory
    and served by ``vite preview`` against the stack's backend, plus the names
    of its lazy chunks read from the build output."""
    dist = tmp_path_factory.mktemp("shell-e2e-dist")
    build = subprocess.run(
        ["npm", "run", "--silent", "build", "--", "--outDir", str(dist), "--emptyOutDir"],
        cwd=FRONTEND,
        env={**os.environ, "VITE_API_BASE_URL": stack["api"], "VITE_DEFAULT_LOCALE": "en"},
        capture_output=True,
        text=True,
        timeout=1200,
        check=False,
    )
    assert build.returncode == 0, (
        f"npm run build failed:\n{build.stdout[-1500:]}\n{build.stderr[-1500:]}"
    )
    assets = dist / "assets"

    def chunk(prefix: str) -> str:
        names = sorted(p.name for p in assets.glob(f"{prefix}-*.js"))
        assert len(names) == 1, f"{prefix}: expected one chunk, found {names}"
        return names[0]

    def static_imports(name: str) -> set[str]:
        return set(re.findall(r'from"\./([^"]+\.js)"', (assets / name).read_text()))

    analysis, fourd, walk = (
        chunk("AnalysisWorkspace"),
        chunk("FourDResults"),
        chunk("WalkthroughRuntime"),
    )
    # what index.html loads up front; a lazy chunk among them would be no lazy chunk
    entry = set(re.findall(r"/assets/([\w.-]+\.js)", (dist / "index.html").read_text()))
    assert not entry & {analysis, fourd, walk}, entry
    # the charting chunk: imported statically by BOTH chart routes, by nothing loaded up front
    shared = (static_imports(analysis) & static_imports(fourd)) - entry
    assert len(shared) == 1, f"expected one shared charting chunk, found {shared}"
    preview = subprocess.Popen(
        [
            "npx",
            "vite",
            "preview",
            "--outDir",
            str(dist),
            "--host",
            "127.0.0.1",
            "--port",
            str(stack["production_port"]),
            "--strictPort",
        ],
        cwd=FRONTEND,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        # its own process group: terminating `npx` alone leaves its node child serving
        start_new_session=True,
    )
    try:
        _wait_http(stack["production_web"], 60)
        yield {
            "web": stack["production_web"],
            "chunks": {"analysis": analysis, "fourd": fourd, "charts": shared.pop(), "walk": walk},
        }
    finally:
        _stop_process_group(preview)


class _ChunkGate:
    """ONE chunk of the production build under the test's control: every
    request for it is counted and HELD (parked until ``allow``) or REFUSED
    (aborted until ``allow``). Registered before the first navigation."""

    def __init__(self, page: Any, name: str, mode: str) -> None:
        assert mode in ("hold", "refuse")
        self.name = name
        self.requests = 0
        self._mode = mode
        self._parked: list[Any] = []
        page.route(f"**/assets/{name}", self._handle)

    def _handle(self, route: Any) -> None:
        self.requests += 1
        if self._mode == "hold":
            self._parked.append(route)
        elif self._mode == "refuse":
            route.abort()
        else:
            route.continue_()

    def allow(self) -> None:
        """The network is back: parked requests continue, later ones pass."""
        self._mode = "allow"
        parked, self._parked = self._parked, []
        for route in parked:
            route.continue_()

    def wait_requested(self, page: Any, more_than: int = 0, timeout: float = 60.0) -> None:
        """Until the chunk has really been asked for — the interception fired."""
        deadline = time.monotonic() + timeout
        while self.requests <= more_than:
            if time.monotonic() > deadline:
                raise AssertionError(
                    f"{self.name}: {self.requests} request(s) intercepted, wanted > {more_than}"
                )
            page.wait_for_timeout(100)


@contextlib.contextmanager
def _fresh_page(chromium: Any) -> Iterator[tuple[Any, list[str]]]:
    """A page in a NEW browser context (no module, HTTP or storage state of
    another test), with the page errors it raises."""
    context = chromium.new_context(viewport={"width": 1600, "height": 950})
    page = context.new_page()
    _route_font_cdn(page)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        yield page, errors
    finally:
        context.close()


def _open_production_demo(page: Any, production: dict[str, Any]) -> None:
    """First navigation to the production bundle, then File › Demos › the
    baked CUT_AND_FILL demo: a COMPLETE mine, so Analysis is the next stage
    and Export waits behind it — the state right after the last Systems stage."""
    page.goto(production["web"])
    page.wait_for_selector('[data-testid="flow-graph"]', timeout=60_000)
    page.click('header button:has-text("File")')
    page.click('[role="menu"] [role="menuitem"]:has-text("Demos")')
    page.wait_for_selector('[data-testid="demo-list"] button:not([disabled])')
    page.click('[data-testid="demo-list"] button:not([disabled])')
    page.wait_for_selector('[data-testid="demo-badge"]')
    _wait_glyph(page, "SENSORS", "DONE")
    _wait_glyph(page, "ANALYSIS", "NEXT")
    _wait_glyph(page, "EXPORT", "WAITING")


def _assert_shell_alive(page: Any, where: str) -> None:
    """The application shell is still mounted: navigation, both columns, the flow."""
    for testid in ("ribbon-band", "controls-column", "results-column", "flow-graph"):
        assert page.locator(f'[data-testid="{testid}"]').count() == 1, f"{testid} gone {where}"
    assert page.locator('[data-testid="demo-badge"]').count() == 1, f"the open mine is gone {where}"


def _pressed_view(page: Any) -> str | None:
    loc = page.locator('[data-testid="view-switcher"] button[aria-pressed="true"]')
    return str(loc.get_attribute("data-view")) if loc.count() else None


def _scrub_to_last_day(page: Any) -> None:
    """4D: drag the timeline to its last day (the range input, as a user would)
    and wait for the day readout and the Walk gate to follow."""
    slider = page.locator('[data-testid="timeline-play"]').locator("xpath=..")
    slider = slider.locator('input[type="range"]')
    slider.wait_for(state="visible")
    slider.evaluate(
        """el => {
            const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set
            set.call(el, el.max)
            el.dispatchEvent(new Event('input', { bubbles: true }))
            el.dispatchEvent(new Event('change', { bubbles: true }))
        }"""
    )
    page.wait_for_function(DAY_ADVANCED_JS)
    page.wait_for_selector(f"{VIEW.format('WALK')}:enabled")


def test_production_analysis_is_completed_by_the_shown_workspace_only(
    chromium: Any, production: dict[str, Any]
) -> None:
    """R0 review B1 — the Analysis stage is completed by the workspace being
    SHOWN (rule 191), not by its frame being mounted while the chunk is still
    on its way, and not by a response that arrives for a screen the user left."""
    with _fresh_page(chromium) as (page, errors):
        gate = _ChunkGate(page, production["chunks"]["analysis"], "hold")
        _open_production_demo(page, production)
        _click_stage(page, "ANALYSIS")
        page.wait_for_selector('[data-testid="analysis-center"] [data-testid="lazy-pending"]')
        gate.wait_requested(page)
        page.wait_for_timeout(SETTLE_MS)
        # the frame is up, the workspace is not: nothing was shown, nothing is completed
        assert page.locator(ANALYSIS_WORKSPACE).count() == 0
        glyphs = _glyphs(page)
        assert (glyphs["ANALYSIS"], glyphs["EXPORT"]) == ("NEXT", "WAITING"), glyphs
        # the user leaves while it loads; the response arrives for a screen that was left
        _click_stage(page, "SCHEDULE")
        page.wait_for_selector('[data-testid="view-switcher"]')
        gate.allow()
        page.wait_for_timeout(SETTLE_MS)
        assert page.locator(ANALYSIS_WORKSPACE).count() == 0
        glyphs = _glyphs(page)
        assert (glyphs["ANALYSIS"], glyphs["EXPORT"]) == ("NEXT", "WAITING"), glyphs
        # shown: completed, for the revision on screen — and Export follows
        _click_stage(page, "ANALYSIS")
        page.wait_for_selector(ANALYSIS_WORKSPACE)
        page.wait_for_selector('[data-testid="analysis-kpis"]')
        _wait_glyph(page, "ANALYSIS", "DONE")
        _wait_glyph(page, "EXPORT", "NEXT")
        assert gate.requests >= 1
        assert errors == []


@pytest.mark.parametrize("refused", ["analysis", "fourd", "charts"])
def test_production_refused_chart_route_fails_in_its_own_panel_and_recovers(
    chromium: Any, production: dict[str, Any], refused: str
) -> None:
    """R0 review B2 — a chunk of a chart route that cannot be fetched (the
    Analysis workspace, the 4D results card, or the charting chunk both
    import) fails in its own panel with Retry and a manual reload: the shell,
    the open mine, the timeline and the other views keep working, nothing is
    completed by an error screen, and Retry is a new request that loads it."""
    with _fresh_page(chromium) as (page, errors):
        gate = _ChunkGate(page, production["chunks"][refused], "refuse")
        _open_production_demo(page, production)
        analysis_card = page.locator(LAZY_ERROR.format("analysis"))
        fourd_card = page.locator(LAZY_ERROR.format("fourd-results"))
        if refused != "analysis":
            # 4D: the results card fails in its place — the timeline still answers
            page.click(VIEW.format("4D"))
            fourd_card.wait_for()
            assert gate.requests >= 1
            _assert_shell_alive(page, "after the 4D results card failed")
            for action in ("retry", "reload"):
                assert fourd_card.locator(f'[data-action="{action}"]').count() == 1, action
            assert page.locator('[data-testid="fourd-results"]').count() == 0
            _scrub_to_last_day(page)
            assert _pressed_view(page) == "4D"
        if refused != "fourd":
            _click_stage(page, "ANALYSIS")
            analysis_card.wait_for()
            assert gate.requests >= 1
            _assert_shell_alive(page, "after the Analysis workspace failed")
            for action in ("retry", "reload"):
                assert analysis_card.locator(f'[data-action="{action}"]').count() == 1, action
            # an error screen is not the workspace: the stage stays open
            assert page.locator(ANALYSIS_WORKSPACE).count() == 0
            glyphs = _glyphs(page)
            assert (glyphs["ANALYSIS"], glyphs["EXPORT"]) == ("NEXT", "WAITING"), glyphs
            # another stage and its 3D view stay reachable, and coming back asks again
            _click_stage(page, "SCHEDULE")
            page.wait_for_selector("canvas")
            assert _pressed_view(page) == "3D"
            _click_stage(page, "ANALYSIS")
            analysis_card.wait_for()
        # the connection is back: Retry is a NEW request, and what it loads is shown
        before = gate.requests
        gate.allow()
        if refused != "fourd":
            analysis_card.locator('[data-action="retry"]').click()
            page.wait_for_selector(ANALYSIS_WORKSPACE)
            _wait_glyph(page, "ANALYSIS", "DONE")
            assert analysis_card.count() == 0
        if refused == "fourd":
            fourd_card.locator('[data-action="retry"]').click()
        elif refused == "charts":
            _click_stage(page, "SCHEDULE")
            page.click(VIEW.format("4D"))
        if refused != "analysis":
            page.wait_for_selector('[data-testid="fourd-results"]')
            assert fourd_card.count() == 0
        assert gate.requests > before
        assert errors == []


@pytest.mark.parametrize("origin", ["3D", "4D"])
def test_production_walk_runtime_failure_returns_to_its_view_and_recovers(
    chromium: Any, production: dict[str, Any], origin: str
) -> None:
    """R0 review B2 — the Walk runtime chunk refused on the prefetch and on
    the entry: Walk returns to the view it was entered from and says so; every
    entry is ONE new request (never the first failure again, never a loop);
    with the connection back the same entry reaches a running walk."""
    with _fresh_page(chromium) as (page, errors):
        gate = _ChunkGate(page, production["chunks"]["walk"], "refuse")
        _open_production_demo(page, production)
        gate.wait_requested(page)  # the prefetch of a walkable mine
        notice = page.locator(WALK_NOTICE)

        def at_origin() -> None:
            # returning to 4D restarts the timeline at its first day (as after every
            # Walk), where there is nothing to walk yet: scrub again, as a user would
            if origin == "4D":
                _scrub_to_last_day(page)

        page.click(VIEW.format(origin))
        page.wait_for_selector(f"{VIEW.format(origin)}[aria-pressed='true']")
        at_origin()
        page.wait_for_timeout(SETTLE_MS)
        assert notice.count() == 0  # a refused prefetch is silent
        for attempt in (1, 2):
            before = gate.requests
            page.click(VIEW.format("WALK"))
            page.wait_for_selector(f'{WALK_NOTICE}[data-attempts="{attempt}"]')
            assert _pressed_view(page) == origin
            # one entry, one request: a new one each time, and no more than one
            assert gate.requests == before + 1, (attempt, before, gate.requests)
            _assert_shell_alive(page, f"after failed Walk entry {attempt}")
            assert page.locator("canvas").count() == 1
            for action in ("retry", "reload", "dismiss"):
                assert notice.locator(f'[data-action="{action}"]').count() == 1, action
            at_origin()
        # nobody asks while nobody enters
        idle = gate.requests
        page.wait_for_timeout(2 * SETTLE_MS)
        assert gate.requests == idle
        assert _pressed_view(page) == origin
        # the connection is back: the same entry, offered by the notice, reaches a running walk
        gate.allow()
        notice.locator('[data-action="retry"]').click()
        page.wait_for_function(WALK_READOUT_JS, timeout=JOB_TIMEOUT_MS)
        assert _pressed_view(page) == "WALK"
        assert notice.count() == 0
        assert gate.requests == idle + 1
        # and Walk is left to the view it was entered from
        page.click(VIEW.format(origin))
        page.wait_for_selector(f"{VIEW.format(origin)}[aria-pressed='true']")
        assert notice.count() == 0
        assert errors == []
