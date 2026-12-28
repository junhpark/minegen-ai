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

Hardening M2 (offline 3D labels): NOTHING here answers for another host any
more. Every browser context gets an external-request guard before its first
navigation: only the test's own web and API origins pass, anything else is
blocked AND recorded (pages, workers, redirects, WebSockets), and a test that
does not expect an external request fails on the first one. The earlier
substitute that answered the label-font CDN with a local font is gone — it
made a blocked network look like a working one. The production bundle is
started in Korean (its default) and in English with no other origin, and the
application's own label font is held, refused and corrupted.

The stack is real: a uvicorn backend on a temporary data directory and the
Vite dev server pointed at it, both on free ports; the browser is the
Playwright Chromium (``MINEGEN_E2E_CHROMIUM`` or the Playwright default).
Every server (backend, dev, preview) is started through ``start_server``
(``tests/server_process_support.py``): it runs in its own process group, is
registered for its stop the moment it exists and is stopped as a group —
``npm`` / ``npx`` only launch the ``node`` process that serves.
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
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.server_process_support import start_server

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
    # each server is registered for its stop the moment it exists, so a later
    # start or a readiness wait that fails still stops what is already
    # running; they are stopped last first (dev server, then backend)
    with contextlib.ExitStack() as servers:
        start_server(
            servers,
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
        )
        start_server(
            servers,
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
        )
        _wait_http(f"{api}/api/v1/health", 60)
        _wait_http(web, 60)
        yield {
            "api": api,
            "web": web,
            "data_dir": data_dir,
            "production_web": production_web,
            "production_port": production_port,
        }


class _ExternalGuard:
    """Hardening M2 — nothing but the test's own origins. Installed on a NEW
    browser context before its first navigation:

    * every HTTP(S) request of the context — pages and their workers — to an
      origin that is not allowed is ABORTED and recorded (url, resource type);
    * every request event is watched as well, so a request that reaches
      another origin through a redirect (which is not routed again) is seen;
    * a WebSocket to another origin is closed and recorded;
    * a registered service worker is reported (the application has none).

    ``blocked`` / ``seen`` / ``websockets`` stay empty for an application that
    asks nobody else; ``problems()`` says what is wrong otherwise."""

    def __init__(self, context: Any, allowed: tuple[str, ...]) -> None:
        self.allowed = allowed
        self._ws_allowed = tuple(o.replace("http", "ws", 1) for o in allowed)
        self._context = context
        self.blocked: list[dict[str, str]] = []
        self.seen: list[str] = []
        self.websockets: list[str] = []
        context.route("**/*", self._route)
        context.route_web_socket(lambda url: not url.startswith(self._ws_allowed), self._socket)
        context.on("request", self._request)

    def _external(self, url: str) -> bool:
        return url.startswith(("http://", "https://")) and not url.startswith(self.allowed)

    def _route(self, route: Any) -> None:
        request = route.request
        if self._external(request.url):
            self.blocked.append({"url": request.url, "type": request.resource_type})
            route.abort()
        else:
            route.continue_()

    def _request(self, request: Any) -> None:
        if self._external(request.url):
            self.seen.append(request.url)

    def _socket(self, ws: Any) -> None:
        self.websockets.append(ws.url)
        ws.close()

    def problems(self) -> list[str]:
        out = [f"blocked {b['type']} request to {b['url']}" for b in self.blocked]
        routed = {b["url"] for b in self.blocked}
        out += [f"request reached {u} without being routed" for u in self.seen if u not in routed]
        out += [f"WebSocket to {u}" for u in self.websockets]
        out += [f"service worker {w.url}" for w in self._context.service_workers]
        return out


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
def dev_guard(stack: dict[str, Any], chromium: Any) -> Iterator[_ExternalGuard]:
    """The context of the two dev-server flow tests, guarded from its first
    request: the Vite dev server (with its HMR socket) and the API, nothing else."""
    context = chromium.new_context(viewport={"width": 1600, "height": 950})
    guard = _ExternalGuard(context, (stack["web"], stack["api"]))
    yield guard
    context.close()


@pytest.fixture(scope="module")
def browser(stack: dict[str, Any], dev_guard: _ExternalGuard) -> Iterator[tuple[Any, list[str]]]:
    pg = dev_guard._context.new_page()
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
    browser: tuple[Any, list[str]], stack: dict[str, Any], dev_guard: _ExternalGuard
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
    # hardening M2: the whole guided flow on the dev server asked no other host
    assert dev_guard.problems() == []


def test_cut_fill_demo_opens_read_only_then_analysis_and_export(
    browser: tuple[Any, list[str]], stack: dict[str, Any], dev_guard: _ExternalGuard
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
    assert dev_guard.problems() == []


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
        # the bundle a deployment gets: the internal API address fixed before
        # the build, the UI locale NOT pinned (Korean is the default; a test
        # that reads English starts with the stored choice, M2)
        env={
            **{k: v for k, v in os.environ.items() if k != "VITE_DEFAULT_LOCALE"},
            "VITE_API_BASE_URL": stack["api"],
        },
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
    fonts = sorted(p.name for p in assets.glob("DejaVuSans-*.ttf"))
    assert len(fonts) == 1, f"expected the one 3D label font asset, found {fonts}"
    label_font = fonts[0]
    # the built page names no other origin (M2)
    assert not re.search(r"https?://", (dist / "index.html").read_text())
    assert (dist / "licenses" / "fonts-NOTICE.txt").is_file(), "the font notice must ship"
    # what index.html loads up front; a lazy chunk among them would be no lazy chunk
    entry = set(re.findall(r"/assets/([\w.-]+\.js)", (dist / "index.html").read_text()))
    assert not entry & {analysis, fourd, walk}, entry
    # the charting chunk: imported statically by BOTH chart routes, by nothing loaded up front
    shared = (static_imports(analysis) & static_imports(fourd)) - entry
    assert len(shared) == 1, f"expected one shared charting chunk, found {shared}"
    with contextlib.ExitStack() as servers:
        start_server(
            servers,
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
        )
        _wait_http(stack["production_web"], 60)
        yield {
            "web": stack["production_web"],
            "api": stack["api"],
            "chunks": {"analysis": analysis, "fourd": fourd, "charts": shared.pop(), "walk": walk},
            # hardening M2: the application's own 3D label font, an asset of the build
            "label_font": label_font,
        }


class _ChunkGate:
    """ONE asset of the production build under the test's control: every
    request for it is counted and HELD (parked until ``allow``), REFUSED
    (aborted), answered MISSING (HTTP 404) or CORRUPT (a body that is not the
    file) until ``allow``. Registered before the first navigation."""

    def __init__(self, page: Any, name: str, mode: str) -> None:
        assert mode in ("hold", "refuse", "missing", "corrupt")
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
        elif self._mode == "missing":
            route.fulfill(status=404, content_type="text/plain", body="not found")
        elif self._mode == "corrupt":
            # a TrueType signature, then nothing a font parser can read
            body = b"\x00\x01\x00\x00" + bytes(range(256)) * 16
            route.fulfill(status=200, content_type="font/ttf", body=body)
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
def _session(
    chromium: Any, production: dict[str, Any], locale: str | None = "en"
) -> Iterator[tuple[Any, list[str], _ExternalGuard]]:
    """A page in a NEW browser context (no module, HTTP or storage state of
    another test) on the production bundle, GUARDED before its first request:
    the bundle's origin and the API, nothing else. ``locale`` is the stored UI
    choice the page starts with; ``None`` starts the bundle as it ships."""
    context = chromium.new_context(viewport={"width": 1600, "height": 950})
    guard = _ExternalGuard(context, (production["web"], production["api"]))
    if locale is not None:
        context.add_init_script(
            f"try {{ localStorage.setItem('minegen.locale', '{locale}') }} catch (e) {{}}"
        )
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    # a drawing the GPU REFUSED (a texture it could not take) is reported on
    # the console only, and what it was meant to show is simply not there. It
    # is an error of the page. A net, not a proof: a refused drawing was seen
    # in a page of labels only, never in these flows (hardening-plan §21.2).
    page.on(
        "console",
        lambda m: errors.append(f"console: {m.text}") if "GL_INVALID" in m.text else None,
    )
    try:
        yield page, errors, guard
    finally:
        context.close()


@contextlib.contextmanager
def _fresh_page(chromium: Any, production: dict[str, Any]) -> Iterator[tuple[Any, list[str]]]:
    """``_session`` in English for a test that expects NO request to another
    origin: leaving the block with one recorded fails the test."""
    with _session(chromium, production) as (page, errors, guard):
        yield page, errors
        assert guard.problems() == []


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
    with _fresh_page(chromium, production) as (page, errors):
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
    with _fresh_page(chromium, production) as (page, errors):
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
    with _fresh_page(chromium, production) as (page, errors):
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


# --------------------------------------------------------------------------- #
# hardening M2 — the application and its API, and no other origin
# --------------------------------------------------------------------------- #

#: the Saved mines disclosure of the Setup controls
SAVED_MINES = '[data-testid="controls-host"] button[aria-controls^="disclosure-"]'
#: every font face the page declares, as [family, status]
UI_FACES_JS = "[...document.fonts].map(f => [f.family.replace(/[\"']/g, ''), f.status])"
#: true once every wanted family has a loaded face
UI_FACES_LOADED_JS = (
    "wanted => { const faces = " + UI_FACES_JS + "; return wanted.every(f =>"
    " faces.some(([family, status]) => family === f && status === 'loaded')) }"
)
#: the 3D labels on screen, by form: typeset from the application's label font / the local stand-in
LABELS_JS = """() => {
    const v = document.querySelector('[data-testid="mine-viewport"]')
    return v === null ? null : [Number(v.dataset.labelsTypeset), Number(v.dataset.labelsStandin)]
}"""


def _labels(page: Any) -> tuple[int, int]:
    """(typeset, stand-in) labels the viewport reports"""
    forms = page.evaluate(LABELS_JS)
    assert forms is not None, "no mine viewport"
    return int(forms[0]), int(forms[1])


def _wait_labels(page: Any, condition: str) -> tuple[int, int]:
    """Until the reported label forms satisfy a JS condition on ``typeset`` / ``standIn``."""
    page.wait_for_function(
        """(condition) => {
            const v = document.querySelector('[data-testid="mine-viewport"]')
            if (v === null) return false
            const typeset = Number(v.dataset.labelsTypeset)
            const standIn = Number(v.dataset.labelsStandin)
            return new Function('typeset', 'standIn', 'return ' + condition)(typeset, standIn)
        }""",
        arg=condition,
        timeout=60_000,
    )
    return _labels(page)


def _settled_labels(page: Any) -> tuple[int, int]:
    """The label forms once two readings a settle apart agree (a scene that
    is still arriving keeps mounting labels)."""
    seen = _labels(page)
    for _ in range(20):
        page.wait_for_timeout(SETTLE_MS)
        now = _labels(page)
        if now == seen:
            return now
        seen = now
    raise AssertionError(f"the labels never settled: {seen}")


def _camera_answers(page: Any) -> bool:
    """Drag the orbit camera; did the canvas change?"""
    canvas = page.locator("canvas")
    box = canvas.bounding_box()
    assert box is not None
    before = canvas.screenshot()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx + 180, cy + 50, steps=8)
    page.mouse.up()
    page.wait_for_timeout(1000)
    return bool(before != canvas.screenshot())


def _saved_mine(production: dict[str, Any]) -> str:
    """A saved mine with a world, created through the API when the data
    directory has none (the test then does not depend on another test)."""

    def call(method: str, path: str, body: bytes | None = None) -> Any:
        request = urllib.request.Request(
            f"{production['api']}/api/v1{path}",
            method=method,
            data=body,
            headers={"content-type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=JOB_TIMEOUT_MS / 1000) as res:
            return json.loads(res.read() or b"null")

    mines = call("GET", "/scenarios")
    if mines:
        return str(mines[0]["name"])
    created = call("POST", "/scenarios", json.dumps({"name": "Offline Mine"}).encode())
    call("POST", f"/scenarios/{created['id']}/world/generate")
    return str(created["name"])


def test_the_external_request_guard_detects_and_blocks(
    chromium: Any, production: dict[str, Any]
) -> None:
    """Negative control of every "no other origin" assertion in this module:
    a page that DOES ask other hosts — a fetch, an image, a stylesheet, a
    worker's fetch and a WebSocket — has each of them blocked and recorded."""
    with _session(chromium, production) as (page, _errors, guard):
        page.goto(production["web"])
        page.wait_for_selector('[data-testid="flow-graph"]', timeout=60_000)
        assert guard.problems() == []  # the application itself asked nobody
        outcome = page.evaluate(
            """async () => {
                const out = {}
                out.fetch = await fetch('https://cdn.jsdelivr.net/gh/x/y@1/z.json').then(
                    () => 'answered',
                    () => 'failed',
                )
                out.image = await new Promise((done) => {
                    const img = new Image()
                    img.onload = () => done('answered'); img.onerror = () => done('failed')
                    img.src = 'https://fonts.gstatic.com/s/x/v1/x.woff2'
                })
                out.style = await new Promise((done) => {
                    const link = document.createElement('link')
                    link.rel = 'stylesheet'
                    link.href = 'https://fonts.googleapis.com/css2?family=X'
                    link.onload = () => done('answered'); link.onerror = () => done('failed')
                    document.head.appendChild(link)
                })
                out.worker = await new Promise((done) => {
                    const src =
                        "fetch('https://example.com/from-a-worker')" +
                        ".then(() => postMessage('answered'), () => postMessage('failed'))"
                    const blob = new Blob([src], { type: 'text/javascript' })
                    const worker = new Worker(URL.createObjectURL(blob))
                    worker.onmessage = (e) => done(e.data)
                })
                out.socket = await new Promise((done) => {
                    const ws = new WebSocket('wss://example.com/socket')
                    ws.onopen = () => done('opened')
                    ws.onerror = () => done('failed')
                    ws.onclose = () => done('closed')
                })
                return out
            }"""
        )
        assert outcome == {
            "fetch": "failed",
            "image": "failed",
            "style": "failed",
            "worker": "failed",
            "socket": outcome["socket"],
        }, outcome
        assert outcome["socket"] in ("failed", "closed"), outcome
        hosts = sorted({b["url"].split("/")[2] for b in guard.blocked})
        assert hosts == [
            "cdn.jsdelivr.net",
            "example.com",
            "fonts.googleapis.com",
            "fonts.gstatic.com",
        ], guard.blocked
        assert guard.websockets == ["wss://example.com/socket"]
        assert len(guard.problems()) == 5, guard.problems()


@pytest.mark.parametrize("start", ["ko-default", "en"])
def test_production_starts_and_works_with_no_other_origin(
    chromium: Any, production: dict[str, Any], start: str
) -> None:
    """M2-1 / M2-2 — the production bundle in a new context with every other
    origin blocked: it starts in Korean (its default) and in English, Saved
    mines opens and closes, a mine is opened, the 3D labels are typeset from
    the application's own font, the camera answers — and nobody else was asked."""
    locale = None if start == "ko-default" else "en"
    name = _saved_mine(production)
    with _session(chromium, production, locale) as (page, errors, guard):
        page.goto(production["web"])
        page.wait_for_selector('[data-testid="flow-graph"]', timeout=60_000)
        korean = start == "ko-default"
        assert page.locator("html").get_attribute("lang") == ("ko" if korean else "en")
        setup = page.locator('[data-testid="ribbon-tabs"] [data-step="SETUP"]')
        assert ("설정" if korean else "Setup") in (setup.text_content() or "")
        # Saved mines: the disclosure answers a click both ways and lists the mine
        host = page.locator('[data-testid="controls-host"]')
        saved = page.locator(SAVED_MINES).first
        assert saved.get_attribute("aria-expanded") == "false"
        saved.click()
        page.wait_for_selector(f'{SAVED_MINES}[aria-expanded="true"]')
        host.locator("button", has_text=name).first.wait_for()
        saved.click()
        page.wait_for_selector(f'{SAVED_MINES}[aria-expanded="false"]')
        # the baked demo: a complete mine with its labelled layers
        page.click("header button[aria-haspopup]")
        page.click(f'[role="menu"] [role="menuitem"]:has-text("{"데모" if korean else "Demos"}")')
        page.wait_for_selector('[data-testid="demo-list"] button:not([disabled])')
        page.click('[data-testid="demo-list"] button:not([disabled])')
        page.wait_for_selector('[data-testid="demo-badge"]')
        _wait_glyph(page, "SENSORS", "DONE")
        typeset, stand_in = _wait_labels(page, "typeset > 0 && standIn === 0")
        assert typeset >= 3 and stand_in == 0  # at least the three axis letters
        assert _camera_answers(page)
        # the UI text is drawn with the self-hosted families: their faces
        # LOADED (from this origin — nothing else was requested) and none failed
        families = ["IBM Plex Sans", "IBM Plex Sans KR"] if korean else ["IBM Plex Sans"]
        page.wait_for_function(UI_FACES_LOADED_JS, arg=families)
        assert [face for face in page.evaluate(UI_FACES_JS) if face[1] == "error"] == []
        assert errors == []
        assert guard.problems() == []
        assert guard.blocked == [] and guard.seen == [] and guard.websockets == []


@pytest.mark.parametrize("failure", ["hold", "missing", "corrupt"])
def test_production_label_font_failure_stays_in_the_labels(
    chromium: Any, production: dict[str, Any], failure: str
) -> None:
    """M2-3 — the application's own label font held, answered 404 or corrupt:
    the failure reaches the font request, the labels are drawn by the local
    stand-in, the shell and the camera keep answering, nothing is asked of
    another host; a held font, once released, typesets the labels."""
    with _session(chromium, production) as (page, errors, guard):
        gate = _ChunkGate(page, production["label_font"], failure)
        _open_production_demo(page, production)
        typeset, stand_in = _wait_labels(page, "standIn > 0")
        gate.wait_requested(page)
        page.wait_for_timeout(SETTLE_MS)
        typeset, stand_in = _labels(page)
        assert typeset == 0 and stand_in >= 3, (typeset, stand_in)
        # the application around the labels is alive
        _assert_shell_alive(page, f"with the label font {failure}")
        page.click(VIEW.format("4D"))
        page.wait_for_selector('[data-testid="timeline-play"]')
        page.click(VIEW.format("3D"))
        page.wait_for_selector(f"{VIEW.format('3D')}[aria-pressed='true']")
        assert _camera_answers(page)
        if failure == "hold":
            # M2-4 — leave the labelled mine for a saved one while the font is
            # still on its way: the late font typesets the labels that are ON
            # SCREEN, one for one, and brings none of the previous mine back
            name = _saved_mine(production)
            page.click('header button:has-text("File")')
            page.click('[role="menu"] [role="menuitem"]:has-text("Open…")')
            page.locator('[role="menu"] ul [role="menuitem"]', has_text=name).first.click()
            page.wait_for_selector('[data-testid="demo-badge"]', state="detached")
            typeset, here = _settled_labels(page)
            assert typeset == 0 and here >= 3, (typeset, here)
            gate.allow()
            _wait_labels(page, "typeset > 0 && standIn === 0")
            assert _settled_labels(page) == (here, 0)
        else:
            # refused for good: the stand-in stays, and one request was enough
            assert _labels(page)[0] == 0
            assert gate.requests == 1
        assert errors == []
        assert guard.problems() == []


# --------------------------------------------------------------------------- #
# E1 (rule 232) — Cut & Fill fill cycles in the browser, over the real API
# --------------------------------------------------------------------------- #

FILL_SELECT = '[data-testid="fill-cycle-select"]'
FILL_PREP = '[data-testid="fill-cycle-preparationDaysPerCycle"]'
FILL_LIMIT = '[data-testid="fill-cycle-maxCycleStrikeM"]'
FILL_PROBLEM = '[data-testid="fill-cycle-problem"]'
FILL_CAVEATS = '[data-testid="fill-cycle-caveats"]'
FILL_NOTE = '[data-testid="fill-cycle-note"]'
FOURD_CYCLES = '[data-testid="fourd-fill-cycles"]'
#: move the 4D day slider to a day (React reads the native value setter)
SET_DAY_JS = """(day) => {
    const el = document.querySelector('[data-testid="timeline-day"]')
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, String(day))
    el.dispatchEvent(new Event('input', { bubbles: true }))
}"""
#: open every collapsed "Details" disclosure of the page
EXPAND_DETAILS_JS = """() => document
    .querySelectorAll('button[aria-expanded="false"]')
    .forEach((b) => { if (/detail/i.test(b.textContent || '')) b.click() })"""


def _api_call(stack: dict[str, Any], method: str, path: str, body: Any = None) -> tuple[int, Any]:
    request = urllib.request.Request(
        f"{stack['api']}/api/v1{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=JOB_TIMEOUT_MS / 1000) as res:
            return res.status, json.loads(res.read() or b"null")
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"null")


def _to_levels(stack: dict[str, Any], sid: str) -> None:
    """Layout → activation → level development through the API (the stages
    before the ones this test is about; every derived file was cleared by the
    scenario PUT the UI just made)."""
    status, catalogue = _api_call(stack, "POST", f"/scenarios/{sid}/design/layout-v2?sync=true")
    assert status == 200 and catalogue["winnerId"], catalogue
    status, _ = _api_call(
        stack,
        "POST",
        f"/scenarios/{sid}/design/layout-v2/activate",
        {"candidateId": catalogue["winnerId"]},
    )
    assert status == 200
    status, levels = _api_call(stack, "POST", f"/scenarios/{sid}/design/levels")
    assert status == 200 and levels["status"] == "SUCCESS", levels


def _open_saved(page: Any, web: str, name: str, stage: str, glyph: str) -> None:
    page.goto(web)
    page.wait_for_selector('[data-testid="flow-graph"]', timeout=60_000)
    page.click('header button:has-text("File")')
    page.click('[role="menu"] [role="menuitem"]:has-text("Open…")')
    page.locator('[role="menu"] ul [role="menuitem"]', has_text=name).first.click()
    _wait_glyph(page, stage, glyph)


def _apply_method(page: Any) -> list[str]:
    """Apply the edited method through the reset-plan dialog; returns the
    files the backend plan says the change deletes."""
    _controls(page, "Apply method").click()
    page.wait_for_selector('[role="dialog"]')
    listed: list[str] = page.locator('[data-testid="method-will-delete"] li').all_inner_texts()
    page.click('[role="dialog"] button:has-text("Apply method")')
    page.wait_for_selector('[role="dialog"]', state="detached", timeout=JOB_TIMEOUT_MS)
    _wait_glyph(page, "LAYOUT", "NEXT")
    return listed


def test_cut_fill_fill_cycle_is_chosen_generated_shown_and_reverted(
    chromium: Any, stack: dict[str, Any]
) -> None:
    """E1 (rule 232) / directive T8 — the user path in a real browser over the
    real API, on a small Cut & Fill mine: the per-cut cycle is the default;
    choosing the per-panel-and-lift cycle leaves both numbers EMPTY and Apply
    disabled until both are valid; a declared limit the panels exceed fails
    production with the panel, the lift, the actual and the declared value;
    the corrected input generates 84 cycles for 336 cuts, shown in the
    production and schedule cards, the 4D readout (a filled cycle that is not
    yet released), the Analysis workspace and the export; a second browser
    context reads the stored mine back; Korean shows the reviewed labels;
    switching back to the per-cut cycle lists and deletes the stale results.
    The baked demo beside it is not touched."""
    from tests.conftest import small_scenario

    demos_dir = stack["data_dir"] / "demos"
    demos_before = {
        str(p.relative_to(demos_dir)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(demos_dir.rglob("*"))
        if p.is_file()
    }
    name = "E1 fill cycle mine"
    document = small_scenario(with_fault=True).model_dump(
        mode="json", by_alias=True, exclude={"id", "schema_version"}
    )
    document["name"] = name
    document["mining"]["method"] = "CUT_AND_FILL"
    status, created = _api_call(stack, "POST", "/scenarios", document)
    assert status == 201, created
    sid = str(created["id"])
    assert "fillCycle" not in created["mining"]["methodParameters"]  # the default is per cut
    assert _api_call(stack, "POST", f"/scenarios/{sid}/world/generate")[0] == 200

    def scenario_fill() -> Any:
        return _api_call(stack, "GET", f"/scenarios/{sid}")[1]["mining"]["methodParameters"].get(
            "fillCycle"
        )

    context = chromium.new_context(viewport={"width": 1600, "height": 950}, accept_downloads=True)
    guard = _ExternalGuard(context, (stack["web"], stack["api"]))
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        _open_saved(page, stack["web"], name, "SCENARIO", "DONE")
        _click_stage(page, "METHOD")
        page.wait_for_selector(FILL_SELECT)
        apply = _controls(page, "Apply method")
        # -- the per-cut cycle is what a new mine has ------------------------- #
        assert page.input_value(FILL_SELECT) == "PER_CUT_V1"
        assert page.locator(FILL_NOTE).count() == 1
        assert page.locator(FILL_PREP).count() == 0 and page.locator(FILL_CAVEATS).count() == 0
        assert apply.is_disabled()
        # -- choosing V2: both numbers empty, Apply blocked, the reason shown -- #
        page.select_option(FILL_SELECT, "PANEL_LIFT_V2")
        page.wait_for_selector(FILL_PROBLEM)
        assert page.input_value(FILL_PREP) == "" and page.input_value(FILL_LIMIT) == ""
        assert "preparation time per cycle" in page.locator(FILL_PROBLEM).inner_text()
        assert apply.is_disabled()
        caveats = page.locator(FILL_CAVEATS).inner_text()
        assert "Research scenario" in caveats and "not an unsupported span" in caveats
        assert "per-cut stope preparation of the schedule is not used" in caveats
        assert page.locator(FILL_NOTE).count() == 0
        page.fill(FILL_PREP, "5")
        assert "strike length limit" in page.locator(FILL_PROBLEM).inner_text()
        assert apply.is_disabled()
        page.fill(FILL_LIMIT, "0")
        assert page.locator(FILL_PROBLEM).count() == 1 and apply.is_disabled()
        # a declared limit BELOW the 50 m panels of this mine
        page.fill(FILL_LIMIT, "30")
        page.wait_for_selector(FILL_PROBLEM, state="detached")
        assert not apply.is_disabled()
        _apply_method(page)
        assert scenario_fill() == {
            "mode": "PANEL_LIFT_V2",
            "preparationDaysPerCycle": 5.0,
            "maxCycleStrikeM": 30.0,
        }
        # -- the limit is not met: production FAILS, nothing is split ---------- #
        _to_levels(stack, sid)
        page.reload()
        _open_saved(page, stack["web"], name, "LEVELS", "DONE")
        _click_stage(page, "PRODUCTION")
        _controls(page, "Generate Cut & Fill").click()
        _wait_glyph(page, "PRODUCTION", "FAILED")
        failure = page.locator("body").inner_text()
        assert "FILL_CYCLE_STRIKE_LIMIT_EXCEEDED: 84 of 84 fill cycles" in failure
        assert "maxCycleStrikeM 30.0 m" in failure and "50.000000 m of strike" in failure
        assert "panel PANEL:" in failure and "lift 0 of block BLOCK:" in failure
        status, stored = _api_call(stack, "GET", f"/scenarios/{sid}/design/production")
        assert stored["status"] == "FAILED" and stored["cuts"] == []
        # -- the user corrects the input; the stale results are listed --------- #
        _click_stage(page, "METHOD")
        page.wait_for_selector(FILL_LIMIT)
        assert (page.input_value(FILL_PREP), page.input_value(FILL_LIMIT)) == ("5", "30")
        page.fill(FILL_LIMIT, "50")
        deleted = _apply_method(page)
        assert {"levels.json", "stopes.json", "layout_v2.json"} <= set(deleted), deleted
        assert _api_call(stack, "GET", f"/scenarios/{sid}/design/production")[0] == 409
        _to_levels(stack, sid)
        page.reload()
        _open_saved(page, stack["web"], name, "LEVELS", "DONE")
        _generate(page, "NETWORK", "Build network")
        _generate(page, "PRODUCTION", "Generate Cut & Fill")
        _generate(page, "SCHEDULE", "Schedule development")
        timeline = _api_call(stack, "GET", f"/scenarios/{sid}/design/timeline")[1]
        assert timeline["metrics"]["productionTaskCount"] == 1176 == 3 * 336 + 2 * 84
        assert timeline["metrics"]["fillCycleCount"] == 84
        # -- shown: production card, schedule card ------------------------------ #
        _click_stage(page, "PRODUCTION")
        page.evaluate(EXPAND_DETAILS_JS)
        results = page.locator("body").inner_text()
        for text in (
            "Fill per panel and lift (research)",
            "84 for 336 cuts (up to 4 cuts per cycle)",
            "50.00 m of the declared 50 m",
            "8 cemented (sill mat cure 28 days) · 76 plain (backfill cure)",
        ):
            assert text in results, text
        _click_stage(page, "SCHEDULE")
        page.evaluate(EXPAND_DETAILS_JS)
        assert (
            "Fill cycles (one preparation and one cure each)" in page.locator("body").inner_text()
        )
        # -- 4D: a cycle that is filled and NOT released ------------------------ #
        page.click('[data-testid="view-switcher"] button:has-text("4D")')
        page.wait_for_selector(FOURD_CYCLES, timeout=JOB_TIMEOUT_MS)
        assert page.locator(FOURD_CYCLES).inner_text() == (
            "0 released · 0 filled, curing · 0 open · 84 not started"
        )
        tasks = {t["id"]: t for t in timeline["tasks"]}
        first = timeline["production"]["fillCycles"][0]
        curing = 0.5 * (tasks[first["cureTaskId"]]["startDay"] + first["releaseDay"])
        page.evaluate(SET_DAY_JS, curing)
        page.wait_for_function(
            "(sel) => /[1-9]\\d* filled, curing/.test("
            "document.querySelector(sel)?.textContent ?? '')",
            arg=FOURD_CYCLES,
        )
        assert page.locator(FOURD_CYCLES).inner_text().startswith("0 released")
        page.evaluate(SET_DAY_JS, timeline["endDay"])
        page.wait_for_function(
            "(sel) => (document.querySelector(sel)?.textContent ?? '')"
            ".startsWith('84 released · 0 filled, curing · 0 open · 0 not started')",
            arg=FOURD_CYCLES,
        )
        # -- Analysis names the cycle its numbers were built on ----------------- #
        _click_stage(page, "ANALYSIS")
        page.wait_for_selector('[data-testid="analysis-center"]')
        page.wait_for_selector('[data-testid="analysis-kpis"]')
        page.evaluate(EXPAND_DETAILS_JS)
        page.wait_for_function("document.body.innerText.includes('84 (8 cemented)')")
        # -- Korean: the reviewed labels ---------------------------------------- #
        _click_stage(page, "METHOD")
        page.wait_for_selector(FILL_SELECT)
        page.click('[data-testid="locale-switch"] [data-locale="ko"]')
        page.wait_for_function(
            "(sel) => [...document.querySelectorAll(sel + ' option')]"
            ".map((o) => o.textContent).join('|') === "
            "'구간별 충전(기존)|패널·리프트별 충전(연구용)'",
            arg=FILL_SELECT,
        )
        assert (
            "무지보 허용 경간이나 안정성 판정값이 아닙니다"
            in page.locator(FILL_CAVEATS).inner_text()
        )
        page.click('[data-testid="locale-switch"] [data-locale="en"]')
        page.wait_for_selector('[data-testid="ribbon-tabs"] [data-step="SETUP"]:has-text("Setup")')
        # -- export: the bundle declares and carries the cycles ----------------- #
        _click_stage(page, "EXPORT")
        with page.expect_download(timeout=JOB_TIMEOUT_MS) as download:
            _controls(page, "Export MineExchange").click()
        with zipfile.ZipFile(download.value.path()) as bundle:
            entries = {n.split("/", 1)[1]: n for n in bundle.namelist()}
            manifest = json.loads(bundle.read(entries["manifest.json"]))
            exported = json.loads(bundle.read(entries["operations/timeline.json"]))
        assert manifest["mineExchangeVersion"] == "1.3.1"
        extension = manifest["extensions"]["cutFillFillCycles"]
        assert (extension["mode"], extension["cycleCount"]) == ("PANEL_LIFT_V2", 84)
        assert [c["releaseDay"] for c in exported["fillCycles"]] == [
            c["releaseDay"] for c in timeline["production"]["fillCycles"]
        ]
        # -- save → resume: another browser context reads the stored mine ------- #
        other = chromium.new_context(viewport={"width": 1600, "height": 950})
        other_guard = _ExternalGuard(other, (stack["web"], stack["api"]))
        try:
            resumed = other.new_page()
            _open_saved(resumed, stack["web"], name, "SCHEDULE", "DONE")
            _click_stage(resumed, "METHOD")
            resumed.wait_for_selector(FILL_LIMIT)
            assert resumed.input_value(FILL_SELECT) == "PANEL_LIFT_V2"
            assert (resumed.input_value(FILL_PREP), resumed.input_value(FILL_LIMIT)) == ("5", "50")
            assert _controls(resumed, "Apply method").is_disabled()  # nothing pending
            assert other_guard.problems() == []
        finally:
            other.close()
        # -- back to the per-cut cycle: stale results listed and deleted -------- #
        _click_stage(page, "METHOD")
        page.wait_for_selector(FILL_SELECT)
        page.select_option(FILL_SELECT, "PER_CUT_V1")
        assert page.locator(FILL_PREP).count() == 0 and page.locator(FILL_NOTE).count() == 1
        deleted = _apply_method(page)
        assert {"stopes.json", "timeline.json", "network.json", "levels.json"} <= set(deleted)
        assert scenario_fill() is None
        for route in ("design/production", "design/timeline"):
            assert _api_call(stack, "GET", f"/scenarios/{sid}/{route}")[0] == 409, route
        _wait_glyph(page, "PRODUCTION", "WAITING")
        assert errors == []
        assert guard.problems() == []
    finally:
        context.close()
    # the read-only demo beside it: byte- and stat-identical
    assert {
        str(p.relative_to(demos_dir)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(demos_dir.rglob("*"))
        if p.is_file()
    } == demos_before


# --------------------------------------------------------------------------- #
# E2 (rule 234) — Analysis → Schedule → Production capacity
# --------------------------------------------------------------------------- #

CAPACITY = '[data-testid="capacity"]'
CAPACITY_RESULT = '[data-testid="capacity-result"]'
CAPACITY_NOT_RUN = '[data-testid="capacity-not-run"]'
CAPACITY_GROUPS = ("preparation", "stoping", "mucking", "backfill")
CAPACITY_URL = "**/analysis/capacity"


def _capacity_input(group: str) -> str:
    return f"#capacity-limit-{group}"


def _capacity_inputs(page: Any) -> tuple[str, ...]:
    return tuple(page.input_value(_capacity_input(g)) for g in CAPACITY_GROUPS)


def _capacity_button(page: Any, text: str) -> Any:
    return page.locator(f"{CAPACITY} button", has_text=text)


def _capacity_row(page: Any, key: str) -> list[str]:
    cells: list[str] = page.locator(
        f'{CAPACITY_RESULT} [data-compare="{key}"] td'
    ).all_inner_texts()
    return [c.strip() for c in cells]


def _open_capacity(page: Any) -> None:
    _click_stage(page, "ANALYSIS")
    page.wait_for_selector('[data-testid="analysis-center"]')
    page.wait_for_selector('[data-testid="analysis-kpis"]', timeout=JOB_TIMEOUT_MS)
    tab = page.locator('[data-testid="analysis-center"] [role="tab"]', has_text="Schedule")
    if tab.get_attribute("aria-selected") != "true":
        tab.click()
    page.wait_for_selector(f"{CAPACITY} {_capacity_input('backfill')}", timeout=JOB_TIMEOUT_MS)


def _switch_saved(page: Any, name: str, sid: str, stage: str, glyph: str) -> None:
    """Open another saved mine INSIDE the running application (no reload), so
    a request that is still in flight stays alive. Called from the Analysis
    workspace: the application leaves it when another mine is opened, which
    is the sign that the switch has happened."""
    page.click('header button:has-text("File")')
    page.click('[role="menu"] [role="menuitem"]:has-text("Open…")')
    with page.expect_response(
        lambda r: f"/scenarios/{sid}/scene" in r.url and r.status == 200, timeout=JOB_TIMEOUT_MS
    ):
        page.locator('[role="menu"] ul [role="menuitem"]', has_text=name).first.click()
    page.wait_for_selector('[data-testid="analysis-center"]', state="detached")
    _wait_glyph(page, stage, glyph)


def _tree(root: Path) -> dict[str, tuple[int, int, str]]:
    import hashlib

    return {
        str(p.relative_to(root)): (
            p.stat().st_size,
            p.stat().st_mtime_ns,
            hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


class _HeldCapacity:
    """The comparison request under the test's control: while armed, a POST
    to the capacity endpoint is parked until ``release``."""

    def __init__(self, page: Any) -> None:
        self.armed = False
        self.requests = 0
        self._parked: list[Any] = []
        page.route(CAPACITY_URL, self._handle)

    def _handle(self, route: Any) -> None:
        if route.request.method == "POST":
            self.requests += 1
            if self.armed:
                self._parked.append(route)
                return
        route.continue_()

    def wait_parked(self, page: Any) -> None:
        deadline = time.monotonic() + 60.0
        while not self._parked:
            assert time.monotonic() < deadline, "the comparison request was never sent"
            page.wait_for_timeout(100)

    def release(self, page: Any) -> None:
        """Let the parked request through and wait for its answer to arrive."""
        self.armed = False
        parked, self._parked = self._parked, []
        for route in parked:
            with page.expect_response(
                lambda r: r.url.endswith("/analysis/capacity") and r.request.method == "POST"
            ):
                route.continue_()


def test_production_capacity_is_compared_in_the_browser_and_changes_nothing(
    chromium: Any, stack: dict[str, Any]
) -> None:
    """E2 (rule 234) / directive §5.4 — the user path in a real browser over
    the real API, on a small Longhole mine built in a temporary store: the
    Schedule tab shows the method, the rates and the baseline concurrency with
    four EMPTY inputs and no result; a value that is not a limit is explained
    beside its input; the example is loaded only on request; the comparison
    shows baseline, with limits and difference as the backend returned them;
    editing an input marks the figures stale until the comparison is run
    again; a second run is blocked while one is computed; an answer that
    arrives after Clear, or after another mine was opened, is not shown; the
    read-only demo is compared through the same path; Korean shows the
    reviewed terms. Every stored file of the mine and of the demo is byte- and
    stat-identical afterwards, and the timeline the 4D view reads is the same."""
    from tests import analysis_support as fx
    from tests.conftest import small_scenario

    data_dir = stack["data_dir"]
    name, other_name = "E2 capacity mine", "E2 other mine"
    sids: dict[str, str] = {}
    for mine in (name, other_name):
        document = small_scenario(with_fault=True).model_dump(
            mode="json", by_alias=True, exclude={"id", "schema_version"}
        )
        document["name"] = mine
        status, created = _api_call(stack, "POST", "/scenarios", document)
        assert status == 201, created
        sid = sids[mine] = str(created["id"])
        assert _api_call(stack, "POST", f"/scenarios/{sid}/world/generate")[0] == 200
        _to_levels(stack, sid)
        for step in ("design/production", "network/generate", "design/timeline"):
            status, out = _api_call(stack, "POST", f"/scenarios/{sid}/{step}")
            assert status == 200 and out["status"] == "SUCCESS", (step, out)
        status, _ = _api_call(
            stack, "PUT", f"/scenarios/{sid}/analysis/economics-config", fx.config_doc()
        )
        assert status == 200
    sid = sids[name]
    scenario_dir = data_dir / "scenarios" / sid
    assert scenario_dir.is_dir(), sorted(p.name for p in data_dir.iterdir())
    before = _tree(scenario_dir)
    demos_before = _tree(data_dir / "demos")
    timeline_before = _api_call(stack, "GET", f"/scenarios/{sid}/design/timeline")[1]
    analysis_before = _api_call(stack, "GET", f"/scenarios/{sid}/analysis")[1]
    described = _api_call(stack, "GET", f"/scenarios/{sid}/analysis/capacity")[1]
    assert [r["baselineMaxConcurrent"] for r in described["groups"]] == [2, 5, 5, 5]

    context = chromium.new_context(viewport={"width": 1600, "height": 1100})
    guard = _ExternalGuard(context, (stack["web"], stack["api"]))
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    held = _HeldCapacity(page)
    try:
        _open_saved(page, stack["web"], name, "SCHEDULE", "DONE")
        _open_capacity(page)
        # -- 1: the mine, its rates and its baseline concurrency; nothing run ---- #
        section = page.locator(CAPACITY).inner_text()
        assert "PRODUCTION CAPACITY" in section.upper()
        assert "the baseline schedule, the 4D view and the exports are not changed" in section
        assert "1,000 t/d" in section and "1,500 t/d" in section and "500 m³/d" in section
        shown = [
            page.locator(f'{CAPACITY} [data-baseline-concurrent="{g}"]').inner_text()
            for g in CAPACITY_GROUPS
        ]
        assert shown == ["2", "5", "5", "5"]
        assert _capacity_inputs(page) == ("", "", "", "")
        assert page.locator(CAPACITY_RESULT).count() == 0
        assert "No comparison has been run." in page.locator(CAPACITY_NOT_RUN).inner_text()
        compare = _capacity_button(page, "Compare (not saved)")
        assert compare.is_disabled()
        assert held.requests == 0
        # -- 2: a value that is not a limit is explained beside its input -------- #
        for group, text, reason in (
            ("stoping", "0", "Must be from 1 to 1,000,000."),
            ("mucking", "1.5", "Whole numbers only"),
            ("backfill", "-1", "Whole numbers only"),
        ):
            page.fill(_capacity_input(group), text)
            problem = page.locator(f'{CAPACITY} [data-limit-problem="{group}"]')
            assert reason in problem.inner_text(), (group, problem.inner_text())
            assert compare.is_disabled()
        assert held.requests == 0  # nothing invalid was ever sent
        # the example is loaded on request only, and loading it runs nothing
        _capacity_button(page, "Load example (2 / 2 / 2 / 1)").click()
        assert _capacity_inputs(page) == ("2", "2", "2", "1")
        assert page.locator(f"{CAPACITY} [data-limit-problem]").count() == 0
        assert page.locator(CAPACITY_RESULT).count() == 0 and held.requests == 0
        # -- 3: the comparison, as the backend returned it ---------------------- #
        with page.expect_response(
            lambda r: r.url.endswith("/analysis/capacity") and r.request.method == "POST"
        ) as answered:
            compare.click()
        answer = answered.value.json()
        assert answered.value.request.post_data_json == {
            "policy": "FIFO_NONPREEMPTIVE_V1",
            "limits": {"preparation": 2, "stoping": 2, "mucking": 2, "backfill": 1},
        }
        page.wait_for_selector(f'{CAPACITY_RESULT}[data-freshness="CURRENT"]')
        result = page.locator(CAPACITY_RESULT).inner_text()
        assert "CAPACITY COMPARISON — NOT THE BASELINE SCHEDULE" in result
        assert "Computed with: Preparation 2 · Stoping 2 · Mucking 2 · Backfill 1" in result
        base, moved, delta = answer["baseline"], answer["constrained"], answer["delta"]
        assert delta["endDay"] > 0.0 and answer["verification"]["holds"] is True

        def day(value: float) -> str:
            return f"{value:,.1f}".rstrip("0").rstrip(".") + " d"

        assert _capacity_row(page, "endDay") == [
            "Schedule ends",
            day(base["milestones"]["endDay"]),
            day(moved["milestones"]["endDay"]),
            "+" + day(delta["endDay"]),
        ]
        assert _capacity_row(page, "lastMuckingEnd")[1:3] == [
            day(base["milestones"]["lastMuckingEnd"]),
            day(moved["milestones"]["lastMuckingEnd"]),
        ]
        assert _capacity_row(page, "maxUnfilledObjects")[:3] == [
            "Most unfilled stopes at once",
            str(base["backlog"]["maxUnfilledObjects"]),
            str(moved["backlog"]["maxUnfilledObjects"]),
        ]
        npv = _capacity_row(page, "npv")
        assert npv[0] == "Planning NPV" and npv[1] == f"USD {base['economics']['npv']:,.0f}"
        assert npv[2] == f"USD {moved['economics']['npv']:,.0f}"
        fill = next(r for r in answer["groups"] if r["group"] == "backfill")
        fill_row = page.locator(f'{CAPACITY_RESULT} [data-group="backfill"]').inner_text()
        assert fill["longestWaitTaskId"] in fill_row and "5 → 1" in fill_row
        assert "Independent re-check of the result" in result
        assert "the baseline schedule" in section  # the notice is still on screen
        # -- 4: backfill 1 → 2: stale until run again --------------------------- #
        page.fill(_capacity_input("backfill"), "2")
        page.wait_for_selector(f'{CAPACITY_RESULT}[data-freshness="STALE"]')
        stale = page.locator('[data-testid="capacity-stale"]').inner_text()
        assert "The inputs were changed after this comparison." in stale
        assert "Backfill 1" in page.locator('[data-testid="capacity-result-limits"]').inner_text()
        with page.expect_response(
            lambda r: r.url.endswith("/analysis/capacity") and r.request.method == "POST"
        ) as answered:
            compare.click()
        second = answered.value.json()
        page.wait_for_selector(f'{CAPACITY_RESULT}[data-freshness="CURRENT"]')
        page.wait_for_function(
            "(sel) => document.querySelector(sel)?.textContent?.includes('Backfill 2')",
            arg='[data-testid="capacity-result-limits"]',
        )
        assert second["limits"]["backfill"] == 2
        assert _capacity_row(page, "endDay")[2] == day(
            second["constrained"]["milestones"]["endDay"]
        )
        assert second["constrained"]["milestones"]["endDay"] != moved["milestones"]["endDay"]
        sent = held.requests
        # -- a second run is blocked while one is computed; Clear drops the answer #
        held.armed = True
        page.fill(_capacity_input("backfill"), "1")
        compare.click()
        held.wait_parked(page)
        busy = _capacity_button(page, "Comparing…")
        assert busy.is_disabled()
        assert all(page.is_disabled(_capacity_input(g)) for g in CAPACITY_GROUPS)
        busy.click(force=True)
        page.wait_for_timeout(SETTLE_MS)
        assert held.requests == sent + 1  # the blocked click sent nothing
        _capacity_button(page, "Clear comparison").click()
        assert _capacity_inputs(page) == ("", "", "", "")
        held.release(page)
        page.wait_for_timeout(SETTLE_MS)
        assert page.locator(CAPACITY_RESULT).count() == 0  # the late answer is not shown
        assert "No comparison has been run." in page.locator(CAPACITY_NOT_RUN).inner_text()
        # -- an answer for a mine that is no longer on screen is not shown ------- #
        _capacity_button(page, "Load example (2 / 2 / 2 / 1)").click()
        held.armed = True
        _capacity_button(page, "Compare (not saved)").click()
        held.wait_parked(page)
        _switch_saved(page, other_name, sids[other_name], "SCHEDULE", "DONE")
        _open_capacity(page)
        assert _capacity_inputs(page) == ("", "", "", "")  # another mine: nothing carried over
        held.release(page)
        page.wait_for_timeout(SETTLE_MS)
        assert page.locator(CAPACITY_RESULT).count() == 0
        assert "No comparison has been run." in page.locator(CAPACITY_NOT_RUN).inner_text()
        # the comparison survives a look at another Analysis tab …
        _capacity_button(page, "Load example (2 / 2 / 2 / 1)").click()
        _capacity_button(page, "Compare (not saved)").click()
        page.wait_for_selector(f'{CAPACITY_RESULT}[data-freshness="CURRENT"]')
        page.click('[data-testid="analysis-center"] [role="tab"]:has-text("Overview")')
        page.wait_for_selector(CAPACITY, state="detached")
        page.click('[data-testid="analysis-center"] [role="tab"]:has-text("Schedule")')
        page.wait_for_selector(f'{CAPACITY_RESULT}[data-freshness="CURRENT"]')
        assert _capacity_inputs(page) == ("2", "2", "2", "1")
        # -- Korean: the reviewed terms, the same contract ---------------------- #
        _open_saved(page, stack["web"], name, "SCHEDULE", "DONE")
        _open_capacity(page)
        page.click('[data-testid="locale-switch"] [data-locale="ko"]')
        page.wait_for_function(
            "(sel) => document.querySelector(sel)?.textContent?.includes('생산능력 비교')",
            arg=CAPACITY,
        )
        korean = page.locator(CAPACITY).inner_text()
        for term in (
            "준비",
            "채광",
            "적재",
            "충전",
            "기준 일정의 동시 작업 수",
            "저장하지 않습니다",
        ):
            assert term in korean, term
        page.locator(f"{CAPACITY} button", has_text="예시 불러오기 (2 / 2 / 2 / 1)").click()
        page.locator(f"{CAPACITY} button", has_text="비교(저장 안 됨)").click()
        page.wait_for_selector(f'{CAPACITY_RESULT}[data-freshness="CURRENT"]')
        assert _capacity_row(page, "endDay") == [
            "전체 종료",
            day(base["milestones"]["endDay"]),
            day(moved["milestones"]["endDay"]),
            "+" + day(delta["endDay"]),
        ]
        assert (
            "적용 한도: 준비 2 · 채광 2 · 적재 2 · 충전 1"
            in page.locator(CAPACITY_RESULT).inner_text()
        )
        page.click('[data-testid="locale-switch"] [data-locale="en"]')
        page.wait_for_selector('[data-testid="ribbon-tabs"] [data-step="SETUP"]:has-text("Setup")')
        # -- the 4D view still plays the baseline schedule ---------------------- #
        _click_stage(page, "SCHEDULE")
        page.click('[data-testid="view-switcher"] button:has-text("4D")')
        page.wait_for_selector('[data-testid="timeline-day"]', timeout=JOB_TIMEOUT_MS)
        last_day = float(page.get_attribute('[data-testid="timeline-day"]', "max") or "nan")
        assert last_day == pytest.approx(timeline_before["endDay"], abs=1e-6)
        # -- the read-only demo is compared through the same path --------------- #
        page.click('header button:has-text("File")')
        page.click('[role="menu"] [role="menuitem"]:has-text("Demos")')
        page.wait_for_selector('[data-testid="demo-list"] button:not([disabled])')
        page.click('[data-testid="demo-list"] button:not([disabled])')
        page.wait_for_selector('[data-testid="demo-badge"]')
        _wait_glyph(page, "SCHEDULE", "DONE")
        _open_capacity(page)
        assert _capacity_inputs(page) == ("", "", "", "")
        _capacity_button(page, "Load example (2 / 2 / 2 / 1)").click()
        with page.expect_response(
            lambda r: r.url.endswith("/analysis/capacity") and r.request.method == "POST"
        ) as answered:
            _capacity_button(page, "Compare (not saved)").click()
        assert answered.value.status == 200 and answered.value.json()["status"] == "AVAILABLE"
        page.wait_for_selector(f'{CAPACITY_RESULT}[data-freshness="CURRENT"]')
        assert page.locator('[data-testid="demo-badge"]').count() == 1  # still a read-only demo
        assert errors == []
        assert guard.problems() == []
    finally:
        context.close()
    # nothing was written: the mine, the other mine's files and the demo
    assert _tree(scenario_dir) == before
    assert _tree(data_dir / "demos") == demos_before
    assert _api_call(stack, "GET", f"/scenarios/{sid}/design/timeline")[1] == timeline_before
    assert _api_call(stack, "GET", f"/scenarios/{sid}/analysis")[1] == analysis_before
    # the guard still refuses a write to the demo
    status, refused = _api_call(
        stack, "PUT", f"/scenarios/{DEMO_ID}/analysis/economics-config", fx.config_doc()
    )
    assert status == 409 and refused["detail"]["code"] == "DEMO_READ_ONLY"


# --------------------------------------------------------------------------- #
# PR #67 review B1 — a comparison never outlives the baseline it was computed
# from. The mine keeps its id while the server's files change underneath.
# --------------------------------------------------------------------------- #
#: Every pair (the schedule end the baseline facts show, the BASELINE end the
#: comparison table shows — null without a table) that was ever on screen,
#: read at every DOM mutation and at every animation frame.
_CAPACITY_PROBE = """
() => {
  const seen = new Set();
  const read = () => {
    const facts = document.querySelector('[data-testid="capacity-baseline"]');
    if (!facts) return;
    const end = /Baseline: schedule ends\\s*([\\d,.]+ d)/.exec(facts.textContent || '');
    const row = document.querySelector(
      '[data-testid="capacity-result"] [data-compare="endDay"]');
    const cells = row
      ? [...row.querySelectorAll('td')].map((c) => (c.textContent || '').trim())
      : null;
    seen.add(JSON.stringify([end ? end[1] : null, cells ? cells[1] : null]));
  };
  new MutationObserver(read).observe(document.body, {
    subtree: true, childList: true, characterData: true, attributes: true,
  });
  const loop = () => { read(); requestAnimationFrame(loop); };
  loop();
  window.__capacitySeen = seen;
}
"""


class _KeptAnswer:
    """A comparison ANSWER under the test's control: while armed, a POST to
    the capacity endpoint reaches the server at once and the server's real
    response is kept back until ``release`` — so the answer that arrives later
    is the one computed from the files as they were when it was asked for."""

    def __init__(self, page: Any) -> None:
        self.armed = False
        self.posts = 0
        self._kept: list[tuple[Any, Any]] = []
        page.route(CAPACITY_URL, self._handle)

    def _handle(self, route: Any) -> None:
        if route.request.method == "POST":
            self.posts += 1
            if self.armed:
                self._kept.append((route, route.fetch()))
                return
        route.continue_()

    def wait_kept(self, page: Any) -> None:
        deadline = time.monotonic() + 120.0
        while not self._kept:
            assert time.monotonic() < deadline, "the comparison was never answered"
            page.wait_for_timeout(100)

    def release(self, page: Any) -> Any:
        """Deliver the kept answer now; returns its body."""
        self.armed = False
        kept, self._kept = self._kept, []
        assert len(kept) == 1, len(kept)
        route, response = kept[0]
        body = response.json()
        with page.expect_response(
            lambda r: r.url.endswith("/analysis/capacity") and r.request.method == "POST"
        ):
            route.fulfill(response=response)
        return body


def test_a_capacity_comparison_never_outlives_the_baseline_it_was_computed_from(
    chromium: Any, stack: dict[str, Any]
) -> None:
    """PR #67 review B1 — one mine keeps its ID while it is regenerated on the
    server ("in another window"): Longhole (A) → Cut & Fill (B) → Longhole
    at a quarter of the stoping rate (A2). The page never reloads its scene,
    so its query key and its comparison identity stay the same; only the
    baseline the Schedule tab reads again on its way back (a real unmount,
    mount and GET) differs.

    1. compared under A → another tab → back, nothing changed: the comparison
       is still the current one (unchanged behaviour);
    2. compared under A → another tab → regenerated as B → back: once B's
       baseline is drawn there is NO comparison table — not a stale one — and
       the inputs are kept for an explicit new run;
    3. requested under B (the server answers from B, the answer is kept back)
       → another tab → regenerated as A2 → back, A2 drawn → the kept answer
       arrives: nothing is shown; comparing again shows A2's answer only.

    At no DOM mutation and no animation frame is a comparison table on screen
    whose baseline differs from the baseline facts above it."""
    from tests import analysis_support as fx
    from tests.conftest import small_scenario

    name = "E2 regenerated mine"
    longhole = small_scenario(with_fault=True).model_dump(
        mode="json", by_alias=True, exclude={"id", "schema_version"}
    )
    longhole["name"] = name
    cut_fill = json.loads(json.dumps(longhole))
    cut_fill["mining"]["method"] = "CUT_AND_FILL"
    slower = json.loads(json.dumps(longhole))
    slower["schedule"]["stopingTonnesPerDay"] = longhole["schedule"]["stopingTonnesPerDay"] / 4.0
    assert longhole["mining"]["method"] == "LONGHOLE_OPEN_STOPING"

    status, created = _api_call(stack, "POST", "/scenarios", longhole)
    assert status == 201, created
    sid = str(created["id"])

    def generate(document: dict[str, Any] | None) -> dict[str, Any]:
        """Every stage through the API, as another window would; returns what
        the capacity panel will read."""
        if document is not None:
            status, out = _api_call(stack, "PUT", f"/scenarios/{sid}", document)
            assert status == 200, out
        assert _api_call(stack, "POST", f"/scenarios/{sid}/world/generate")[0] == 200
        _to_levels(stack, sid)
        for step in ("design/production", "network/generate", "design/timeline"):
            status, out = _api_call(stack, "POST", f"/scenarios/{sid}/{step}")
            assert status == 200 and out["status"] == "SUCCESS", (step, out)
        if document is None:
            status, _ = _api_call(
                stack, "PUT", f"/scenarios/{sid}/analysis/economics-config", fx.config_doc()
            )
            assert status == 200
        status, described = _api_call(stack, "GET", f"/scenarios/{sid}/analysis/capacity")
        assert status == 200 and described["status"] == "AVAILABLE", described
        return dict(described)

    def day(value: float) -> str:
        return f"{value:,.1f}".rstrip("0").rstrip(".") + " d"

    mine_revisions = (
        "scenarioRevision",
        "networkRevision",
        "productionRevision",
        "timelineRevision",
    )
    a = generate(None)
    assert a["method"] == "LONGHOLE_OPEN_STOPING"

    context = chromium.new_context(viewport={"width": 1600, "height": 1100})
    guard = _ExternalGuard(context, (stack["web"], stack["api"]))
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    kept = _KeptAnswer(page)
    schedule_tab = '[data-testid="analysis-center"] [role="tab"]:has-text("Schedule")'
    overview_tab = '[data-testid="analysis-center"] [role="tab"]:has-text("Overview")'

    def leave() -> None:
        page.click(overview_tab)
        page.wait_for_selector(CAPACITY, state="detached")

    def back(expected: dict[str, Any]) -> None:
        """Return to the Schedule tab: the panel mounts again and reads the
        baseline again; wait until THAT baseline is the one drawn."""
        with page.expect_response(
            lambda r: r.url.endswith("/analysis/capacity") and r.request.method == "GET"
        ) as reread:
            page.click(schedule_tab)
        assert reread.value.json()["sources"] == expected["sources"]
        page.wait_for_function(
            "(text) => (document.querySelector('[data-testid=\"capacity-baseline\"]')"
            "?.textContent || '').includes(text)",
            arg="Baseline: schedule ends" + day(expected["milestones"]["endDay"]),
            timeout=JOB_TIMEOUT_MS,
        )
        page.wait_for_timeout(SETTLE_MS)

    def on_screen() -> dict[str, Any]:
        table = page.locator(CAPACITY_RESULT)
        shown = table.count() == 1
        return {
            "table": table.get_attribute("data-freshness") if shown else None,
            "tableBaselineEnd": _capacity_row(page, "endDay")[1] if shown else None,
            "inputs": _capacity_inputs(page),
            "computing": _capacity_button(page, "Comparing…").count() == 1,
        }

    observed: dict[str, Any] = {}
    try:
        _open_saved(page, stack["web"], name, "SCHEDULE", "DONE")
        _open_capacity(page)
        page.evaluate(_CAPACITY_PROBE)
        # -- 1: compared under A, left, back to the SAME baseline --------------- #
        _capacity_button(page, "Load example (2 / 2 / 2 / 1)").click()
        with page.expect_response(
            lambda r: r.url.endswith("/analysis/capacity") and r.request.method == "POST"
        ) as answered:
            _capacity_button(page, "Compare (not saved)").click()
        first = answered.value.json()
        assert first["sources"] == a["sources"] and first["delta"]["endDay"] > 0.0
        page.wait_for_selector(f'{CAPACITY_RESULT}[data-freshness="CURRENT"]')
        row_a = _capacity_row(page, "endDay")
        assert row_a[1:3] == [
            day(a["milestones"]["endDay"]),
            day(first["constrained"]["milestones"]["endDay"]),
        ]
        leave()
        back(a)
        observed["1 same baseline"] = on_screen()
        assert _capacity_row(page, "endDay") == row_a
        # -- 2: compared under A, left, regenerated as B, back ------------------ #
        leave()
        b = generate(cut_fill)
        assert b["method"] == "CUT_AND_FILL"
        assert all(b["sources"][k] != a["sources"][k] for k in mine_revisions), b["sources"]
        assert b["sources"]["economicsRevision"] == a["sources"]["economicsRevision"]
        assert day(b["milestones"]["endDay"]) != day(a["milestones"]["endDay"])
        back(b)
        observed["2 completed under A, baseline now B"] = on_screen()
        # -- 3: requested under B, left, regenerated as A2, back, answer arrives - #
        if page.locator(CAPACITY_RESULT).count() == 0:
            # (with a table still standing there is nothing more to learn here)
            assert _capacity_inputs(page) == ("2", "2", "2", "1")
        kept.armed = True
        _capacity_button(page, "Compare (not saved)").click()
        kept.wait_kept(page)  # the server has answered from B; the answer waits
        leave()
        a2 = generate(slower)
        assert a2["method"] == "LONGHOLE_OPEN_STOPING"
        assert all(a2["sources"][k] != b["sources"][k] for k in mine_revisions), a2["sources"]
        ends = [day(x["milestones"]["endDay"]) for x in (a, b, a2)]
        assert len(set(ends)) == 3, ends  # three baselines that read differently
        back(a2)
        observed["3 requested under B, baseline now A2, answer not yet here"] = on_screen()
        late = kept.release(page)
        assert late["sources"] == b["sources"]  # it IS the answer computed from B
        page.wait_for_timeout(SETTLE_MS)
        observed["3 … and after the kept answer arrived"] = on_screen()
        # -- compared again: the answer for the baseline on screen, and only it -- #
        posts = kept.posts
        with page.expect_response(
            lambda r: r.url.endswith("/analysis/capacity") and r.request.method == "POST"
        ) as answered:
            _capacity_button(page, "Compare (not saved)").click()
        again = answered.value.json()
        assert kept.posts == posts + 1 and again["sources"] == a2["sources"]
        page.wait_for_selector(f'{CAPACITY_RESULT}[data-freshness="CURRENT"]')
        page.wait_for_timeout(SETTLE_MS)
        observed["compared again under A2"] = on_screen()
        assert _capacity_row(page, "endDay")[1:3] == [
            day(a2["milestones"]["endDay"]),
            day(again["constrained"]["milestones"]["endDay"]),
        ]
        pairs = page.evaluate("() => [...window.__capacitySeen].map((p) => JSON.parse(p))")
        assert errors == []
        assert guard.problems() == []
    finally:
        context.close()

    example = ("2", "2", "2", "1")
    nothing = {"table": None, "tableBaselineEnd": None, "inputs": example, "computing": False}
    assert observed == {
        "1 same baseline": {
            "table": "CURRENT",
            "tableBaselineEnd": day(a["milestones"]["endDay"]),
            "inputs": example,
            "computing": False,
        },
        "2 completed under A, baseline now B": nothing,
        "3 requested under B, baseline now A2, answer not yet here": nothing,
        "3 … and after the kept answer arrived": nothing,
        "compared again under A2": {
            "table": "CURRENT",
            "tableBaselineEnd": day(a2["milestones"]["endDay"]),
            "inputs": example,
            "computing": False,
        },
    }
    # never, not for one frame: a table whose baseline is not the one above it
    assert [p for p in pairs if p[1] is not None and p[1] != p[0]] == [], pairs
    # … and the probe did see every baseline, and both answers under their own
    end_a, end_b, end_a2 = ends
    seen = {(p[0], p[1]) for p in pairs}
    assert {(end_a, end_a), (end_b, None), (end_a2, None), (end_a2, end_a2)} <= seen, pairs
