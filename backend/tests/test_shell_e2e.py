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
import itertools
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


#: every port this module has handed out
_HANDED_OUT: set[int] = set()


def _free_port() -> int:
    """A port nothing listens on — and one this module has not handed out
    before. The ports of several servers are chosen before any of them is
    started, and the kernel may answer the same free port twice: the backend
    and the preview of the production bundle were then one address, the
    preview could not start and every production test failed in its setup."""
    while True:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = int(s.getsockname()[1])
        if port not in _HANDED_OUT:
            _HANDED_OUT.add(port)
            return port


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
#: the 4D day readout (the day field beside the slider) has left the first day
DAY_ADVANCED_JS = """() => {
    const field = document.querySelector('[data-testid="timeline-day-input"]')
    return field !== null && field.value !== '' && Number(field.value) > 0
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
    # Phase 24D: the experiment workspace is a chunk of its own
    experiments = chunk("ExperimentsWorkspace")
    fonts = sorted(p.name for p in assets.glob("DejaVuSans-*.ttf"))
    assert len(fonts) == 1, f"expected the one 3D label font asset, found {fonts}"
    label_font = fonts[0]
    # the built page names no other origin (M2)
    assert not re.search(r"https?://", (dist / "index.html").read_text())
    assert (dist / "licenses" / "fonts-NOTICE.txt").is_file(), "the font notice must ship"
    # what index.html loads up front; a lazy chunk among them would be no lazy chunk
    entry = set(re.findall(r"/assets/([\w.-]+\.js)", (dist / "index.html").read_text()))
    assert not entry & {analysis, fourd, walk, experiments}, entry
    # … and it has nothing behind it but what the page loads anyway: opening
    # Experiments downloads no charting library, no Analysis and no Walk code
    assert static_imports(experiments) <= entry, static_imports(experiments) - entry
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
            "chunks": {
                "analysis": analysis,
                "fourd": fourd,
                "charts": shared.pop(),
                "walk": walk,
                "experiments": experiments,
            },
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
            # 4D opens at its first day, where there is nothing to walk yet: scrub to
            # the last one, as a user would (the day is kept after that — acceptance
            # A2 — so scrubbing again changes nothing)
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


# --------------------------------------------------------------------------- #
# Phase 24D (rule 238) — the experiment workspace in a real browser (D01–D06)
# --------------------------------------------------------------------------- #
EXPERIMENTS = '[data-testid="experiments-workspace"]'
RUNBAR = '[data-testid="experiment-runbar"]'
RUN_STATUS = f'{RUNBAR} [data-testid="experiment-run-status"]'
TERMINAL_RUNS = ("SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED")
#: the sign a negative difference is shown with (U+2212, never a hyphen)
MINUS_SIGN = "\u2212"


def _planned_mine(
    stack: dict[str, Any], name: str, *, economics: bool = True, method: str | None = None
) -> str:
    """A small mine with everything an experiment reads: world, layout,
    levels, network, production, timeline and planning economics
    (``economics=False``: every one of them but the assumptions — a mine
    whose planning economics were never configured). Longhole unless
    ``method`` names another mining method."""
    from tests import analysis_support as fx
    from tests.conftest import small_scenario

    document = small_scenario(with_fault=True).model_dump(
        mode="json", by_alias=True, exclude={"id", "schema_version"}
    )
    document["name"] = name
    if method is not None:
        document["mining"]["method"] = method
    status, created = _api_call(stack, "POST", "/scenarios", document)
    assert status == 201, created
    sid = str(created["id"])
    assert _api_call(stack, "POST", f"/scenarios/{sid}/world/generate")[0] == 200
    _to_levels(stack, sid)
    for step in ("design/production", "network/generate", "design/timeline"):
        status, out = _api_call(stack, "POST", f"/scenarios/{sid}/{step}")
        assert status == 200 and out["status"] == "SUCCESS", (step, out)
    if not economics:
        return sid
    status, _ = _api_call(
        stack, "PUT", f"/scenarios/{sid}/analysis/economics-config", fx.config_doc()
    )
    assert status == 200
    return sid


@pytest.fixture(scope="module")
def experiment_mine(stack: dict[str, Any]) -> dict[str, Any]:
    """ONE mine for the experiment tests. They read it and never change it —
    which is the point of them — so they may share it."""
    name = "Phase 24 experiment mine"
    sid = _planned_mine(stack, name)
    return {"name": name, "sid": sid, "dir": stack["data_dir"] / "scenarios" / sid}


def _open_experiments(page: Any) -> None:
    """The ONE entry: 6 Analysis › Experiments, in the ribbon — with or without a mine."""
    page.click('[data-testid="ribbon-tabs"] [data-step="ANALYSIS"]')
    page.click('[data-tool="analysis-EXPERIMENTS"]')
    page.wait_for_selector(f'{EXPERIMENTS}[data-active="true"]', timeout=60_000)


def _wait_run(page: Any, *statuses: str, timeout: int = JOB_TIMEOUT_MS) -> str:
    """Wait for the OPEN run (the run bar — not a badge of the history) to
    show one of the statuses; returns the one shown."""
    selector = ", ".join(f'{RUN_STATUS}[data-status="{s}"]' for s in statuses)
    page.wait_for_selector(selector, timeout=timeout)
    return str(page.locator(RUN_STATUS).get_attribute("data-status"))


def _experiment_rows(page: Any) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = page.eval_on_selector_all(
        '[data-testid="experiment-row"]',
        "els => els.map(e => ({...e.dataset, text: e.innerText}))",
    )
    return rows


def _experiment_requests(page: Any) -> list[Any]:
    """Every API request of the page that names an experiment route, as it is sent."""
    seen: list[Any] = []
    page.on("request", lambda r: seen.append(r) if "/experiments" in r.url else None)
    return seen


def _posts(seen: list[Any], suffix: str) -> list[Any]:
    return [r for r in seen if r.method == "POST" and r.url.split("?")[0].endswith(suffix)]


def _wait_api_run(stack: dict[str, Any], eid: str, rid: str) -> dict[str, Any]:
    deadline = time.monotonic() + JOB_TIMEOUT_MS / 1000
    while True:
        status, run = _api_call(stack, "GET", f"/experiments/{eid}/runs/{rid}")
        assert status == 200, run
        if run["status"] in TERMINAL_RUNS:
            return dict(run)
        assert time.monotonic() < deadline, f"run {rid} never ended: {run['status']}"
        time.sleep(0.5)


class _HeldGets:
    """GET requests of one URL under the test's control: while armed they are
    parked until ``release`` — a late answer, made on purpose."""

    def __init__(self, page: Any, url: re.Pattern[str]) -> None:
        self.armed = False
        self.passed = 0
        self._parked: list[Any] = []
        page.route(url, self._handle)

    def _handle(self, route: Any) -> None:
        if route.request.method == "GET":
            if self.armed:
                self._parked.append(route)
                return
            self.passed += 1
        route.continue_()

    def wait_parked(self, page: Any) -> None:
        deadline = time.monotonic() + 60.0
        while not self._parked:
            assert time.monotonic() < deadline, "no request was ever parked"
            page.wait_for_timeout(100)

    def release(self, page: Any) -> None:
        self.armed = False
        parked, self._parked = self._parked, []
        for route in parked:
            route.continue_()
        page.wait_for_timeout(600)


def test_d01_d03_d04_a_factor_experiment_is_defined_run_compared_saved_and_opened_again(
    chromium: Any, stack: dict[str, Any], experiment_mine: dict[str, Any], tmp_path: Path
) -> None:
    """Directive §8 D01 / D03 / D04 (and the request half of D02), in a real
    browser over the real API. The Experiments entry is ONE ribbon tool that
    works with no mine open and downloads nothing until it is opened; opening
    it completes no stage. A 3 × 3 factor experiment is defined step by step
    (a bad value is refused beside its input, the request is what was
    reviewed and carries a key), an answer that is lost is asked for again
    with the SAME key and makes ONE experiment, two clicks register ONE run,
    and the run is followed until it has ended and then no more. The
    comparison is the stored run: rows, grid and scatter are the same cases,
    a selection never moves the baseline, sorting and filtering change the
    list only, a Planning IRR that is not defined is said so. Both files are
    saved, parsed by ordinary parsers and held against the API. A new browser
    with no mine open reads the same experiment back — with GET requests only
    and not one byte of the experiment store changed. The mine is byte- and
    stat-identical afterwards."""
    sid, name = experiment_mine["sid"], experiment_mine["name"]
    data_dir: Path = stack["data_dir"]
    before = _tree(experiment_mine["dir"])
    analysis = _api_call(stack, "GET", f"/scenarios/{sid}/analysis")[1]

    context = chromium.new_context(viewport={"width": 1900, "height": 1100}, accept_downloads=True)
    guard = _ExternalGuard(context, (stack["web"], stack["api"]))
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    modules: list[str] = []
    page.on("request", lambda r: modules.append(r.url) if "/src/experiments/" in r.url else None)
    seen = _experiment_requests(page)
    try:
        # -- the entry, with no mine open --------------------------------------- #
        page.goto(stack["web"])
        page.wait_for_selector('[data-testid="flow-graph"]', timeout=60_000)
        page.click('[data-testid="ribbon-tabs"] [data-step="ANALYSIS"]')
        tools = page.eval_on_selector_all(
            '[data-group="analysis-tabs"] [data-tool]',
            "els => els.map(e => [e.dataset.tool, e.disabled])",
        )
        assert [t for t, disabled in tools if not disabled] == ["analysis-EXPERIMENTS"], tools
        assert sum(1 for t, _ in tools if "EXPERIMENT" in t) == 1
        assert modules == [], "the experiment workspace was downloaded before it was opened"
        page.click('[data-tool="analysis-EXPERIMENTS"]')
        page.wait_for_selector(f'{EXPERIMENTS}[data-active="true"]', timeout=60_000)
        assert any("ExperimentsWorkspace" in url for url in modules)
        assert "No mine is open" in page.locator('[data-testid="experiments-no-mine"]').inner_text()
        assert page.locator('[data-testid="experiment-new"]').is_disabled()
        assert (
            "Open a mine to define an experiment on it."
            in page.locator('[data-testid="experiment-new-blocked"]').inner_text()
        )
        _assert_single_primary(page, "experiments with no mine")

        # -- with the mine: opening the experiments completes nothing ----------- #
        _open_saved(page, stack["web"], name, "SCHEDULE", "DONE")
        analysis_glyph = _glyphs(page)["ANALYSIS"]
        assert analysis_glyph != "DONE"
        _open_experiments(page)
        page.wait_for_selector('[data-testid="experiments-empty"]')
        assert _glyphs(page)["ANALYSIS"] == analysis_glyph, "opening Experiments completed Analysis"
        assert page.locator(EXPERIMENTS).get_attribute("data-layout") == "WIDE"

        # -- define: mine → kind → cases → review ------------------------------- #
        page.click('[data-testid="experiment-new"]')
        mine_step = page.locator('[data-testid="experiment-step-mine"]')
        mine_step.wait_for()
        shown = mine_step.inner_text()
        assert name in shown and analysis["sources"]["scenarioRevision"] in shown
        assert "This experiment does not change the source mine." in shown
        page.click('[data-testid="experiment-wizard-next"]')
        assert page.locator('[data-testid="experiment-wizard-next"]').is_disabled()
        page.check('[data-testid="experiment-kind-WHAT_IF"]')
        page.click('[data-testid="experiment-wizard-next"]')
        # the worked examples are definitions: the list, then the grid again
        page.click('[data-testid="experiment-preset-BASE_D120"]')
        assert page.locator('[data-testid="experiment-case-count"]').inner_text() == "2 cases"
        assert page.locator('[data-testid="experiment-case-label-0"]').input_value() == "D120"
        page.click('[data-testid="experiment-preset-GRID_3X3"]')
        assert page.locator('[data-testid="experiment-case-count"]').inner_text() == "9 cases"
        # a value that is no multiplier is refused beside its input
        page.fill('[data-testid="experiment-axis-values-0"]', "0.8, 1, 12")
        problems = page.locator('[data-testid="experiment-wizard-problems"]').inner_text()
        assert "Development rate: 12 is outside the range" in problems
        assert page.locator('[data-testid="experiment-wizard-next"]').is_disabled()
        page.fill('[data-testid="experiment-axis-values-0"]', "0.8, 1, 1.2")
        page.click('[data-testid="experiment-wizard-next"]')
        page.fill('[data-testid="experiment-name"]', "Schedule rates 3 x 3")
        review = page.locator('[data-testid="experiment-step-review"]').inner_text()
        assert "Known after the inputs are kept" in review
        assert page.locator('[data-testid="experiment-review-cases"] li').count() == 9
        assert _posts(seen, "/experiments") == [], "nothing is sent before the inputs are kept"

        # -- keep the inputs: the first answer is LOST, the same request is sent again -- #
        lost = {"n": 0}

        def lose_the_first_answer(route: Any) -> None:
            if route.request.method == "POST" and lost["n"] == 0:
                lost["n"] += 1
                route.fetch()  # the server made the experiment …
                route.abort()  # … and the answer never arrives
                return
            route.continue_()

        page.route(re.compile(rf".*/scenarios/{sid}/experiments$"), lose_the_first_answer)
        page.click('[data-testid="experiment-freeze"]')
        refused = page.locator('[data-testid="experiment-wizard-refused"]')
        refused.wait_for()
        assert "NO_ANSWER" in refused.inner_text()
        with page.expect_response(
            lambda r: r.url.endswith(f"/scenarios/{sid}/experiments") and r.request.method == "POST"
        ) as answered:
            page.click('[data-testid="experiment-freeze"]')
        assert answered.value.status == 200, "the key names the experiment the lost request made"
        kept = answered.value.json()
        eid = kept["experimentId"]
        sent = _posts(seen, f"/scenarios/{sid}/experiments")
        assert len(sent) == 2
        assert sent[0].headers["idempotency-key"] == sent[1].headers["idempotency-key"]
        assert (
            sent[0].post_data_json
            == sent[1].post_data_json
            == {
                "kind": "WHAT_IF",
                "expectedScenarioRevision": analysis["sources"]["scenarioRevision"],
                "expectedSources": {
                    "networkRevision": analysis["sources"]["networkRevision"],
                    "productionRevision": analysis["sources"]["productionRevision"],
                    "timelineRevision": analysis["sources"]["timelineRevision"],
                    "economicsRevision": analysis["sources"]["economicsRevision"],
                },
                "name": "Schedule rates 3 x 3",
                "axes": [
                    {"key": "developmentRate", "values": [0.8, 1, 1.2]},
                    {"key": "miningRate", "values": [0.8, 1, 1.2]},
                ],
            }
        )
        listed = _api_call(stack, "GET", f"/experiments?scenarioId={sid}")[1]["items"]
        assert [i["experimentId"] for i in listed] == [eid], "two requests made two experiments"
        # kept and not run: the definition and its limits as the server answered them
        page.wait_for_selector('[data-testid="experiment-no-run"]')
        assert (
            page.locator('[data-testid="experiment-detail"]').get_attribute("data-experiment")
            == eid
        )
        record = page.locator('[data-testid="experiment-record"]').inner_text()
        assert "9 of at most 100" in record and "20,000 per case" in record
        assert "not a check of every byte" in record
        start = page.locator('[data-testid="experiment-start-run"]')
        assert (
            start.get_attribute("data-emphasis") == "emphasis"
            and start.inner_text() == "START THE RUN"
        )
        assert page.locator('button[data-emphasis="emphasis"]:enabled').count() == 1
        _assert_single_primary(page, "an experiment that was kept")

        # -- run: two clicks, one run; followed to its end, then no more --------- #
        run_url = re.compile(rf".*/experiments/{eid}/runs/[0-9a-f]+$")
        start.dblclick()
        assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
        registered = _posts(seen, f"/experiments/{eid}/runs")
        assert 1 <= len(registered) <= 2
        assert len({r.headers["idempotency-key"] for r in registered}) == 1
        runs = _api_call(stack, "GET", f"/experiments/{eid}")[1]["runs"]
        assert len(runs) == 1, "two clicks registered two runs"
        rid = runs[0]["runId"]
        run = _api_call(stack, "GET", f"/experiments/{eid}/runs/{rid}")[1]
        polls = [r for r in seen if r.method == "GET" and run_url.match(r.url)]
        asked = len(polls)
        assert asked >= 1
        page.wait_for_timeout(4000)
        assert len([r for r in seen if r.method == "GET" and run_url.match(r.url)]) == asked, (
            "a run that has ended is still asked for"
        )

        # -- D03: the comparison is the stored run ------------------------------- #
        cases = run["cases"]
        by_id = {c["caseId"]: c for c in cases}
        rows = _experiment_rows(page)
        assert [r["case"] for r in rows] == [c["caseId"] for c in cases]
        assert [r["ordinal"] for r in rows] == [str(n) for n in range(1, 10)]
        assert [r["case"] for r in rows if r["baseline"] == "true"] == [run["baselineCaseId"]]
        # a row is a row: the case column keeps a width of its own (a title that
        # may break anywhere was squeezed to a letter a line by the other columns)
        first_row = page.locator('[data-testid="experiment-row"]').first
        case_cell, whole_row = first_row.locator("th").bounding_box(), first_row.bounding_box()
        assert case_cell is not None and whole_row is not None
        assert case_cell["width"] >= 150 and whole_row["height"] <= 110, (case_cell, whole_row)
        cells = page.locator('[data-testid="experiment-heat-cell"]')
        assert cells.count() == 9
        assert cells.evaluate_all("els => els.map(e => e.dataset.case)") == [
            c["caseId"] for c in cases
        ]
        # the first row that is not the baseline is open; grid, table and detail agree
        selected = [r["case"] for r in rows if r["selected"] == "true"]
        assert selected == [cases[0]["caseId"]]
        assert cells.nth(0).get_attribute("aria-pressed") == "true"
        detail = page.locator('[data-testid="experiment-selected-detail"]')
        assert detail.get_attribute("data-case") == cases[0]["caseId"]
        # select the ninth in the GRID, by keyboard: table and detail follow
        cells.nth(8).focus()
        page.keyboard.press("Enter")
        rows = _experiment_rows(page)
        assert [r["case"] for r in rows if r["selected"] == "true"] == [cases[8]["caseId"]]
        assert detail.get_attribute("data-case") == cases[8]["caseId"]
        assert [r["case"] for r in rows if r["baseline"] == "true"] == [run["baselineCaseId"]]
        ninth = cases[8]
        npv_card = page.locator('[data-testid="experiment-summary-card"][data-card="planningNpv"]')
        sign = "+" if ninth["difference"]["planningNpv"] > 0 else MINUS_SIGN
        assert f"vs baseline {sign}" in npv_card.inner_text()
        assert f"{ninth['outcome']['planningNpv']:,.0f}" in detail.inner_text()
        assert f"{abs(ninth['difference']['planningNpv']):,.0f}" in detail.inner_text()
        # a Planning IRR that is not defined is said so, with its reason — never 0 %
        irr = ninth["outcome"]["planningIrr"]
        shown_irr = page.locator('[data-testid="experiment-selected-irr"]').inner_text()
        if irr["status"] == "NOT_DEFINED":
            assert shown_irr == f"Not defined · {irr['reason']}"
            assert "0 %" not in page.locator('[data-testid="experiment-table"]').inner_text()
        else:
            assert shown_irr == f"{irr['annualRate'] * 100:,.2f}".rstrip("0").rstrip(".") + " %"
        # the other value of the grid is the other stored number
        first_cell = cells.nth(0).inner_text()
        page.select_option('[data-testid="experiment-metric"]', "mineDurationDays")
        assert cells.nth(0).inner_text() != first_cell
        assert f"{cases[0]['outcome']['mineDurationDays']:,.1f}".rstrip("0").rstrip(".") in (
            cells.nth(0).inner_text()
        )
        # a sort and a filter change the LIST: not the grid, the baseline or the selection
        page.select_option('[data-testid="experiment-sort"]', "NPV_DESC")
        ordered = sorted(cases, key=lambda c: -c["outcome"]["planningNpv"])
        rows = _experiment_rows(page)
        assert [r["case"] for r in rows] == [c["caseId"] for c in ordered]
        assert cells.evaluate_all("els => els.map(e => e.dataset.case)") == [
            c["caseId"] for c in cases
        ]
        assert [r["case"] for r in rows if r["baseline"] == "true"] == [run["baselineCaseId"]]
        assert [r["case"] for r in rows if r["selected"] == "true"] == [cases[8]["caseId"]]
        page.select_option('[data-testid="experiment-filter"]', "WITHOUT_NUMBERS")
        assert _experiment_rows(page) == []
        assert (
            "The run still has 9 case(s)."
            in page.locator('[data-testid="experiment-table-empty"]').inner_text()
        )
        assert cells.count() == 9
        page.click('[data-testid="experiment-reset-view"]')
        assert [r["ordinal"] for r in _experiment_rows(page)] == [str(n) for n in range(1, 10)]
        page.click('[data-testid="experiment-goto-baseline"]')
        rows = _experiment_rows(page)
        assert [r["case"] for r in rows if r["selected"] == "true"] == [run["baselineCaseId"]]
        assert "This is the baseline" in npv_card.inner_text()
        # the scatter is the same nine cases; a point is chosen with the keyboard
        page.select_option('[data-testid="experiment-plot-kind"]', "SCATTER")
        points = page.locator('[data-testid="experiment-scatter-point"]')
        assert points.evaluate_all("els => els.map(e => e.dataset.case)") == [
            c["caseId"] for c in cases
        ]
        points.nth(2).focus()
        page.keyboard.press("Enter")
        assert detail.get_attribute("data-case") == cases[2]["caseId"]
        assert points.nth(2).get_attribute("aria-pressed") == "true"
        assert by_id[run["baselineCaseId"]]["baseline"] is True

        # -- a re-read the server REFUSES is said; what is shown is the last answer -- #
        refusing = {"on": True}

        def refuse_the_reread(route: Any) -> None:
            if refusing["on"] and route.request.method == "GET":
                route.fulfill(
                    status=409,
                    content_type="application/json",
                    headers={"access-control-allow-origin": stack["web"]},
                    body=json.dumps(
                        {
                            "detail": {
                                "code": "EXPERIMENT_RECORD_DAMAGED",
                                "message": "the record of this experiment cannot be read",
                            }
                        }
                    ),
                )
                return
            route.continue_()

        reread_url = re.compile(rf".*/experiments/{eid}$")
        page.route(reread_url, refuse_the_reread)
        page.click('[data-testid="experiments-refresh"]')
        reread = page.locator('[data-testid="experiment-reread-problem"]')
        reread.wait_for()
        assert "EXPERIMENT_RECORD_DAMAGED" in reread.inner_text()
        assert "the last answer" in reread.inner_text()
        assert [r["case"] for r in _experiment_rows(page)] == [c["caseId"] for c in cases]
        refusing["on"] = False
        page.click('[data-testid="experiments-refresh"]')
        reread.wait_for(state="detached")
        page.unroute(reread_url, refuse_the_reread)

        # -- D04: both files, parsed by ordinary parsers, held against the API --- #
        with page.expect_download() as saved_csv:
            page.click('[data-testid="experiment-export-csv"]')
        csv_path = tmp_path / saved_csv.value.suggested_filename
        saved_csv.value.save_as(csv_path)
        assert csv_path.suffix == ".csv" and rid in csv_path.name
        import csv as csv_module

        text = csv_path.read_text(encoding="utf-8")
        parsed = list(csv_module.DictReader(text.splitlines()))
        assert [r["ordinal"] for r in parsed] == [str(n) for n in range(1, 10)]
        assert [r["caseId"] for r in parsed] == [c["caseId"] for c in cases]
        for row, case in zip(parsed, cases, strict=True):
            assert float(row["planningNpv"]) == case["outcome"]["planningNpv"]
            assert float(row["mineDurationDays"]) == case["outcome"]["mineDurationDays"]
            assert float(row["difference.planningNpv"]) == case["difference"]["planningNpv"]
            assert row["baseline"] == str(case["baseline"]).lower()
            assert row["planningIrrStatus"] == case["outcome"]["planningIrr"]["status"]
            assert row["irrReason"] == (case["outcome"]["planningIrr"]["reason"] or "")
            assert row["currencyCode"] == "USD" and row["timeUnit"] == "d"
            assert row["runStatus"] == "SUCCEEDED" and row["experimentId"] == eid
            assert float(row["factor.developmentRate"]) == case["factors"]["developmentRate"]
        with page.expect_download() as saved_json:
            page.click('[data-testid="experiment-export-json"]')
        json_path = tmp_path / saved_json.value.suggested_filename
        saved_json.value.save_as(json_path)
        document = json.loads(json_path.read_text(encoding="utf-8"))
        assert document["exportFormat"] == "experiment-run-export-v1"
        assert [c["outcome"] for c in document["cases"]] == [c["outcome"] for c in cases]
        assert [c["difference"] for c in document["cases"]] == [c["difference"] for c in cases]
        # the two files say the same raw values
        assert [float(r["planningNpv"]) for r in parsed] == [
            c["outcome"]["planningNpv"] for c in document["cases"]
        ]
        assert str(data_dir) not in text and str(data_dir) not in json_path.read_text()
        assert errors == [], errors
        assert guard.problems() == []
    finally:
        context.close()

    # -- D01: a NEW browser with no mine open reads it back, and computes nothing -- #
    store_before = _tree(data_dir / "experiments")
    context = chromium.new_context(viewport={"width": 1900, "height": 1100})
    guard = _ExternalGuard(context, (stack["web"], stack["api"]))
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    api_requests: list[Any] = []
    page.on("request", lambda r: api_requests.append(r) if "/api/v1/" in r.url else None)
    try:
        page.goto(stack["web"])
        page.wait_for_selector('[data-testid="flow-graph"]', timeout=60_000)
        _open_experiments(page)
        item = page.locator(f'[data-testid="experiment-history-item"][data-experiment="{eid}"]')
        item.wait_for()
        assert "Schedule rates 3 x 3" in item.inner_text() and sid in item.inner_text()
        item.click()
        assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
        page.wait_for_selector('[data-testid="experiment-heat-cell"]')
        rows = _experiment_rows(page)
        assert [r["case"] for r in rows] == [c["caseId"] for c in cases]
        assert [r["case"] for r in rows if r["baseline"] == "true"] == [run["baselineCaseId"]]
        table = page.locator('[data-testid="experiment-table"]').inner_text()
        for case in cases:
            assert f"USD {case['outcome']['planningNpv']:,.0f}" in table
        assert "USD" in page.locator('[data-testid="experiment-summary"]').inner_text()
        context_line = page.locator('[data-testid="experiment-context"]').inner_text()
        assert "9 cases on one kept input set of" in context_line and "#5" in context_line
        assert page.locator('[data-testid="experiment-notices"] [role="alert"]').count() == 0
        assert (
            "Last answer from the server"
            in page.locator('[data-testid="experiments-status"]').inner_text()
        )
        # looking is reading: GET requests only, and not one stored byte moved
        assert {r.method for r in api_requests} == {"GET"}
        assert _tree(data_dir / "experiments") == store_before
        assert errors == [], errors
        assert guard.problems() == []
    finally:
        context.close()
    assert _tree(experiment_mine["dir"]) == before, "the experiment changed the mine"
    work = data_dir / "experiments-work"
    assert not work.exists() or list(work.iterdir()) == []


def test_d01_d02_design_candidates_are_compared_stopped_retried_and_never_mixed(
    chromium: Any, stack: dict[str, Any], experiment_mine: dict[str, Any]
) -> None:
    """Directive §8 D01 (second kind) / D02 / C06 in a real browser. Two
    layout candidates are picked with the baseline said apart from the
    candidate the mine has selected; the run shows the candidate and the
    stage the server reports; while it runs no file is offered and the API
    refuses one. The comparison is a scatter of the same two cases as the
    table. A second run is stopped: what the cancel request answered and the
    CANCELLED run are two things, its cases say they were not run, and it is
    retried as a NEW run that names its parent. An answer that arrives late
    for one run is never shown in place of the run that is open, going
    A → B → A shows A, and a run that has ended is not asked for again. The
    mine, its catalogue and its selected candidate are what they were."""
    sid, name = experiment_mine["sid"], experiment_mine["name"]
    data_dir: Path = stack["data_dir"]
    before = _tree(experiment_mine["dir"])
    catalogue_before = _api_call(stack, "GET", f"/scenarios/{sid}/design/layout-v2")[1]
    listing = _api_call(stack, "GET", f"/scenarios/{sid}/experiments/design-candidates")[1]
    assert listing["supported"] is True, listing["reasons"]
    eligible = [c for c in listing["candidates"] if c["eligible"]]
    first, third = eligible[0]["candidateId"], eligible[2]["candidateId"]
    # another kept experiment of the mine, to go to and come back from
    status, other = _api_call(
        stack,
        "POST",
        f"/scenarios/{sid}/experiments",
        {
            "kind": "WHAT_IF",
            "expectedScenarioRevision": listing["scenarioRevision"],
            "name": "The other experiment",
            "cases": [{"label": "BASE", "factors": {}}, {"factors": {"miningCost": 1.1}}],
        },
    )
    assert status == 201, other
    other_id = other["experimentId"]

    context = chromium.new_context(viewport={"width": 1900, "height": 1100})
    guard = _ExternalGuard(context, (stack["web"], stack["api"]))
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    seen = _experiment_requests(page)
    try:
        _open_saved(page, stack["web"], name, "SCHEDULE", "DONE")
        _open_experiments(page)
        page.click('[data-testid="experiment-new"]')
        page.click('[data-testid="experiment-wizard-next"]')
        page.check('[data-testid="experiment-kind-LAYOUT_CANDIDATE"]')
        page.click('[data-testid="experiment-wizard-next"]')
        table = page.locator('[data-testid="experiment-candidate-table"]')
        table.wait_for()
        options = table.locator('[data-testid="experiment-candidate-option"]')
        assert options.evaluate_all("els => els.map(e => e.dataset.candidate)") == [
            c["candidateId"] for c in eligible
        ]
        # the candidate the MINE has selected is marked — and is no baseline until one is chosen
        marked = table.locator(
            '[data-testid="experiment-candidate-option"]:has-text("Selected in the mine")'
        )
        assert marked.evaluate_all("els => els.map(e => e.dataset.candidate)") == [
            c["candidateId"] for c in eligible if c["selectedInSource"]
        ]
        assert page.locator('[data-testid="experiment-wizard-next"]').is_disabled()
        picks = table.locator('[data-testid="experiment-candidate-pick"]')
        picks.nth(2).check()
        picks.nth(0).check()
        # the first one picked is the baseline until another is chosen: choose it by hand
        baselines = table.locator('[data-testid="experiment-baseline-pick"]')
        assert baselines.nth(2).is_checked()
        baselines.nth(0).check()
        others = page.locator('[data-testid="experiment-candidates-ineligible"]')
        assert (
            f"{len(listing['candidates']) - len(eligible)} other candidate(s)"
            in others.inner_text()
        )
        page.click('[data-testid="experiment-wizard-next"]')
        review = page.locator('[data-testid="experiment-step-review"]').inner_text()
        assert listing["layoutRevision"] in review and "20,000 per case" in review
        with page.expect_response(
            lambda r: r.url.endswith(f"/scenarios/{sid}/experiments") and r.request.method == "POST"
        ) as answered:
            page.click('[data-testid="experiment-freeze"]')
        assert answered.value.status == 201
        assert answered.value.request.post_data_json == {
            "kind": "LAYOUT_CANDIDATE",
            "expectedScenarioRevision": listing["scenarioRevision"],
            "expectedLayoutRevision": listing["layoutRevision"],
            "candidateIds": [third, first],
            "baselineCandidateId": first,
        }
        eid = answered.value.json()["experimentId"]
        page.wait_for_selector('[data-testid="experiment-no-run"]')

        def register() -> str:
            with page.expect_response(
                lambda r: r.url.endswith(f"/experiments/{eid}/runs") and r.request.method == "POST"
            ) as registered:
                page.click('[data-testid="experiment-start-run"]')
            assert registered.value.status == 202, registered.value.text()
            return str(registered.value.json()["runId"])

        # -- run 1: the candidate and the stage the server says; no file meanwhile -- #
        run1 = register()
        page.wait_for_selector('[data-testid="experiment-progress-stage"]', timeout=60_000)
        assert "candidate" in page.locator('[data-testid="experiment-progress-stage"]').inner_text()
        assert _wait_run(page, "QUEUED", "RUNNING", *TERMINAL_RUNS) in (
            "QUEUED",
            "RUNNING",
            "SUCCEEDED",
        )
        if page.locator(RUN_STATUS).get_attribute("data-status") in ("QUEUED", "RUNNING"):
            assert page.locator('[data-testid="experiment-export-csv"]').is_disabled()
            refused, detail = _api_call(
                stack, "GET", f"/experiments/{eid}/runs/{run1}/export?format=csv"
            )
            if refused != 200:  # the run may have ended between the two looks
                assert refused == 409 and detail["detail"]["code"] == "EXPERIMENT_RUN_NOT_FINISHED"
        assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
        stored = _api_call(stack, "GET", f"/experiments/{eid}/runs/{run1}")[1]
        cases = stored["cases"]
        assert [c["candidateId"] for c in cases] == [third, first]
        assert stored["baselineCaseId"] == cases[1]["caseId"]
        points = page.locator('[data-testid="experiment-scatter-point"]')
        points.first.wait_for()
        assert page.locator('[data-testid="experiment-heat-cell"]').count() == 0
        assert points.evaluate_all("els => els.map(e => e.dataset.case)") == [
            c["caseId"] for c in cases
        ]
        rows = _experiment_rows(page)
        assert [r["case"] for r in rows] == [c["caseId"] for c in cases]
        assert [r["case"] for r in rows if r["baseline"] == "true"] == [cases[1]["caseId"]]
        # what is open is the candidate that is NOT the baseline; table, plot and detail agree
        assert [r["case"] for r in rows if r["selected"] == "true"] == [cases[0]["caseId"]]
        assert points.nth(0).get_attribute("aria-pressed") == "true"
        detail = page.locator('[data-testid="experiment-selected-detail"]')
        assert detail.get_attribute("data-case") == cases[0]["caseId"]
        shown = detail.inner_text()
        assert third in shown and f"{abs(cases[0]['difference']['planningNpv']):,.0f}" in shown
        negative = cases[0]["difference"]["planningNpv"] < 0
        assert (f"{MINUS_SIGN}USD" if negative else "+USD") in shown
        for stage in ("RESTORE", "ACTIVATE", "LEVELS", "NETWORK", "TIMELINE", "EVALUATE"):
            assert stage in page.locator('[data-testid="experiment-selected-stages"]').inner_text()
        for word in ("best", "winner", "recommend", "optimal"):
            assert (
                word not in page.locator('[data-testid="experiment-detail"]').inner_text().lower()
            )

        # -- run 2 is stopped: "accepted" and CANCELLED are two things ----------- #
        assert page.locator('[data-testid="experiment-start-run"]').inner_text() == "RUN AGAIN"
        run2 = register()
        assert run2 != run1
        _wait_run(page, "QUEUED", "RUNNING")
        with page.expect_response(
            lambda r: r.url.endswith(f"/runs/{run2}/cancel") and r.request.method == "POST"
        ) as stopped:
            page.click('[data-testid="experiment-cancel-run"]')
        assert stopped.value.status == 200
        accepted = stopped.value.json()
        assert accepted["cancelRequested"] is True
        assert accepted["status"] in ("QUEUED", "RUNNING", "CANCELLED")
        assert _wait_run(page, *TERMINAL_RUNS) == "CANCELLED"
        notice = page.locator('[data-testid="experiment-notice-run"]').inner_text()
        assert "This run was cancelled." in notice and "CANCELLED_BY_REQUEST" in notice
        assert page.locator('[data-testid="experiment-notice-cancel"]').count() == 0
        assert page.locator('[data-testid="experiment-cancel-run"]').count() == 0
        cancelled = _api_call(stack, "GET", f"/experiments/{eid}/runs/{run2}")[1]
        rows = _experiment_rows(page)
        assert [r["execution"] for r in rows] == [c["execution"] for c in cancelled["cases"]]
        assert "NOT_RUN" in {r["execution"] for r in rows}
        assert "Not run" in page.locator('[data-testid="experiment-table"]').inner_text()
        # the run that had succeeded is what it was
        page.select_option('[data-testid="experiment-run-select"]', run1)
        assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
        assert [r["execution"] for r in _experiment_rows(page)] == ["COMPLETED", "COMPLETED"]
        page.select_option('[data-testid="experiment-run-select"]', run2)
        assert _wait_run(page, *TERMINAL_RUNS) == "CANCELLED"

        # -- run 3 is the RETRY of run 2; a late answer for it is never shown for run 1 -- #
        assert page.locator('[data-testid="experiment-start-run"]').inner_text() == "RETRY THIS RUN"
        run3 = register()
        retried = _posts(seen, f"/experiments/{eid}/runs")[-1]
        assert retried.post_data_json == {"retryOf": run2}
        assert run3 not in (run1, run2)
        _wait_run(page, "QUEUED", "RUNNING")
        parent = page.locator('[data-testid="experiment-run-parent"]').inner_text()
        assert "Run 2" in parent and run2 in parent
        held = _HeldGets(page, re.compile(rf".*/experiments/{eid}/runs/{run3}$"))
        held.armed = True
        held.wait_parked(page)
        page.select_option('[data-testid="experiment-run-select"]', run1)
        assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
        held.release(page)  # the answer for run 3 arrives while run 1 is open
        assert page.locator(RUN_STATUS).get_attribute("data-status") == "SUCCEEDED"
        assert run1 in page.locator('[data-testid="experiment-run-facts"]').inner_text()
        assert [r["case"] for r in _experiment_rows(page)] == [c["caseId"] for c in cases]
        assert [r["execution"] for r in _experiment_rows(page)] == ["COMPLETED", "COMPLETED"]
        # run 3 ends on the server while run 1 is what is open. Nothing asks for
        # run 3 — the experiment is asked until it says run 3 has ended, and
        # then another run is offered; what is open stays run 1
        assert _wait_api_run(stack, eid, run3)["status"] == "SUCCEEDED"
        page.wait_for_selector('[data-testid="experiment-start-run"]:enabled', timeout=30_000)
        assert page.locator('[data-testid="experiment-start-run"]').inner_text() == "RUN AGAIN"
        assert page.locator(RUN_STATUS).get_attribute("data-status") == "SUCCEEDED"
        assert run1 in page.locator('[data-testid="experiment-run-facts"]').inner_text()

        # -- A → B → A: what is shown is A -------------------------------------- #
        page.click(f'[data-testid="experiment-history-item"][data-experiment="{other_id}"]')
        # a run registered in A holds back nothing in B: B's first run is offered,
        # and what is registered is a run of B
        page.wait_for_selector(f'[data-testid="experiment-detail"][data-experiment="{other_id}"]')
        page.wait_for_selector('[data-testid="experiment-no-run"]')
        offered = page.locator('[data-testid="experiment-start-run"]')
        assert offered.inner_text() == "START THE RUN" and offered.is_enabled(), (
            "a run registered in one experiment held back the first run of another"
        )
        with page.expect_response(
            lambda r: r.url.endswith(f"/experiments/{other_id}/runs") and r.request.method == "POST"
        ) as other_run:
            offered.click()
        assert other_run.value.status == 202, other_run.value.text()
        page.click(f'[data-testid="experiment-history-item"][data-experiment="{eid}"]')
        page.wait_for_selector(f'[data-testid="experiment-detail"][data-experiment="{eid}"]')
        assert page.locator('[data-testid="experiment-detail"]').get_attribute("data-kind") == (
            "LAYOUT_CANDIDATE"
        )
        page.select_option('[data-testid="experiment-run-select"]', run3)
        assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
        # … and the run registered in B holds back nothing in A
        page.wait_for_selector('[data-testid="experiment-start-run"]:enabled')
        assert page.locator('[data-testid="experiment-start-run"]').inner_text() == "RUN AGAIN"
        other_runs = _api_call(stack, "GET", f"/experiments/{other_id}")[1]["runs"]
        assert [r["runId"] for r in other_runs] == [other_run.value.json()["runId"]]
        final = _api_call(stack, "GET", f"/experiments/{eid}/runs/{run3}")[1]
        assert final["parentRunId"] == run2
        assert [c["outcome"] for c in final["cases"]] == [c["outcome"] for c in cases], (
            "a retry on the kept inputs is another answer"
        )
        # an ended run is not asked for again
        asked = held.passed
        page.wait_for_timeout(4000)
        assert held.passed == asked
        assert errors == [], errors
        assert guard.problems() == []
    finally:
        context.close()

    # -- the mine, its catalogue and its selection are what they were ------------ #
    assert _tree(experiment_mine["dir"]) == before, "a design experiment changed the mine"
    assert _api_call(stack, "GET", f"/scenarios/{sid}/design/layout-v2")[1] == catalogue_before
    work = data_dir / "experiments-work"
    assert not work.exists() or list(work.iterdir()) == []
    runs = _api_call(stack, "GET", f"/experiments/{eid}")[1]["runs"]
    assert [r["status"] for r in runs] == ["SUCCEEDED", "CANCELLED", "SUCCEEDED"]


def test_d05_d06_experiments_in_the_production_bundle_korean_narrow_keyboard_and_switched_off(
    chromium: Any,
    stack: dict[str, Any],
    production: dict[str, Any],
    experiment_mine: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Directive §8 D05 / D06 on the production bundle, with every other
    origin blocked. The workspace is its own chunk: not loaded with the page,
    asked for when the tab is first opened, and with nothing behind it but
    what the page loads anyway. It starts in Korean (the bundle's default) with the glossary's
    words. A hundred cases are listed in the experiment order and one is
    chosen with the keyboard; the detail drawer of a narrow panel returns the
    keyboard to the row it was opened from; at 1440 × 900 and 1280 × 720 and
    with the side panels closed the layout follows the workspace's own width
    and the page never scrolls sideways; a long identifier is copied whole.
    A design run goes on while the person looks at another tab and at the 4D
    view, and is found ended on return. With design experiments switched off
    in a server, what is kept is read, a new design is refused with the
    reason, and a factor experiment is defined and run as ever."""
    sid, name = experiment_mine["sid"], experiment_mine["name"]
    chunk = production["chunks"]["experiments"]
    listing = _api_call(stack, "GET", f"/scenarios/{sid}/experiments/design-candidates")[1]
    eligible = [c["candidateId"] for c in listing["candidates"] if c["eligible"]]
    # a hundred cases, through the API (the screen is asked to LIST them)
    status, hundred = _api_call(
        stack,
        "POST",
        f"/scenarios/{sid}/experiments",
        {
            "kind": "WHAT_IF",
            "expectedScenarioRevision": listing["scenarioRevision"],
            "name": "A hundred cases",
            "cases": [{"label": "BASE", "factors": {}}]
            + [{"factors": {"developmentCost": 1 + n / 1000}} for n in range(1, 100)],
        },
    )
    assert status == 201, hundred
    hundred_id = hundred["experimentId"]
    status, registered = _api_call(stack, "POST", f"/experiments/{hundred_id}/runs", {})
    assert status == 202, registered
    big = _wait_api_run(stack, hundred_id, registered["runId"])
    assert big["status"] == "SUCCEEDED" and big["counts"]["available"] == 100
    status, design = _api_call(
        stack,
        "POST",
        f"/scenarios/{sid}/experiments",
        {
            "kind": "LAYOUT_CANDIDATE",
            "expectedScenarioRevision": listing["scenarioRevision"],
            "expectedLayoutRevision": listing["layoutRevision"],
            "name": "Followed from another tab",
            "candidateIds": eligible[:2],
            "baselineCandidateId": eligible[0],
        },
    )
    assert status == 201, design
    design_id = design["experimentId"]

    # -- Korean by default, the chunk asked for on demand, nothing external ------ #
    with _session(chromium, production, locale=None) as (page, errors, guard):
        page.context.grant_permissions(["clipboard-read", "clipboard-write"])
        # wide enough for the history to be a column (it is a drawer below 1120 px)
        page.set_viewport_size({"width": 1900, "height": 1100})
        loaded: list[str] = []
        page.on("request", lambda r: loaded.append(r.url) if r.url.endswith(".js") else None)
        runs_asked: list[str] = []
        page.on(
            "request",
            lambda r: (
                runs_asked.append(r.url)
                if r.method == "GET" and re.search(r"/experiments/[0-9a-f]+/runs/[0-9a-f]+$", r.url)
                else None
            ),
        )
        page.goto(production["web"])
        page.wait_for_selector('[data-testid="flow-graph"]', timeout=60_000)
        assert page.locator("html").get_attribute("lang") == "ko"
        page.click("header button[aria-haspopup]")
        page.click('[role="menu"] [role="menuitem"]:has-text("열기")')
        page.locator('[role="menu"] ul [role="menuitem"]', has_text=name).first.click()
        _wait_glyph(page, "SCHEDULE", "DONE")
        assert not any(chunk in url for url in loaded), "the experiment chunk came with the page"
        assert not any(production["chunks"]["charts"] in url for url in loaded), (
            "the charting library came with the page"
        )
        page.click('[data-testid="ribbon-tabs"] [data-step="ANALYSIS"]')
        tool = page.locator('[data-tool="analysis-EXPERIMENTS"]')
        assert tool.inner_text().strip() == "실험"
        tool.click()
        page.wait_for_selector(f'{EXPERIMENTS}[data-active="true"]', timeout=60_000)
        assert any(chunk in url for url in loaded)
        # the tab lives in the Analysis workspace, whose own chunk (and the
        # charting chunk it has always imported) is what opening Analysis
        # loads; the experiment chunk itself has nothing behind it but the
        # page (the ``production`` fixture reads that from the build), and
        # nothing of the walkthrough is touched
        assert not any(production["chunks"]["walk"] in url for url in loaded)
        page.click(f'[data-testid="experiment-history-item"][data-experiment="{hundred_id}"]')
        assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
        workspace = page.locator(EXPERIMENTS).inner_text()
        for korean in (
            "실험",
            "새 실험",
            "기준",
            "배율 실험",
            "완료",
            "계획 NPV",
            "광산 수명",
            "실험 순서",
        ):
            assert korean in workspace, korean
        assert "달리기" not in workspace, "the Walk key was used for an experiment's run"
        irr = big["cases"][0]["outcome"]["planningIrr"]
        if irr["status"] == "NOT_DEFINED":
            assert f"미정의 · {irr['reason']}" in workspace
        page.click('[data-testid="locale-switch"] [data-locale="en"]')
        assert page.locator("html").get_attribute("lang") == "en"

        # -- a hundred rows, in the experiment order; one chosen with the keyboard -- #
        # (the language switch draws the application again; the open experiment is found again)
        page.wait_for_selector(f'[data-testid="experiment-detail"][data-experiment="{hundred_id}"]')
        page.wait_for_selector('[data-testid="experiment-row"][data-ordinal="100"]')
        rows = _experiment_rows(page)
        assert [r["ordinal"] for r in rows] == [str(n) for n in range(1, 101)]
        assert [r["ordinal"] for r in rows if r["baseline"] == "true"] == ["1"]
        assert page.locator('[data-testid="experiment-heat-cell"]').count() == 0
        assert page.locator('[data-testid="experiment-scatter-point"]').count() == 100
        last = page.locator('[data-testid="experiment-row"][data-ordinal="100"] button')
        last.scroll_into_view_if_needed()
        last.focus()
        started = time.monotonic()
        page.keyboard.press("Enter")
        page.wait_for_selector(
            '[data-testid="experiment-row"][data-ordinal="100"][data-selected="true"]'
        )
        assert time.monotonic() - started < 2.0, "selecting one of a hundred rows took too long"
        assert (
            page.locator('[data-testid="experiment-selected-detail"]').get_attribute("data-case")
            == big["cases"][99]["caseId"]
        )
        page.fill('[data-testid="experiment-search"]', "no such case")
        assert "0 of 100 listed" in (
            page.locator('[data-testid="experiment-listed-count"]').text_content() or ""
        )
        page.click('[data-testid="experiment-goto-baseline"]')
        assert "100 of 100 listed" in (
            page.locator('[data-testid="experiment-listed-count"]').text_content() or ""
        )
        assert (
            page.locator(
                '[data-testid="experiment-row"][data-ordinal="1"][data-selected="true"]'
            ).count()
            == 1
        )
        # a long identifier is shown whole and copied whole
        page.locator('[data-testid="experiment-record"] summary').click()
        page.locator(
            '[data-testid="experiment-record"] button[aria-label="Copy Kept inputs ID"]'
        ).click()
        assert page.evaluate("navigator.clipboard.readText()") == hundred["snapshot"]["contentId"]

        # -- the layout follows the workspace's own width; the page never scrolls sideways -- #
        def measured() -> tuple[str, int, bool]:
            page.wait_for_timeout(350)
            width = int(page.locator(EXPERIMENTS).evaluate("e => e.getBoundingClientRect().width"))
            sideways = bool(
                page.evaluate(
                    "document.documentElement.scrollWidth > document.documentElement.clientWidth"
                )
            )
            return str(page.locator(EXPERIMENTS).get_attribute("data-layout")), width, sideways

        seen_layouts: dict[str, int] = {}
        for size in ((1900, 1100), (1650, 1000), (1440, 900), (1280, 720)):
            page.set_viewport_size({"width": size[0], "height": size[1]})
            layout, width, sideways = measured()
            assert not sideways, f"the page scrolls sideways at {size}"
            content = width - 32  # the workspace's own padding
            assert layout == (
                "WIDE" if content >= 1120 else "MEDIUM" if content >= 800 else "NARROW"
            )
            seen_layouts[layout] = width
        assert set(seen_layouts) == {"WIDE", "MEDIUM", "NARROW"}, seen_layouts
        # narrow: the history is a drawer, the detail is a drawer; Escape returns the keyboard
        assert page.locator(EXPERIMENTS).get_attribute("data-layout") == "NARROW"
        page.click('[data-testid="experiments-history-open"]')
        drawer = page.locator('[data-testid="experiments-history-drawer"]')
        drawer.wait_for()
        box = drawer.bounding_box()
        assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= 1280
        assert drawer.locator('[data-testid="experiment-history-item"]').count() >= 2
        page.click('[data-testid="experiments-history-close"]')
        drawer.wait_for(state="detached")
        # … and with the keyboard alone: the drawer takes the keyboard when it
        # opens, Escape closes it at once and the keyboard is back on its opener
        history_opener = page.locator('[data-testid="experiments-history-open"]')
        history_opener.focus()
        page.keyboard.press("Enter")
        drawer.wait_for()
        page.wait_for_function(
            "document.activeElement && document.activeElement.closest("
            "'[data-testid=\"experiments-history-drawer\"]') !== null"
        )
        page.keyboard.press("Escape")
        drawer.wait_for(state="detached")
        page.wait_for_function(
            "document.activeElement && document.activeElement.getAttribute('data-testid')"
            " === 'experiments-history-open'"
        )
        # closed and opened again in ONE turn of the page: whatever closing a
        # drawer leaves to be done, it is done WITH the close — nothing arrives
        # afterwards and takes the keyboard out of the drawer that is open now
        # (a focus returned by a timer did; under load the first full gate run
        # of this very test failed on it)
        history_opener.click()
        drawer.wait_for()
        page.evaluate(
            """() => {
                document.querySelector('[data-testid="experiments-history-close"]').click()
                document.querySelector('[data-testid="experiments-history-open"]').click()
            }"""
        )
        drawer.wait_for()
        page.wait_for_timeout(400)  # every timer a close could have set has fired by now
        assert page.evaluate(
            "document.activeElement !== null && document.activeElement.closest("
            "'[data-testid=\"experiments-history-drawer\"]') !== null"
        ), "the keyboard was taken out of a drawer that had just been opened"
        page.keyboard.press("Escape")
        drawer.wait_for(state="detached")
        page.wait_for_function(
            "document.activeElement && document.activeElement.getAttribute('data-testid')"
            " === 'experiments-history-open'"
        )
        row = page.locator('[data-testid="experiment-row"][data-ordinal="3"] button')
        row.scroll_into_view_if_needed()
        row.focus()
        page.keyboard.press("Enter")
        opener = page.locator('[data-testid="experiment-detail-open"]')
        opener.scroll_into_view_if_needed()
        opener.focus()
        page.keyboard.press("Enter")
        detail_drawer = page.locator('[data-testid="experiment-detail-drawer"]')
        detail_drawer.wait_for()
        box = detail_drawer.bounding_box()
        assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= 1280
        assert big["cases"][2]["caseId"] in detail_drawer.inner_text()
        # the keyboard is IN the drawer the moment it opens: Escape closes it
        # without a walk through the plot and the hundred rows under it
        page.wait_for_function(
            "document.activeElement && document.activeElement.closest("
            "'[data-testid=\"experiment-detail-drawer\"]') !== null"
        )
        page.keyboard.press("Escape")
        detail_drawer.wait_for(state="detached")
        page.wait_for_function(
            "document.activeElement && document.activeElement.closest("
            '\'[data-testid="experiment-row"][data-ordinal="3"]\') !== null'
        )
        page.set_viewport_size({"width": 1900, "height": 1100})

        # -- D06: a design run goes on while the person is elsewhere ----------------- #
        page.click(f'[data-testid="experiment-history-item"][data-experiment="{design_id}"]')
        page.wait_for_selector('[data-testid="experiment-no-run"]')
        with page.expect_response(
            lambda r: (
                r.url.endswith(f"/experiments/{design_id}/runs") and r.request.method == "POST"
            )
        ) as answered:
            page.click('[data-testid="experiment-start-run"]')
        followed = str(answered.value.json()["runId"])
        _wait_run(page, "QUEUED", "RUNNING", *TERMINAL_RUNS)
        page.locator('[data-testid="analysis-center"] [role="tab"]', has_text="Overview").click()
        page.wait_for_selector('[data-testid="analysis-kpis"]', timeout=JOB_TIMEOUT_MS)
        assert page.locator(EXPERIMENTS).is_hidden()
        asked_away = len(runs_asked)
        page.wait_for_timeout(2500)
        assert len(runs_asked) == asked_away, "a run was asked for while its screen was not shown"
        page.locator('[data-testid="analysis-center"] [role="tab"]', has_text="Layouts").click()
        page.wait_for_selector(
            '[data-testid="layout-comparison-table"], [data-testid="layout-comparison-disclaimer"]',
            timeout=JOB_TIMEOUT_MS,
        )
        page.click('[data-testid="ribbon-tabs"] [data-step="VIEW"]')
        page.click('[data-tool="view-4D"]')
        assert _pressed_view(page) == "4D"
        page.click('[data-tool="view-3D"]')
        _assert_shell_alive_with_mine(page, "after 4D during a design run")
        _wait_api_run(stack, design_id, followed)
        _open_experiments(page)
        page.wait_for_selector(f'[data-testid="experiment-detail"][data-experiment="{design_id}"]')
        assert _wait_run(page, *TERMINAL_RUNS, timeout=30_000) == "SUCCEEDED"
        assert page.locator('[data-testid="experiment-scatter-point"]').count() == 2
        assert errors == [], errors
        assert guard.problems() == []

    # -- design experiments switched off in a server ------------------------------- #
    off_dir = tmp_path / "data-off"
    shutil.copytree(stack["data_dir"], off_dir, copy_function=shutil.copy2)
    off_port = _free_port()
    off_api = f"http://127.0.0.1:{off_port}"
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
                str(off_port),
                "--log-level",
                "warning",
            ],
            env={
                **os.environ,
                "MINEGEN_DATA_DIR": str(off_dir),
                "MINEGEN_CORS_ORIGINS": json.dumps([production["web"]]),
                "MINEGEN_DEMOS_AUTOBAKE": "0",
                "MINEGEN_EXPERIMENTS_DESIGN_ENABLED": "0",
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        _wait_http(f"{off_api}/api/v1/health", 60)
        off = {"api": off_api}
        with _session(chromium, production) as (page, errors, guard):
            page.set_viewport_size({"width": 1900, "height": 1100})
            # the same bundle, answered by the server that has the switch off
            page.route(
                f"{production['api']}/**",
                lambda route: route.continue_(
                    url=route.request.url.replace(production["api"], off_api)
                ),
            )
            _open_saved(page, production["web"], name, "SCHEDULE", "DONE")
            _open_experiments(page)
            page.click(f'[data-testid="experiment-history-item"][data-experiment="{design_id}"]')
            assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
            # what is kept is read and can be saved; it is not run again, and says why
            assert page.locator('[data-testid="experiment-scatter-point"]').count() == 2
            assert not page.locator('[data-testid="experiment-export-csv"]').is_disabled()
            refusal = page.locator('[data-testid="experiment-notice-newruns"]').inner_text()
            assert "Design experiments are switched off in this server." in refusal
            assert "EXPERIMENT_DESIGN_DISABLED" in refusal
            assert page.locator('[data-testid="experiment-start-run"]').is_disabled()
            # a new design is not offered; a factor experiment is defined and run as ever
            page.click('[data-testid="experiment-new"]')
            page.click('[data-testid="experiment-wizard-next"]')
            blocked = page.locator('[data-testid="experiment-kind-blocked"]')
            blocked.wait_for()
            assert "Design experiments are switched off in this server." in blocked.inner_text()
            assert page.locator('[data-testid="experiment-kind-LAYOUT_CANDIDATE"]').is_disabled()
            page.check('[data-testid="experiment-kind-WHAT_IF"]')
            page.click('[data-testid="experiment-wizard-next"]')
            page.click('[data-testid="experiment-preset-BASE_D120"]')
            page.click('[data-testid="experiment-wizard-next"]')
            page.click('[data-testid="experiment-freeze"]')
            page.wait_for_selector('[data-testid="experiment-no-run"]')
            page.click('[data-testid="experiment-start-run"]')
            assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
            assert [r["ordinal"] for r in _experiment_rows(page)] == ["1", "2"]
            assert errors == [], errors
        # the request itself is refused too — the screen is not what keeps it out
        refused, detail = _api_call(
            off,
            "POST",
            f"/scenarios/{sid}/experiments",
            {
                "kind": "LAYOUT_CANDIDATE",
                "expectedScenarioRevision": listing["scenarioRevision"],
                "expectedLayoutRevision": listing["layoutRevision"],
                "candidateIds": eligible[:2],
                "baselineCandidateId": eligible[0],
            },
        )
        assert refused == 403 and detail["detail"]["code"] == "EXPERIMENT_DESIGN_DISABLED"
        refused, detail = _api_call(off, "POST", f"/experiments/{design_id}/runs", {})
        assert refused == 403 and detail["detail"]["code"] == "EXPERIMENT_DESIGN_DISABLED"


def _assert_shell_alive_with_mine(page: Any, where: str) -> None:
    """The application shell around an open (editable) mine is still mounted."""
    for testid in ("ribbon-band", "controls-column", "results-column", "flow-graph"):
        assert page.locator(f'[data-testid="{testid}"]').count() == 1, f"{testid} gone {where}"


# --------------------------------------------------------------------------- #
# Phase 24E (rule 239) — two objectives over an ended run, in a real browser
# (E07 – E09)
# --------------------------------------------------------------------------- #
OBJECTIVES = '[data-testid="objectives"]'
#: a Korean name: what is saved keeps it as it was written
GRID_NAME = "목적 지표 격자 실험"
OBJECTIVES_COUNTS = '[data-testid="objectives-counts"]'
DAY_NPV = "x=firstProductionDay&y=planningNpv"


def _objectives_bytes(stack: dict[str, Any], eid: str, rid: str, query: str) -> bytes:
    """What the server answers a question with — the bytes, as they are sent."""
    url = f"{stack['api']}/api/v1/experiments/{eid}/runs/{rid}/objectives?{query}"
    with urllib.request.urlopen(url, timeout=60) as res:
        body: bytes = res.read()
    return body


def _objectives_rows(page: Any) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = page.eval_on_selector_all(
        '[data-testid="objectives-row"]', "els => els.map(e => ({...e.dataset}))"
    )
    return rows


def _objectives_counts(page: Any) -> dict[str, str]:
    counts: dict[str, str] = page.eval_on_selector_all(
        '[data-testid="objectives-count"]',
        "els => Object.fromEntries(els.map(e => [e.dataset.count, "
        "e.querySelector('.readout').textContent]))",
    )
    return counts


def _marks_of(answer: dict[str, Any]) -> list[tuple[str, str]]:
    """(case, state) for every row of an answer, as the page names a state."""

    def mark(row: dict[str, Any]) -> str:
        if row["eligibility"] != "ELIGIBLE":
            return str(row["eligibility"])
        return str(row["dominance"]) if answer["state"] == "READY" else "UNJUDGED"

    return [(row["caseId"], mark(row)) for row in answer["rows"]]


def _assert_objectives_show(
    page: Any, answer: dict[str, Any], run_id: str, not_judged: str = "Not judged"
) -> None:
    """The page shows THIS answer: its run, its counts and the state of every
    row — nothing of another question or another run. ``not_judged`` is what
    the page writes where nothing is judged, in the language it is in."""
    page.wait_for_selector(f'{OBJECTIVES}[data-run="{run_id}"] {OBJECTIVES_COUNTS}')
    coverage = answer["coverage"]
    wanted = {
        "total": str(coverage["total"]),
        "unavailable": str(coverage["unavailable"]),
        "outside": str(coverage["outside"]),
        "eligible": str(coverage["eligible"]),
        "nonDominated": (
            not_judged if coverage["nonDominated"] is None else str(coverage["nonDominated"])
        ),
    }
    page.wait_for_function(
        """wanted => {
            const cards = [...document.querySelectorAll('[data-testid="objectives-count"]')]
            return cards.length === 5 && cards.every(
                c => c.querySelector('.readout').textContent === wanted[c.dataset.count])
        }""",
        arg=wanted,
    )
    assert [(r["case"], r["mark"]) for r in _objectives_rows(page)] == _marks_of(answer)


def _dominators_from_export(cases: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Who dominates whom over first production day (earlier is better) and
    planning NPV (larger is better), from the cases of a run's EXPORT — read
    by another parser and decided by other code than the application's."""
    points = [
        (c["caseId"], c["outcome"]["firstProductionDay"], c["outcome"]["planningNpv"])
        for c in cases
    ]
    return {
        mine: [
            other
            for other, other_day, other_npv in points
            if other != mine
            and other_day <= day
            and other_npv >= npv
            and (other_day, other_npv) != (day, npv)
        ]
        for mine, day, npv in points
    }


class _HeldObjectives:
    """The questions the page asks, under the test's control: while armed
    they are parked and answered ONE at a time, in the order the test
    chooses — a late answer and an answer that never comes, made on purpose."""

    def __init__(self, page: Any) -> None:
        self.armed = False
        self.fail_next = False
        self.asked: list[str] = []
        self.parked: list[Any] = []
        page.route(re.compile(r"/objectives\?"), self._handle)

    def _handle(self, route: Any) -> None:
        self.asked.append(route.request.url)
        assert route.request.method == "GET", "a question was not a GET"
        if self.fail_next:
            self.fail_next = False
            route.abort()
        elif self.armed:
            self.parked.append(route)
        else:
            route.continue_()

    def wait_parked(self, page: Any, count: int) -> None:
        deadline = time.monotonic() + 60.0
        while len(self.parked) < count:
            assert time.monotonic() < deadline, f"{len(self.parked)} of {count} questions parked"
            page.wait_for_timeout(100)

    def answer(self, page: Any, index: int) -> None:
        self.parked.pop(index).continue_()
        page.wait_for_timeout(700)


def test_e07_e08_the_objectives_of_an_ended_run_in_a_browser_selected_saved_and_never_stale(
    chromium: Any, stack: dict[str, Any], experiment_mine: dict[str, Any], tmp_path: Path
) -> None:
    """Directive §8 E07 / E08, in a real browser over the real API. The
    objectives of a run are asked for when the person opens that view and not
    before, with a GET and nothing else. What the page shows is the server's
    answer: the counts, the state of every row, the cases that dominate a
    row — also the ones a filter hides — and the two stored numbers of a pair.
    A point, a row and the detail are one case; every case drawn at the same
    place is reached with the keyboard. A question is applied explicitly: a
    bound that is no number is refused where it is typed, a changed form is
    said and cannot be saved. Answers that arrive late — for an earlier bound
    or for another run — are never shown in place of the newest question, an
    answer that does not come leaves no earlier one in its place, and an
    ended run is not asked about again and again. The saved analysis is the
    server's own bytes; it and the run's CSV and JSON export say the same raw
    values. The mine and the experiment store are untouched by all of it."""
    sid, name = experiment_mine["sid"], experiment_mine["name"]
    data_dir: Path = stack["data_dir"]
    revision = _api_call(stack, "GET", f"/scenarios/{sid}/analysis")[1]["sources"][
        "scenarioRevision"
    ]
    head = {"kind": "WHAT_IF", "expectedScenarioRevision": revision}

    def ended(body: dict[str, Any], runs: int = 1) -> tuple[str, list[str]]:
        status, experiment = _api_call(stack, "POST", f"/scenarios/{sid}/experiments", body)
        assert status == 201, experiment
        made = []
        for _ in range(runs):
            status, run = _api_call(
                stack, "POST", f"/experiments/{experiment['experimentId']}/runs", {}
            )
            assert status == 202, run
            done = _wait_api_run(stack, experiment["experimentId"], run["runId"])
            assert done["status"] == "SUCCEEDED", done["status"]
            made.append(str(run["runId"]))
        return str(experiment["experimentId"]), made

    grid_id, (run_a, run_b) = ended(
        {
            **head,
            "name": GRID_NAME,
            "axes": [
                {"key": "developmentRate", "values": [0.8, 1.0, 1.2]},
                {"key": "miningRate", "values": [0.8, 1.0, 1.2]},
            ],
        },
        runs=2,
    )
    # six cases that differ in a cost only: one day and one mine life for all
    same_id, (same_run,) = ended(
        {
            **head,
            "name": "Objectives same place",
            "cases": [{"label": "BASE", "factors": {}}]
            + [{"factors": {"developmentCost": 1 + n / 10}} for n in range(1, 6)],
        }
    )
    answer = json.loads(_objectives_bytes(stack, grid_id, run_a, DAY_NPV))
    assert answer["state"] == "READY" and answer["coverage"]["eligible"] == 9
    dominated = next(r for r in answer["rows"] if r["dominatedByCaseIds"])
    front = answer["frontCaseIds"]
    mine_before = _tree(experiment_mine["dir"])
    store_before = _tree(data_dir / "experiments")

    context = chromium.new_context(viewport={"width": 1900, "height": 1100}, accept_downloads=True)
    guard = _ExternalGuard(context, (stack["web"], stack["api"]))
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    seen = _experiment_requests(page)
    held = _HeldObjectives(page)
    try:
        _open_saved(page, stack["web"], name, "SCHEDULE", "DONE")
        _open_experiments(page)
        page.click(f'[data-testid="experiment-history-item"][data-experiment="{grid_id}"]')
        assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
        page.select_option('[data-testid="experiment-run-select"]', run_a)
        page.wait_for_selector('[data-testid="experiment-heat-cell"]')
        # -- opened by the person, and not before -------------------------------- #
        switch = page.locator('[data-testid="experiment-view-switch"]')
        assert switch.get_attribute("data-view") == "RESULTS"
        page.wait_for_timeout(SETTLE_MS)
        assert held.asked == [], "the objectives were asked for before the view was opened"
        posts = len([r for r in seen if r.method == "POST"])
        page.click('[data-testid="experiment-view-objectives"]')
        _assert_objectives_show(page, answer, run_a)
        assert switch.get_attribute("data-view") == "OBJECTIVES"
        # the axes are always sent; a condition that is not set is not sent
        assert [url.split("/api/v1")[1] for url in held.asked] == [
            f"/experiments/{grid_id}/runs/{run_a}/objectives?{DAY_NPV}"
        ]
        assert page.locator(OBJECTIVES).get_attribute("data-state") == "READY"
        assert page.locator('[data-testid="objectives-currency"]').inner_text() == "USD"
        # what the run had before is still there, beside the new view
        for testid in ("experiment-export-csv", "experiment-export-json", "experiment-run-select"):
            assert page.locator(f'[data-testid="{testid}"]').is_enabled(), testid
        # an ended run is not asked about again and again
        page.wait_for_timeout(3 * SETTLE_MS)
        assert len(held.asked) == 1

        # -- E07: a point, a row and the detail are ONE case ---------------------- #
        points = page.locator('[data-testid="objectives-point"]')
        assert points.count() == 9
        assert page.locator('[data-testid="objectives-point-baseline"]').count() == 1
        target = dominated["caseId"]
        page.locator(f'[data-testid="objectives-point"][data-case="{target}"]').click()
        page.wait_for_selector(f'[data-testid="objectives-row"][data-case="{target}"]'
                               '[data-selected="true"]')  # fmt: skip
        detail = page.locator('[data-testid="objectives-selected"]')
        assert detail.get_attribute("data-case") == target
        # the baseline is the run's: selecting a case never moves it
        baseline_rows = [r["case"] for r in _objectives_rows(page) if r["baseline"] == "true"]
        assert baseline_rows == [answer["source"]["baselineCaseId"]]
        # the stored numbers, as they are stored, beside the rounded ones
        stored = page.locator('[data-testid="objectives-selected-values"]').inner_text()
        assert repr(dominated["values"]["planningNpv"]) in stored
        assert repr(dominated["values"]["firstProductionDay"]) in stored
        # with the keyboard: a point is a button
        other = front[0]
        page.locator(f'[data-testid="objectives-point"][data-case="{other}"]').focus()
        page.keyboard.press("Enter")
        page.wait_for_selector(f'[data-testid="objectives-row"][data-case="{other}"]'
                               '[data-selected="true"]')  # fmt: skip
        assert page.locator('[data-testid="objectives-selected-dominators"]').count() == 0
        # a row selects the point
        page.locator(
            f'[data-testid="objectives-row"][data-case="{target}"] '
            '[data-testid="objectives-row-select"]'
        ).click()
        assert (
            page.locator(f'[data-testid="objectives-point"][data-case="{target}"]').get_attribute(
                "data-selected"
            )
            == "true"
        )

        # -- every case that dominates, also behind a filter; the pair ------------ #
        listed = [
            b.get_attribute("data-case")
            for b in page.locator('[data-testid="objectives-dominator"]').all()
        ]
        assert listed == dominated["dominatedByCaseIds"]
        page.select_option('[data-testid="objectives-filter"]', "DOMINATED")
        hidden = [c for c in dominated["dominatedByCaseIds"] if c in front]
        assert hidden, "this mine's grid has no dominated case under a non-dominated one"
        rows_now = {r["case"] for r in _objectives_rows(page)}
        assert not rows_now & set(front) and target in rows_now
        # the counts are the answer's — a filter lists rows, it judges nothing
        assert _objectives_counts(page)["nonDominated"] == str(len(front))
        dominator = page.locator(f'[data-testid="objectives-dominator"][data-case="{hidden[0]}"]')
        dominator.focus()
        page.keyboard.press("Enter")
        pair = page.locator('[data-testid="objectives-pair"]')
        pair.wait_for()
        assert pair.get_attribute("data-other") == hidden[0]
        page.wait_for_function(
            "document.activeElement && document.activeElement.getAttribute('data-testid')"
            " === 'objectives-pair'"
        )
        by_id = {r["caseId"]: r for r in answer["rows"]}
        pair_text = pair.inner_text()
        for case_id in (target, hidden[0]):
            assert repr(by_id[case_id]["values"]["planningNpv"]) in pair_text
        lines = page.eval_on_selector_all(
            '[data-testid="objectives-pair-line"]',
            "els => els.map(e => [e.dataset.metric, e.dataset.same])",
        )
        assert lines == [
            [key, str(by_id[target]["values"][key] == by_id[hidden[0]]["values"][key]).lower()]
            for key in ("firstProductionDay", "planningNpv")
        ]
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")  # the Close button of the pair
        pair.wait_for(state="detached")
        page.wait_for_function(
            "document.activeElement && document.activeElement.getAttribute('data-testid')"
            " === 'objectives-dominator'"
        )
        # the selected row is hidden by a filter: said, with the way back
        page.select_option('[data-testid="objectives-filter"]', "NON_DOMINATED")
        page.wait_for_selector('[data-testid="objectives-selected-hidden"]')
        assert detail.get_attribute("data-case") == target
        page.click('[data-testid="objectives-show-selected"]')
        page.wait_for_selector('[data-testid="objectives-selected-hidden"]', state="detached")
        assert len(_objectives_rows(page)) == 9
        assert len(held.asked) == 1, "looking at an answer asked the server again"

        # -- a question is applied explicitly ------------------------------------- #
        save = page.locator('[data-testid="objectives-save"]')
        apply = page.locator('[data-testid="objectives-apply"]')
        assert save.is_enabled() and apply.is_disabled()
        bound = page.locator('[data-testid="objectives-maxFirstProductionDay"]')
        bound.fill("soon")
        assert (
            "is not a number"
            in page.locator('[data-testid="objectives-bound-problem"]').inner_text()
        )
        assert apply.is_disabled() and save.is_disabled()
        days = sorted(r["values"]["firstProductionDay"] for r in answer["rows"])
        by_day = repr(days[5])  # a bound ON a stored value: that case is kept
        bound.fill(by_day)
        page.wait_for_selector('[data-testid="objectives-dirty"]')
        assert save.is_disabled() and apply.is_enabled()
        assert len(held.asked) == 1, "typing asked the server"
        # what is shown is still the applied answer, and says which
        assert (
            "No condition is set"
            in page.locator('[data-testid="objectives-question"]').inner_text()
        )
        apply.click()
        bounded = json.loads(
            _objectives_bytes(stack, grid_id, run_a, f"{DAY_NPV}&maxFirstProductionDay={by_day}")
        )
        _assert_objectives_show(page, bounded, run_a)
        assert held.asked[-1].endswith(f"{DAY_NPV}&maxFirstProductionDay={by_day}")
        assert bounded["coverage"]["outside"] == sum(1 for d in days if d > days[5]) > 0
        page.wait_for_selector('[data-testid="objectives-dirty"]', state="detached")
        assert save.is_enabled()

        # -- late answers: an earlier bound never over a later one ---------------- #
        held.armed = True
        first, second = repr(days[0]), repr(days[8])
        bound.fill(first)
        apply.click()
        held.wait_parked(page, 1)
        # nothing is shown for a question that has not been answered
        page.wait_for_selector('[data-testid="objectives-pending"]')
        assert page.locator(OBJECTIVES_COUNTS).count() == 0 and save.is_disabled()
        bound.fill(second)
        apply.click()
        held.wait_parked(page, 2)
        held.answer(page, 1)  # the LATER question is answered first
        latest = json.loads(
            _objectives_bytes(stack, grid_id, run_a, f"{DAY_NPV}&maxFirstProductionDay={second}")
        )
        _assert_objectives_show(page, latest, run_a)
        held.answer(page, 0)  # … and the earlier one arrives after it
        _assert_objectives_show(page, latest, run_a)
        assert f"≤ {days[8]} d" in page.locator('[data-testid="objectives-question"]').inner_text()

        # -- another run: its own answer, never the other run's ------------------- #
        page.select_option('[data-testid="experiment-run-select"]', run_b)
        held.wait_parked(page, 1)
        page.select_option('[data-testid="experiment-run-select"]', run_a)
        held.wait_parked(page, 2)
        assert run_b in held.parked[0].request.url and run_a in held.parked[1].request.url
        held.answer(page, 1)
        _assert_objectives_show(page, latest, run_a)
        held.answer(page, 0)  # the answer for run B arrives while run A is open
        _assert_objectives_show(page, latest, run_a)
        assert page.locator(OBJECTIVES).get_attribute("data-run") == run_a
        held.armed = False
        page.select_option('[data-testid="experiment-run-select"]', run_b)
        of_b = json.loads(
            _objectives_bytes(stack, grid_id, run_b, f"{DAY_NPV}&maxFirstProductionDay={second}")
        )
        assert of_b["source"]["runId"] == run_b
        _assert_objectives_show(page, of_b, run_b)

        # -- an answer that does not come leaves no earlier one in its place ------ #
        held.fail_next = True
        page.click('[data-testid="objectives-reset-conditions"]')
        problem = page.locator('[data-testid="objectives-problem"]')
        problem.wait_for()
        assert "The server did not answer this question" in problem.inner_text()
        assert page.locator(OBJECTIVES_COUNTS).count() == 0
        assert page.locator('[data-testid="objectives-table"]').count() == 0
        assert save.is_disabled()
        assert bound.input_value() == ""  # the two conditions were cleared; the axes stay
        page.click('[data-testid="objectives-ask-again"]')
        plain_b = json.loads(_objectives_bytes(stack, grid_id, run_b, DAY_NPV))
        _assert_objectives_show(page, plain_b, run_b)

        # -- E08: the saved analysis is the server's own answer -------------------- #
        with page.expect_download() as saved:
            save.click()
        analysis_path = tmp_path / saved.value.suggested_filename
        saved.value.save_as(analysis_path)
        assert run_b in analysis_path.name and "objectives" in analysis_path.name
        assert analysis_path.suffix == ".json"
        assert analysis_path.read_bytes() == _objectives_bytes(stack, grid_id, run_b, DAY_NPV)
        document = json.loads(analysis_path.read_text(encoding="utf-8"))
        assert document["format"] == "experiment-objectives-v1"
        assert document["source"]["runId"] == run_b and document["x"]["key"] == "firstProductionDay"
        # … and it says what the run's own export says, case for case, raw
        with page.expect_download() as saved_json:
            page.click('[data-testid="experiment-export-json"]')
        export_path = tmp_path / saved_json.value.suggested_filename
        saved_json.value.save_as(export_path)
        export = json.loads(export_path.read_text(encoding="utf-8"))
        with page.expect_download() as saved_csv:
            page.click('[data-testid="experiment-export-csv"]')
        csv_path = tmp_path / saved_csv.value.suggested_filename
        saved_csv.value.save_as(csv_path)
        import csv as csv_module

        table = list(csv_module.DictReader(csv_path.read_text(encoding="utf-8").splitlines()))
        assert len(document["rows"]) == len(export["cases"]) == len(table) == 9
        for row, case, line in zip(document["rows"], export["cases"], table, strict=True):
            assert row["caseId"] == case["caseId"] == line["caseId"]
            for key in ("planningNpv", "firstProductionDay", "mineDurationDays"):
                assert row["values"][key] == case["outcome"][key] == float(line[key]), key
            assert (
                row["values"]["undiscountedNetCashflow"]
                == (case["outcome"]["undiscountedNetCashflow"])
            )
        assert (
            export["units"]["currency"]
            == document["source"]["currencyCode"]
            == table[0]["currencyCode"]
        )
        # who dominates whom, worked out again from the EXPORT alone
        assert document["coverage"]["eligible"] == 9 and document["state"] == "READY"
        by = _dominators_from_export(export["cases"])
        for row in document["rows"]:
            assert row["dominatedByCaseIds"] == by[row["caseId"]], row["caseId"]
        assert document["frontCaseIds"] == [
            c["caseId"] for c in export["cases"] if not by[c["caseId"]]
        ]
        # the Korean name of the experiment is what it was, in both documents
        assert document["source"]["experimentName"] == export["experiment"]["name"] == GRID_NAME
        assert GRID_NAME in analysis_path.read_text(encoding="utf-8")
        assert GRID_NAME in export_path.read_text(encoding="utf-8")
        assert str(data_dir) not in analysis_path.read_text(encoding="utf-8")
        # an answer that judges nothing is an answer: it is saved as one
        page.locator('[data-testid="objectives-minPlanningNpv"]').fill("1e18")
        apply.click()
        page.wait_for_selector(f'{OBJECTIVES}[data-state="INSUFFICIENT"] {OBJECTIVES_COUNTS}')
        assert _objectives_counts(page)["nonDominated"] == "Not judged"
        with page.expect_download() as saved_none:
            save.click()
        none_path = tmp_path / saved_none.value.suggested_filename
        saved_none.value.save_as(none_path)
        nothing = json.loads(none_path.read_text(encoding="utf-8"))
        assert nothing["state"] == "INSUFFICIENT" and nothing["frontCaseIds"] == []
        assert nothing["constraints"]["minPlanningNpv"]["value"] == 1e18
        assert none_path.name != analysis_path.name  # another question, another file

        # -- E07: every case at the same place is reached with the keyboard ------- #
        page.click(f'[data-testid="experiment-history-item"][data-experiment="{same_id}"]')
        assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
        # another experiment opens on its results; its objectives are opened again
        assert page.locator('[data-testid="experiment-view-switch"]').get_attribute(
            "data-view"
        ) == "RESULTS"  # fmt: skip
        page.click('[data-testid="experiment-view-objectives"]')
        page.wait_for_selector(f'{OBJECTIVES}[data-run="{same_run}"] {OBJECTIVES_COUNTS}')
        page.select_option('[data-testid="objectives-y"]', "mineDurationDays")
        apply.click()
        stacked = json.loads(
            _objectives_bytes(stack, same_id, same_run, "x=firstProductionDay&y=mineDurationDays")
        )
        _assert_objectives_show(page, stacked, same_run)
        # the same two values in all six: none dominates another, all are kept
        assert stacked["coverage"]["nonDominated"] == 6
        assert (
            "shorter mine life" in page.locator('[data-testid="objectives-life-note"]').inner_text()
        )
        assert page.locator('[data-testid="objectives-constant"]').count() == 2
        stack_points = page.locator('[data-testid="objectives-point"]')
        assert stack_points.count() == 6
        assert {p.get_attribute("data-stack") for p in stack_points.all()} == {"6"}
        # (U+00D7, the multiplication sign: six cases at this place)
        assert page.locator('[data-testid="objectives-point-stack"]').text_content() == "\u00d76"
        case_ids = [row["caseId"] for row in stacked["rows"]]
        for case_id in case_ids:  # each of the six, with the keyboard
            page.locator(f'[data-testid="objectives-point"][data-case="{case_id}"]').focus()
            page.keyboard.press("Enter")
            page.wait_for_selector(
                f'[data-testid="objectives-row"][data-case="{case_id}"][data-selected="true"]'
            )
        # … and a click on the place goes through them one after another (the
        # click is made AT the place — the mark's own hit area, not the middle of
        # a point with its label — and whichever of the six lies on top takes it)
        place = '[data-testid="objectives-point"][data-selected="true"] '
        place += '[data-testid="objectives-point-hit"]'
        chosen = []
        for _ in case_ids:
            page.locator(place).click(force=True)
            chosen.append(
                page.locator('[data-testid="objectives-selected"]').get_attribute("data-case")
            )
        assert sorted(chosen) == sorted(case_ids)

        # -- another Analysis tab and back: the view is as it was left ------------ #
        asked = len(held.asked)
        page.locator('[data-testid="analysis-center"] [role="tab"]', has_text="Overview").click()
        page.wait_for_selector('[data-testid="analysis-kpis"]', timeout=JOB_TIMEOUT_MS)
        assert page.locator(EXPERIMENTS).is_hidden()
        page.wait_for_timeout(SETTLE_MS)
        assert len(held.asked) == asked, (
            "the objectives were asked for while their screen was hidden"
        )
        page.locator('[data-testid="analysis-center"] [role="tab"]', has_text="Experiments").click()
        _assert_objectives_show(page, stacked, same_run)

        # looking is reading: no POST since the view was opened, nothing written
        assert len([r for r in seen if r.method == "POST"]) == posts
        assert all("/objectives?" not in r.url or r.method == "GET" for r in seen)
        assert errors == [], errors
        assert guard.problems() == []
    finally:
        context.close()
    assert _tree(data_dir / "experiments") == store_before, "asking changed the experiment store"
    assert _tree(experiment_mine["dir"]) == mine_before, "asking changed the mine"
    work = data_dir / "experiments-work"
    assert not work.exists() or list(work.iterdir()) == []


def test_e09_objectives_in_the_production_bundle_korean_narrow_a_hundred_cases_and_back_to_walk(
    chromium: Any,
    stack: dict[str, Any],
    production: dict[str, Any],
    experiment_mine: dict[str, Any],
) -> None:
    """Directive §8 E09 (and the hundred rows of E07) on the production
    bundle, with every other origin blocked. The view starts in Korean (the
    bundle's default) with the glossary's words and never calls a
    non-dominated case the best one; a hundred cases are listed, each a point
    a keyboard reaches, and a case dominated by ninety-nine others lists all
    of them; at 1440 × 900 and 1280 × 720 the page never scrolls sideways.
    After it the other Analysis tabs, the 4D view and a running Walk work as
    they did, and the view is opened again from the experiment."""
    sid, name = experiment_mine["sid"], experiment_mine["name"]
    revision = _api_call(stack, "GET", f"/scenarios/{sid}/analysis")[1]["sources"][
        "scenarioRevision"
    ]
    status, hundred = _api_call(
        stack,
        "POST",
        f"/scenarios/{sid}/experiments",
        {
            "kind": "WHAT_IF",
            "expectedScenarioRevision": revision,
            "name": "A hundred cases, two objectives",
            "cases": [{"label": "BASE", "factors": {}}]
            + [{"factors": {"developmentCost": 1 + n / 1000}} for n in range(1, 100)],
        },
    )
    assert status == 201, hundred
    eid = str(hundred["experimentId"])
    status, registered = _api_call(stack, "POST", f"/experiments/{eid}/runs", {})
    assert status == 202, registered
    rid = str(registered["runId"])
    assert _wait_api_run(stack, eid, rid)["status"] == "SUCCEEDED"
    answer = json.loads(_objectives_bytes(stack, eid, rid, DAY_NPV))
    # one day for all, a larger cost a smaller value: the baseline alone is not dominated
    assert answer["coverage"]["nonDominated"] == 1 and answer["x"]["constant"] is True
    last = answer["rows"][-1]
    assert len(last["dominatedByCaseIds"]) == 99

    with _session(chromium, production, locale=None) as (page, errors, guard):
        page.set_viewport_size({"width": 1900, "height": 1100})
        page.goto(production["web"])
        page.wait_for_selector('[data-testid="flow-graph"]', timeout=60_000)
        assert page.locator("html").get_attribute("lang") == "ko"
        page.click("header button[aria-haspopup]")
        page.click('[role="menu"] [role="menuitem"]:has-text("열기")')
        page.locator('[role="menu"] ul [role="menuitem"]', has_text=name).first.click()
        _wait_glyph(page, "SCHEDULE", "DONE")
        _open_experiments(page)
        page.click(f'[data-testid="experiment-history-item"][data-experiment="{eid}"]')
        assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
        view = page.locator('[data-testid="experiment-view-objectives"]')
        assert view.inner_text().strip() == "목적 지표 비교"
        view.click()
        page.wait_for_selector(f'{OBJECTIVES}[data-run="{rid}"] {OBJECTIVES_COUNTS}')
        # -- the words of the glossary; never "the best" ------------------------- #
        shown = page.locator(OBJECTIVES).inner_text()
        for korean in (
            "목적 지표 비교",
            "분석 JSON 저장",
            "적용",
            "조건 초기화",
            "전체 케이스",
            "자료 부족",
            "조건 제외",
            "적격",
            "비지배",
            "지배됨",
            "작을수록 좋음",
            "클수록 좋음",
            "가정 변화에 따른 결과입니다. 현장에서 달성 가능한 설계인지는 별도 검토가 필요합니다.",
            "선택한 두 지표에서 이 케이스보다 한쪽은 더 좋고 다른 쪽은 적어도 같은 케이스가",
        ):
            assert korean in shown, korean
        for never in ("최적안", "추천", "안전성 검증 완료"):
            assert never not in shown, never
        counts = _objectives_counts(page)
        assert (counts["total"], counts["eligible"], counts["nonDominated"]) == ("100", "100", "1")

        # -- a hundred cases: listed, drawn, each a button ------------------------ #
        assert len(_objectives_rows(page)) == 100
        points = page.locator('[data-testid="objectives-point"]')
        assert points.count() == 100
        assert points.evaluate_all("els => els.every(e => e.tabIndex === 0)")
        last_row = page.locator(f'[data-testid="objectives-row"][data-case="{last["caseId"]}"]')
        last_row.scroll_into_view_if_needed()
        assert last_row.locator('[data-testid="objectives-row-dominator"]').count() == 3
        assert "96" in last_row.locator('[data-testid="objectives-row-more"]').inner_text()
        # with the keyboard alone: choose the row, then every dominator is there
        last_row.locator('[data-testid="objectives-row-select"]').focus()
        page.keyboard.press("Enter")
        dominators = page.locator('[data-testid="objectives-dominator"]')
        assert dominators.count() == 99
        dominators.first.focus()
        page.keyboard.press("Enter")
        pair = page.locator('[data-testid="objectives-pair"]')
        pair.wait_for()
        page.wait_for_function(
            "document.activeElement && document.activeElement.getAttribute('data-testid')"
            " === 'objectives-pair'"
        )
        assert "값이 같음" in pair.inner_text()  # the same day in both
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        pair.wait_for(state="detached")
        page.wait_for_function(
            "document.activeElement && document.activeElement.getAttribute('data-testid')"
            " === 'objectives-dominator'"
        )
        # -- independent review F3: coming back to a view that has a pair open is
        # no opening — the keyboard stays where the person is (it was pulled into
        # the pair, and the page scrolled to it, each time the view was drawn again)
        active_id = "document.activeElement && document.activeElement.getAttribute('data-testid')"
        dominators.first.focus()
        page.keyboard.press("Enter")
        pair.wait_for()
        page.wait_for_function(f"{active_id} === 'objectives-pair'")
        tabs = '[data-testid="analysis-center"] [role="tab"]'
        page.locator(tabs, has_text="개요").click()
        page.wait_for_selector('[data-testid="analysis-kpis"]', timeout=JOB_TIMEOUT_MS)
        page.locator(tabs, has_text="실험").click()
        page.wait_for_selector(f'{OBJECTIVES}[data-run="{rid}"] {OBJECTIVES_COUNTS}')
        pair.wait_for()  # the pair is as it was left …
        page.wait_for_timeout(SETTLE_MS)
        assert page.evaluate(active_id) != "objectives-pair"  # … and took nothing
        assert page.evaluate("document.activeElement.getAttribute('role')") == "tab"
        # -- independent review F5: what opened a pair is filtered away while it is
        # open; closing it leaves the keyboard on something that is still there
        page.click('[data-testid="objectives-pair-close"]')
        pair.wait_for(state="detached")
        last_row.locator('[data-testid="objectives-row-dominator"]').first.focus()
        page.keyboard.press("Enter")
        pair.wait_for()
        page.fill('[data-testid="objectives-search"]', "no such case")
        page.wait_for_selector('[data-testid="objectives-table-empty"]')
        pair.wait_for()  # still open: the selection is the person's
        page.locator('[data-testid="objectives-pair-close"]').focus()
        page.keyboard.press("Enter")
        pair.wait_for(state="detached")
        page.wait_for_function(
            f"['objectives-dominator', 'objectives-show-selected', 'objectives-detail']"
            f".includes({active_id})"
        )
        page.fill('[data-testid="objectives-search"]', "")
        page.wait_for_selector('[data-testid="objectives-row"][data-ordinal="100"]')

        # -- the widths of the directive: the page never scrolls sideways --------- #
        layouts = set()
        for size in ((1900, 1100), (1440, 900), (1280, 720)):
            page.set_viewport_size({"width": size[0], "height": size[1]})
            page.wait_for_timeout(350)
            assert not page.evaluate(
                "document.documentElement.scrollWidth > document.documentElement.clientWidth"
            ), f"the page scrolls sideways at {size}"
            box = page.locator(OBJECTIVES).bounding_box()
            assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= size[0]
            layouts.add(page.locator(EXPERIMENTS).get_attribute("data-layout"))
            plot = page.locator('[data-testid="objectives-plot"]').bounding_box()
            assert plot is not None and plot["width"] <= box["width"]
        assert "NARROW" in layouts and len(layouts) >= 2, layouts
        # narrow: the form, the counts, the plot and the table are all still there
        for testid in (
            "objectives-form",
            "objectives-counts",
            "objectives-plot",
            "objectives-table",
        ):
            assert page.locator(f'[data-testid="{testid}"]').count() == 1, testid
        page.set_viewport_size({"width": 1900, "height": 1100})

        # -- English, and the same answer ------------------------------------------ #
        # (the language switch draws the application again: the open run is found
        # again, and the objectives view — which only ever opens because someone
        # opened it — is opened by the person again and asks again)
        page.click('[data-testid="locale-switch"] [data-locale="en"]')
        assert page.locator("html").get_attribute("lang") == "en"
        page.wait_for_selector(f'[data-testid="experiment-detail"][data-experiment="{eid}"]')
        assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
        assert page.locator('[data-testid="experiment-view-switch"]').get_attribute(
            "data-view"
        ) == "RESULTS"  # fmt: skip
        assert page.locator(OBJECTIVES).count() == 0
        view = page.locator('[data-testid="experiment-view-objectives"]')
        # (the button is drawn in capitals: its text is read, not its drawing)
        assert (view.text_content() or "").strip() == "Objective comparison"
        view.click()
        page.wait_for_selector(f'{OBJECTIVES}[data-run="{rid}"] {OBJECTIVES_COUNTS}')
        english = page.locator(OBJECTIVES).inner_text()
        for word in (
            "Objective comparison",
            "Non-dominated",
            "Dominated",
            "Save the analysis as JSON",
        ):
            # (a button is drawn in capitals: the words are compared, not their drawing)
            assert word.lower() in english.lower(), word
        assert not re.search(r"\b(optimal|optimum|best|recommended|winner)\b", english, re.I)
        assert _objectives_counts(page)["nonDominated"] == "1"

        # -- back to the other Analysis tabs, the 4D view and a running Walk ------ #
        page.locator('[data-testid="analysis-center"] [role="tab"]', has_text="Overview").click()
        page.wait_for_selector('[data-testid="analysis-kpis"]', timeout=JOB_TIMEOUT_MS)
        page.locator('[data-testid="analysis-center"] [role="tab"]', has_text="Layouts").click()
        page.wait_for_selector(
            '[data-testid="layout-comparison-table"], [data-testid="layout-comparison-disclaimer"]',
            timeout=JOB_TIMEOUT_MS,
        )
        page.locator('[data-testid="analysis-center"] [role="tab"]', has_text="Experiments").click()
        page.wait_for_selector(f'{OBJECTIVES}[data-run="{rid}"] {OBJECTIVES_COUNTS}')
        page.click('[data-testid="ribbon-tabs"] [data-step="VIEW"]')
        page.click('[data-tool="view-4D"]')
        assert _pressed_view(page) == "4D"
        page.click('[data-tool="view-3D"]')
        _assert_shell_alive_with_mine(page, "after 4D from the objectives view")
        # a mine that can be walked: the baked demo, opened in the same page
        page.click('header button:has-text("File")')
        page.click('[role="menu"] [role="menuitem"]:has-text("Demos")')
        page.wait_for_selector('[data-testid="demo-list"] button:not([disabled])')
        page.click('[data-testid="demo-list"] button:not([disabled])')
        page.wait_for_selector('[data-testid="demo-badge"]')
        _wait_glyph(page, "SENSORS", "DONE")
        page.click(VIEW.format("WALK"))
        page.wait_for_function(WALK_READOUT_JS, timeout=JOB_TIMEOUT_MS)
        assert _pressed_view(page) == "WALK"
        page.click(VIEW.format("3D"))
        page.wait_for_selector(f"{VIEW.format('3D')}[aria-pressed='true']")
        _assert_shell_alive(page, "after Walk from the objectives view")
        # … and the kept experiment is read again, its objectives opened again
        _open_experiments(page)
        page.click('[data-testid="experiments-scope-all"]')
        page.click(f'[data-testid="experiment-history-item"][data-experiment="{eid}"]')
        assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
        assert page.locator('[data-testid="experiment-view-switch"]').get_attribute(
            "data-view"
        ) == "RESULTS"  # fmt: skip
        page.click('[data-testid="experiment-view-objectives"]')
        page.wait_for_selector(f'{OBJECTIVES}[data-run="{rid}"] {OBJECTIVES_COUNTS}')
        assert _objectives_counts(page)["total"] == "100"

        # -- independent review F2: the view is open because someone opened it, on a
        # run that has ended. Another run started with the view open closes it, and
        # when that run ends nothing opens — and nothing is asked — by itself
        asked: list[str] = []
        page.on("request", lambda r: asked.append(r.url) if "/objectives?" in r.url else None)
        page.click('[data-testid="experiment-start-run"]')
        switch = page.locator('[data-testid="experiment-view-switch"]')
        page.wait_for_function(
            """rid => {
                const view = document.querySelector('[data-testid="objectives"]')
                const run = document.querySelector('[data-testid="experiment-run-select"]')
                return view === null && run !== null && run.value !== rid
            }""",
            arg=rid,
        )
        assert switch.get_attribute("data-view") == "RESULTS"
        assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
        page.wait_for_timeout(2 * SETTLE_MS)
        assert switch.get_attribute("data-view") == "RESULTS"
        assert page.locator(OBJECTIVES).count() == 0 and asked == [], asked
        # … until the person opens it, on the run that is open now
        page.click('[data-testid="experiment-view-objectives"]')
        page.wait_for_selector(f"{OBJECTIVES} {OBJECTIVES_COUNTS}")
        again = page.locator(OBJECTIVES).get_attribute("data-run")
        assert again not in (None, rid) and len(asked) == 1 and f"/runs/{again}/" in asked[0]
        assert errors == [], errors
        assert guard.problems() == []


#: a mine whose planning economics were never configured (a Korean name)
BARE_MINE = "경제성 가정이 없는 광산"
DAY_LIFE = "x=firstProductionDay&y=mineDurationDays"


def test_review_71_a_bound_as_it_is_typed_and_a_mine_without_assumptions_in_a_browser(
    chromium: Any,
    stack: dict[str, Any],
    production: dict[str, Any],
    experiment_mine: dict[str, Any],
    tmp_path: Path,
) -> None:
    """The two findings of the independent review of PR #71, in a real
    browser on the production bundle (Korean, as it ships) over the real API.

    71-01 — a bound is judged AS IT IS TYPED. ``-1e-400`` was given the one
    spelling of the number a double makes of it and asked as the condition
    ``0`` (the server refuses the text itself), and ``1e-400`` passed for an
    applied ``0``: the earlier answer could be saved under it. Now such a
    text is a problem where it is typed, for both bounds: neither the button
    nor Enter asks anything, the answer below is said to be the one applied
    before and is not saved — also when ``0`` is what was applied. ``0``
    however it is written, and a bound below zero, are bounds: the request
    and the saved file say so.

    71-02 — a mine WITHOUT economic assumptions, captured and run through
    the real API. A question that names an amount (the default one; a
    planning-NPV bound) is refused with the cause and the way on, in Korean
    and in English, never answered as cases that lack a value; two schedule
    objectives and a bound in days are answered, and say why no amount is
    offered. The run, its results and its exports are as they were, and
    nothing of either mine or of the store changes."""
    data_dir: Path = stack["data_dir"]
    sid, name = experiment_mine["sid"], experiment_mine["name"]

    def ended(of: str, body: dict[str, Any]) -> tuple[str, str]:
        revision = _api_call(stack, "GET", f"/scenarios/{of}/analysis")[1]["sources"][
            "scenarioRevision"
        ]
        status, experiment = _api_call(
            stack,
            "POST",
            f"/scenarios/{of}/experiments",
            {"kind": "WHAT_IF", "expectedScenarioRevision": revision, **body},
        )
        assert status == 201, experiment
        made = str(experiment["experimentId"])
        status, run = _api_call(stack, "POST", f"/experiments/{made}/runs", {})
        assert status == 202, run
        assert _wait_api_run(stack, made, run["runId"])["status"] == "SUCCEEDED"
        return made, str(run["runId"])

    rates = [{"label": "BASE", "factors": {}}] + [
        {"factors": {"developmentRate": rate}} for rate in (0.8, 1.2)
    ]
    eid, rid = ended(sid, {"name": "Bounds as they are typed", "cases": rates})
    base = json.loads(_objectives_bytes(stack, eid, rid, DAY_NPV))
    days = sorted(row["values"]["firstProductionDay"] for row in base["rows"])
    assert len(set(days)) == 3 and base["source"]["currencyCode"] == "USD"
    by_day = repr(days[1])  # the middle one: one case is later

    # the mine of 71-02: everything an experiment reads, and no assumptions
    bare_sid = _planned_mine(stack, BARE_MINE, economics=False)
    bare_dir = data_dir / "scenarios" / bare_sid
    assert not (bare_dir / "economics.json").exists()
    bare_eid, bare_rid = ended(
        bare_sid,
        {
            "name": "가정 없는 광산의 실험",
            "cases": [
                {"label": "BASE", "factors": {}},
                {"factors": {"developmentCost": 1.2}},
                {"factors": {"developmentRate": 1.2}},
            ],
        },
    )
    bare_url = f"/experiments/{bare_eid}/runs/{bare_rid}"
    status, bare_run = _api_call(stack, "GET", bare_url)
    assert status == 200 and bare_run["status"] == "SUCCEEDED"
    for case in bare_run["cases"]:
        assert case["outcome"]["status"] == "AVAILABLE"
        assert case["outcome"]["reason"] == "Planning economics is not configured."
        assert case["outcome"]["planningNpv"] is None
    schedule = json.loads(_objectives_bytes(stack, bare_eid, bare_rid, DAY_LIFE))
    assert schedule["source"]["currencyCode"] is None and schedule["state"] == "READY"
    assert schedule["coverage"]["eligible"] == 3 and schedule["coverage"]["nonDominated"] == 1
    for query, amounts in (
        (DAY_NPV, ["planningNpv"]),
        ("x=undiscountedNetCashflow&y=mineDurationDays", ["undiscountedNetCashflow"]),
        (f"{DAY_LIFE}&minPlanningNpv=0", ["minPlanningNpv"]),
    ):
        status, refusal = _api_call(stack, "GET", f"{bare_url}/objectives?{query}")
        assert status == 409, (query, refusal)
        detail = refusal["detail"]
        assert detail["code"] == "EXPERIMENT_OBJECTIVES_UNAVAILABLE", detail
        assert (detail["reasonCode"], detail["amounts"]) == ("ECONOMICS_NOT_CONFIGURED", amounts)

    mines_before = {of: _tree(data_dir / "scenarios" / of) for of in (sid, bare_sid)}
    store_before = _tree(data_dir / "experiments")
    ko = "판정 보류"

    with _session(chromium, production, locale=None) as (page, errors, guard):
        asked: list[str] = []
        page.on(
            "request",
            lambda r: asked.append(r.url.split("/api/v1")[1]) if "/objectives?" in r.url else None,
        )
        # (wide enough for the history to stand beside the open experiment)
        page.set_viewport_size({"width": 1900, "height": 1100})
        page.goto(production["web"])
        page.wait_for_selector('[data-testid="flow-graph"]', timeout=60_000)
        assert page.locator("html").get_attribute("lang") == "ko"

        def open_mine(named: str, of: str) -> None:
            """Open a saved mine inside the running application. The scene of
            THAT mine has answered and the Analysis workspace of the mine
            before it is gone before anything else is done — the flow graph
            of the earlier mine says DONE as well."""
            page.click("header button[aria-haspopup]")
            page.click('[role="menu"] [role="menuitem"]:has-text("열기")')
            with page.expect_response(
                lambda r: f"/scenarios/{of}/scene" in r.url and r.status == 200,
                timeout=JOB_TIMEOUT_MS,
            ):
                page.locator('[role="menu"] ul [role="menuitem"]', has_text=named).first.click()
            page.wait_for_selector('[data-testid="analysis-center"]', state="detached")
            _wait_glyph(page, "SCHEDULE", "DONE")

        def open_objectives(experiment_id: str) -> None:
            _open_experiments(page)
            page.click(
                f'[data-testid="experiment-history-item"][data-experiment="{experiment_id}"]'
            )
            assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
            page.click('[data-testid="experiment-view-objectives"]')

        save = page.locator('[data-testid="objectives-save"]')
        apply = page.locator('[data-testid="objectives-apply"]')
        day = page.locator('[data-testid="objectives-maxFirstProductionDay"]')
        npv = page.locator('[data-testid="objectives-minPlanningNpv"]')
        problem = page.locator('[data-testid="objectives-bound-problem"]')
        dirty = page.locator('[data-testid="objectives-dirty"]')
        reset = page.locator('[data-testid="objectives-reset-conditions"]')

        def answered(experiment_id: str, run_id: str, query: str) -> dict[str, Any]:
            """The question the page asked LAST is this one, and the page
            shows what the server answers it with."""
            url = f"/experiments/{experiment_id}/runs/{run_id}/objectives?{query}"
            answer: dict[str, Any] = json.loads(
                _objectives_bytes(stack, experiment_id, run_id, query)
            )
            _assert_objectives_show(page, answer, run_id, not_judged=ko)
            assert asked[-1] == url, (asked[-1], url)
            return answer

        def a_problem_where_it_is_typed(field: Any, typed: str, shown: dict[str, Any]) -> None:
            """``typed`` is no bound: said beside the field, nothing is asked
            by the button or by Enter, and ``shown`` — the answer applied
            before — stays, is called the earlier one and is not saved."""
            before = len(asked)
            field.fill(typed)
            problem.wait_for()
            said = problem.inner_text()
            assert f'"{typed}"' in said and "너무 작아 여기서는 0과 구분되지 않습니다" in said, said
            assert field.get_attribute("aria-invalid") == "true"
            assert apply.is_disabled() and save.is_disabled(), typed
            field.press("Enter")
            page.wait_for_timeout(SETTLE_MS)
            assert asked[before:] == [], (typed, asked[before:])
            assert "아래는 이전에 적용한 질문의 응답이며" in dirty.inner_text()
            _assert_objectives_show(page, shown, rid, not_judged=ko)
            assert apply.is_disabled() and save.is_disabled(), typed

        def saved_bytes() -> bytes:
            with page.expect_download() as download:
                save.click()
            path = tmp_path / download.value.suggested_filename
            download.value.save_as(path)
            return path.read_bytes()

        # ===== 71-01: a bound is judged as it is typed ============================= #
        open_mine(name, sid)
        open_objectives(eid)
        answered(eid, rid, DAY_NPV)
        day.fill(by_day)
        apply.click()
        bounded = answered(eid, rid, f"{DAY_NPV}&maxFirstProductionDay={by_day}")
        assert (bounded["coverage"]["outside"], bounded["coverage"]["eligible"]) == (1, 2)
        # (the review's steps: day 400 applied, then -1e-400, then 1e-400)
        for typed in ("-1e-400", "1e-400", "-2e-324"):
            a_problem_where_it_is_typed(day, typed, bounded)
        # 0 is a bound — and with 0 APPLIED a text that is not 0 is not "the same question"
        day.fill("0")
        apply.click()
        zero = answered(eid, rid, f"{DAY_NPV}&maxFirstProductionDay=0")
        assert zero["coverage"]["outside"] == 3 and zero["state"] == "INSUFFICIENT"
        assert save.is_enabled()
        for typed in ("1e-400", "-1e-400"):
            a_problem_where_it_is_typed(day, typed, zero)
        # … while 0 written another way IS that question: nothing to apply, nothing
        # asked, and what is saved is the server's answer to the bound 0
        before = len(asked)
        day.fill("-0.0e-400")
        problem.wait_for(state="detached")
        dirty.wait_for(state="detached")
        assert apply.is_disabled() and save.is_enabled()
        file_zero = saved_bytes()
        assert file_zero == _objectives_bytes(stack, eid, rid, f"{DAY_NPV}&maxFirstProductionDay=0")
        assert json.loads(file_zero)["constraints"] == {
            "minPlanningNpv": None,
            "maxFirstProductionDay": {
                "metric": "firstProductionDay",
                "bound": "AT_MOST",
                "value": 0.0,
                "unit": "d",
            },
        }
        assert asked[before:] == []
        # the planning-NPV bound: the same rule, and a bound below zero is a bound
        reset.click()
        _assert_objectives_show(page, base, rid, not_judged=ko)
        for typed in ("1e-400", "-1e-400"):
            a_problem_where_it_is_typed(npv, typed, base)
        npv.fill("-0")
        apply.click()
        answered(eid, rid, f"{DAY_NPV}&minPlanningNpv=0")
        npv.fill("-25.5")
        apply.click()
        below = answered(eid, rid, f"{DAY_NPV}&minPlanningNpv=-25.5")
        file_below = saved_bytes()
        assert file_below == _objectives_bytes(stack, eid, rid, f"{DAY_NPV}&minPlanningNpv=-25.5")
        assert json.loads(file_below)["constraints"]["minPlanningNpv"] == {
            "metric": "planningNpv",
            "bound": "AT_LEAST",
            "value": -25.5,
            "unit": "USD",
        }
        assert below["constraints"] == json.loads(file_below)["constraints"]
        # every question of the page named the run, and none a number it does not hold
        own = f"/experiments/{eid}/runs/{rid}/objectives?"
        assert all(url.startswith(own) for url in asked), asked
        assert not [url for url in asked if "e-400" in url or "e-324" in url], asked
        assert {url[len(own) :] for url in asked} == {
            DAY_NPV,
            f"{DAY_NPV}&maxFirstProductionDay={by_day}",
            f"{DAY_NPV}&maxFirstProductionDay=0",
            f"{DAY_NPV}&minPlanningNpv=0",
            f"{DAY_NPV}&minPlanningNpv=-25.5",
        }

        # ===== 71-02: a mine without economic assumptions ========================== #
        asked.clear()
        open_mine(BARE_MINE, bare_sid)
        open_objectives(bare_eid)
        refused = page.locator('[data-testid="objectives-problem"]')
        refused.wait_for()
        assert asked == [f"{bare_url}/objectives?{DAY_NPV}"]  # the default question
        assert page.locator(OBJECTIVES).get_attribute("data-state") == "REFUSED"
        said = refused.inner_text()
        for korean in (
            "이 실행의 고정 입력에는 계획 경제성 가정이 없어 금액이 저장되지 않았고 "
            "통화도 없습니다.",
            "계획 NPV와 할인 전 순현금흐름은 비교할 수 없고 계획 NPV 하한도 지정할 수 없습니다.",
            "지표를 최초 생산과 광산 수명으로 고르고 계획 NPV 하한을 비운 뒤 적용하십시오.",
            "실행 조회와 내보내기는 그대로 가능합니다.",
            "EXPERIMENT_OBJECTIVES_UNAVAILABLE / ECONOMICS_NOT_CONFIGURED",
        ):
            assert korean in said, korean
        whole = page.locator(OBJECTIVES).inner_text()
        assert "NO_VALUE" not in whole and "값 없음" not in whole
        assert page.locator('[data-testid="objectives-table"]').count() == 0
        assert page.locator(OBJECTIVES_COUNTS).count() == 0 and save.is_disabled()
        assert page.locator('[data-testid="objectives-currency"]').inner_text() == "—"
        # the person chooses two schedule objectives: a question, and it is answered
        page.select_option('[data-testid="objectives-y"]', "mineDurationDays")
        assert dirty.inner_text().strip() == "지표나 조건을 바꿨지만 아직 적용하지 않았습니다."
        apply.click()
        _assert_objectives_show(page, schedule, bare_rid, not_judged=ko)
        assert asked[-1] == f"{bare_url}/objectives?{DAY_LIFE}"
        assert refused.count() == 0 and save.is_enabled()
        note = page.locator('[data-testid="objectives-no-economics"]').inner_text()
        assert "이 실행의 고정 입력에는 계획 경제성 가정이 없습니다." in note
        assert "계획 IRR은 미설정입니다." in note
        assert page.locator('[data-testid="objectives-currency"]').inner_text() == "—"
        # what is saved is the server's answer: no currency, no bound, no amount
        file_schedule = saved_bytes()
        assert file_schedule == _objectives_bytes(stack, bare_eid, bare_rid, DAY_LIFE)
        kept = json.loads(file_schedule)
        assert kept["source"]["currencyCode"] is None
        assert kept["constraints"] == {"minPlanningNpv": None, "maxFirstProductionDay": None}
        assert all(row["values"]["planningNpv"] is None for row in kept["rows"])
        # a planning-NPV bound is an amount too: refused with the cause — and released
        npv.fill("0")
        apply.click()
        refused.wait_for()
        assert asked[-1] == f"{bare_url}/objectives?{DAY_LIFE}&minPlanningNpv=0"
        assert "계획 NPV 하한도 지정할 수 없습니다" in refused.inner_text()
        assert page.locator(OBJECTIVES_COUNTS).count() == 0 and save.is_disabled()
        reset.click()
        _assert_objectives_show(page, schedule, bare_rid, not_judged=ko)
        assert npv.input_value() == "" and refused.count() == 0
        # a bound in days is no amount: answered
        day.fill("0")
        apply.click()
        by_zero = answered(bare_eid, bare_rid, f"{DAY_LIFE}&maxFirstProductionDay=0")
        assert by_zero["coverage"]["outside"] == 3
        reset.click()
        _assert_objectives_show(page, schedule, bare_rid, not_judged=ko)
        # the results of the run are what they were, and it is exported as before
        page.click('[data-testid="experiment-view-results"]')
        page.wait_for_selector('[data-testid="experiment-row"]')
        assert len(_experiment_rows(page)) == 3
        for fmt in ("json", "csv"):
            with urllib.request.urlopen(
                f"{stack['api']}/api/v1{bare_url}/export?format={fmt}", timeout=60
            ) as exported:
                assert exported.status == 200, fmt
        assert _api_call(stack, "GET", bare_url) == (200, bare_run)

        # -- in English: the same cause, and the way on --------------------------- #
        page.click('[data-testid="locale-switch"] [data-locale="en"]')
        assert page.locator("html").get_attribute("lang") == "en"
        page.wait_for_selector(f'[data-testid="experiment-detail"][data-experiment="{bare_eid}"]')
        assert _wait_run(page, *TERMINAL_RUNS) == "SUCCEEDED"
        page.click('[data-testid="experiment-view-objectives"]')
        refused.wait_for()
        english = refused.inner_text()
        for words in (
            "The kept inputs of this run hold no planning economics assumptions, so the run "
            "stores no amount and has no currency",
            "Choose first production and mine duration as the objectives, leave the "
            "planning-NPV bound empty and apply.",
            "The run can still be read and exported.",
        ):
            assert words in english, words
        page.select_option('[data-testid="objectives-y"]', "mineDurationDays")
        apply.click()
        _assert_objectives_show(page, schedule, bare_rid)
        assert (
            "The kept inputs of this run hold no planning economics assumptions: no amount is "
            "stored and there is no currency."
            in page.locator('[data-testid="objectives-no-economics"]').inner_text()
        )
        # every question was a GET of this run
        assert all(url.startswith(f"{bare_url}/objectives?") for url in asked), asked
        assert errors == [], errors
        assert guard.problems() == []
    for of, before_tree in mines_before.items():
        assert _tree(data_dir / "scenarios" / of) == before_tree, f"asking changed mine {of}"
    assert _tree(data_dir / "experiments") == store_before, "asking changed the experiment store"


# --------------------------------------------------------------------------- #
# acceptance A2 — Walk: ready before it shows a place or moves, and the way back
# --------------------------------------------------------------------------- #

WALK_HUD = '[data-testid="walk-hud"]'
WALK_IS_READY = f'{WALK_HUD}[data-walk-ready="true"]'
WALK_NOT_READY = f'{WALK_HUD}[data-walk-ready="false"]'
WALK_PREPARING = '[data-testid="walk-preparing"]'
WALK_POSITION = '[data-testid="walk-position"]'
WALK_HELD_KEYS = '[data-testid="walk-held-keys"]'
WALK_SCOPE = '[data-testid="walk-scope"]'
WALK_BLOCKED = '[data-testid="walk-blocked"]'
WALK_FAILED = '[data-testid="walk-failed"]'
WALK_GO_TO_DAY = '[data-action="go-to-walkable-day"]'
WALK_TELEPORT = 'select[aria-label="Teleport to level"]'
#: the 4D day readout — the day field beside the slider ("day [317.5] / 1095")
DAY_JS = """() => {
    const field = document.querySelector('[data-testid="timeline-day-input"]')
    return field === null || field.value === '' ? null : Number(field.value)
}"""
#: a keyboard's auto-repeat, as Playwright sends it: a key-down of a key that is down
KEY_REPEAT_MS = 80


def _walk_place(page: Any) -> dict[str, int] | None:
    """The place the Walk readout states, or None while it states none."""
    text = page.locator(WALK_POSITION).inner_text()
    m = re.search(r"E ([+-]?\d+) m\s+N ([+-]?\d+) m\s+RL (-?\d+) m\s+CH (\d+) m", text)
    if m is None:
        return None
    return {"E": int(m[1]), "N": int(m[2]), "RL": int(m[3]), "CH": int(m[4])}


def _wait_walk_ready(page: Any) -> dict[str, int]:
    """Until the entry says it is ready AND its readout states a place."""
    page.wait_for_selector(WALK_IS_READY, timeout=JOB_TIMEOUT_MS)
    page.wait_for_function(WALK_READOUT_JS)
    place = _walk_place(page)
    assert place is not None
    return place


def _walk_at_rest(page: Any) -> dict[str, int]:
    """The place once two readings half a second apart agree."""
    previous = _walk_place(page)
    for _ in range(20):
        page.wait_for_timeout(500)
        now = _walk_place(page)
        if now == previous and now is not None:
            return now
        previous = now
    raise AssertionError(f"the body never came to rest; last reading {previous}")


def _hold_key(page: Any, code: str, ms: int, *, press: bool = True) -> None:
    """Hold a key as a keyboard does: one key-down, then auto-repeats, for
    ``ms``. ``press=False`` continues a hold that is already down. The key is
    left DOWN — the caller releases it."""
    if press:
        page.keyboard.down(code)
    for _ in range(max(1, ms // KEY_REPEAT_MS)):
        page.wait_for_timeout(KEY_REPEAT_MS)
        page.keyboard.down(code)  # a key that is down: repeat = true


def _walk_forward(page: Any, ms: int = 2000) -> tuple[dict[str, int], dict[str, int]]:
    """A NEW press of W for ``ms``: the place before it and at rest after it."""
    before = _walk_at_rest(page)
    _hold_key(page, "KeyW", ms)
    page.keyboard.up("KeyW")
    return before, _walk_at_rest(page)


def _minimal_glb() -> bytes:
    """A valid binary glTF of one triangle — a mesh file, but not one with the
    structure the Walk collision is built from (no named ramp segments)."""
    import struct

    positions = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    indices = struct.pack("<3H", 0, 1, 2) + b"\x00\x00"
    binary = positions + indices
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "not-a-ramp"}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 36, "target": 34962},
            {"buffer": 0, "byteOffset": 36, "byteLength": 6, "target": 34963},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": 3,
                "type": "VEC3",
                "min": [0, 0, 0],
                "max": [1, 1, 0],
            },
            {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
    }
    text = json.dumps(document).encode()
    text += b" " * (-len(text) % 4)
    total = 12 + 8 + len(text) + 8 + len(binary)
    return (
        struct.pack("<4sII", b"glTF", 2, total)
        + struct.pack("<I4s", len(text), b"JSON")
        + text
        + struct.pack("<I4s", len(binary), b"BIN\x00")
        + binary
    )


@pytest.fixture(scope="module")
def walk_mine(stack: dict[str, Any]) -> dict[str, Any]:
    """A small scheduled mine with its RAMP tunnel mesh and NO level
    development mesh: the ramp has its turnout openings, and nothing is
    walkable behind them. The Walk tests read it and never change it."""
    name = "Acceptance Walk mine"
    sid = _planned_mine(stack, name, economics=False)
    status, report = _api_call(stack, "POST", f"/scenarios/{sid}/design/tunnel?sync=true")
    assert status == 200 and report["status"] == "SUCCESS", report
    turnouts = report["junctions"]["byType"].get("RAMP_ACCESS", 0)
    assert turnouts > 0, report["junctions"]
    return {"name": name, "sid": sid, "turnouts": turnouts}


def test_a2_a_walk_entry_prepares_then_moves_on_a_new_key_and_stays_in_the_ramp(
    chromium: Any, production: dict[str, Any], walk_mine: dict[str, Any]
) -> None:
    """Acceptance A2 (I03) in a real browser — WebGL and the physics engine:
    while the entry prepares (its runtime chunk HELD) there is a stage, no
    place, and no key is acted on; a key held since then moves nothing after
    the entry is ready; a new press moves the body and a release stops it; a
    ramp without a level development mesh says so and keeps the body in the
    ramp at a turnout; three more entries each start from nothing."""
    with _fresh_page(chromium, production) as (page, errors):
        gate = _ChunkGate(page, production["chunks"]["walk"], "hold")
        _open_saved(page, production["web"], walk_mine["name"], "SCHEDULE", "DONE")
        page.wait_for_selector(f"{VIEW.format('WALK')}:enabled")
        assert page.locator(WALK_BLOCKED).count() == 0  # nothing blocks a static entry
        # the runtime is asked for as soon as the mine is walkable, and is held:
        # the entry below waits for that same answer
        gate.wait_requested(page)
        page.click(VIEW.format("WALK"))
        # -- preparing: a stage, no place, nothing to go to -------------------------- #
        page.wait_for_selector(WALK_NOT_READY)
        preparing = page.locator(WALK_PREPARING)
        preparing.wait_for()
        assert preparing.get_attribute("data-walk-stage") == "LOADING"
        assert "Loading the Walk runtime and the mesh files" in preparing.inner_text()
        assert "Keys pressed now are not acted on" in preparing.inner_text()
        assert page.locator(WALK_POSITION).inner_text() == "No position yet"
        assert page.evaluate(WALK_READOUT_JS) is False  # no "RL … CH …" anywhere on the page
        if page.locator(WALK_TELEPORT).count():
            assert page.locator(WALK_TELEPORT).is_disabled()
        # -- a key pressed now, and held --------------------------------------------- #
        _hold_key(page, "KeyW", SETTLE_MS)
        assert page.locator(WALK_NOT_READY).count() == 1
        assert page.locator(WALK_POSITION).inner_text() == "No position yet"
        # -- the chunk arrives: ready, at the start point, and the held key moves nothing
        gate.allow()
        spawn = _wait_walk_ready(page)
        assert page.locator(WALK_PREPARING).count() == 0
        _hold_key(page, "KeyW", SETTLE_MS, press=False)
        assert _walk_place(page) == spawn, "a key held from before the entry was ready moved it"
        held = page.locator(WALK_HELD_KEYS)
        held.wait_for()
        assert "Release the key and press it again to move" in held.inner_text()
        page.keyboard.up("KeyW")
        held.wait_for(state="detached")
        assert _walk_at_rest(page) == spawn
        # -- a new press moves, a release stops ------------------------------------- #
        start, walked = _walk_forward(page)
        assert start == spawn
        assert walked["CH"] >= start["CH"] + 3, (start, walked)
        page.wait_for_timeout(SETTLE_MS)
        assert _walk_place(page) == walked, "the body kept moving after the key was released"
        # -- only the ramp: said, and true at a turnout ------------------------------ #
        scope = page.locator(WALK_SCOPE)
        assert scope.get_attribute("data-walk-scope") == "RAMP_ONLY"
        assert "the openings onto the levels are closed" in scope.inner_text()
        teleport = page.locator(WALK_TELEPORT)
        turnout = teleport.locator("option", has_text="Turnout").first.get_attribute("value")
        assert turnout is not None
        for side in ("KeyA", "KeyD"):
            teleport.select_option(turnout)
            # a focused select keeps its keys: the keyboard goes back to the page
            page.evaluate("document.activeElement && document.activeElement.blur()")
            at_turnout = _walk_at_rest(page)
            # into the turnout window, then sideways against its opening
            _hold_key(page, "KeyW", 2500)
            page.keyboard.up("KeyW")
            inside = _walk_at_rest(page)
            assert inside["CH"] > at_turnout["CH"], (at_turnout, inside)
            _hold_key(page, side, 5000)
            page.keyboard.up(side)
            after = _walk_at_rest(page)
            # through an opening with nothing behind it the body FELL (RL dropped without end)
            assert abs(after["RL"] - inside["RL"]) <= 3, (side, inside, after)
            assert abs(after["CH"] - inside["CH"]) <= 40, (side, inside, after)
        # -- three more entries: each prepares, is ready at the start point and moves - #
        for _ in range(3):
            page.click(VIEW.format("3D"))
            page.wait_for_selector(f"{VIEW.format('3D')}[aria-pressed='true']")
            assert page.locator(WALK_HUD).count() == 0
            page.keyboard.press("KeyW")  # outside Walk the key is nobody's
            page.click(VIEW.format("WALK"))
            again = _wait_walk_ready(page)
            assert again == spawn, (again, spawn)
            start, walked = _walk_forward(page, 1200)
            assert walked["CH"] > start["CH"], (start, walked)
        page.click(VIEW.format("3D"))
        page.wait_for_selector(f"{VIEW.format('3D')}[aria-pressed='true']")
        assert page.locator(WALK_FAILED).count() == 0
        _assert_shell_alive_with_mine(page, "after four Walk entries")
        assert errors == [], errors


def test_a2_walk_from_4d_opens_at_a_walkable_day_and_returns_to_the_day_it_left(
    chromium: Any, production: dict[str, Any], walk_mine: dict[str, Any]
) -> None:
    """Acceptance A2 (I01) — from 4D: a day before the first complete ramp
    segment says why Walk is closed, as text, and offers the first day it
    opens; the snapshot is ONE day — playback stops at it, and leaving Walk
    returns to that day (the geometry, the figures and the readout of it),
    at the first, a middle and the last day."""
    with _fresh_page(chromium, production) as (page, errors):
        _open_saved(page, production["web"], walk_mine["name"], "SCHEDULE", "DONE")
        page.click(VIEW.format("4D"))
        page.wait_for_selector('[data-testid="timeline-day"]')
        assert page.evaluate(DAY_JS) == 0
        # -- the first day: closed, with the reason and the way in -------------------- #
        blocked = page.locator(WALK_BLOCKED)
        blocked.wait_for()
        assert page.locator(VIEW.format("WALK")).is_disabled()
        assert blocked.get_attribute("data-reason") == "NO_COMPLETED_SEGMENT"
        assert "No completed decline segment is available at this day." in blocked.inner_text()
        go = page.locator(WALK_GO_TO_DAY)
        first = float(str(go.get_attribute("data-day")))
        assert first > 0
        # the button's lettering is upper-cased by its style
        assert (
            f"GO TO DAY {first:.1f}, THE FIRST DAY WALK CAN BE ENTERED" in go.inner_text().upper()
        )
        go.click()
        page.wait_for_selector(f"{VIEW.format('WALK')}:enabled")
        blocked.wait_for(state="detached")
        assert page.evaluate(DAY_JS) == round(first, 1)

        def walk_and_return(expected_day: float) -> None:
            page.click(VIEW.format("WALK"))
            spawn = _wait_walk_ready(page)
            # the snapshot the HUD names is the day that was left
            assert f"Day {expected_day:.1f}" in page.locator(WALK_HUD).inner_text()
            start, walked = _walk_forward(page, 1200)
            assert start == spawn and walked["CH"] > start["CH"], (spawn, start, walked)
            page.click(VIEW.format("4D"))
            page.wait_for_selector('[data-testid="timeline-day"]')
            assert page.evaluate(DAY_JS) == expected_day
            # and it stays there: nothing plays on, nothing restarts
            page.wait_for_timeout(SETTLE_MS)
            assert page.evaluate(DAY_JS) == expected_day

        walk_and_return(round(first, 1))
        # -- a middle day, entered WHILE the schedule plays ---------------------------- #
        end = float(str(page.locator('[data-testid="timeline-day"]').get_attribute("max")))
        page.evaluate(SET_DAY_JS, (first + end) / 2)
        page.click('[data-testid="timeline-play"]')
        page.wait_for_function(f"() => ({DAY_JS})() > {(first + end) / 2 + 0.2}")
        page.click(VIEW.format("WALK"))
        _wait_walk_ready(page)
        snapshot = re.search(r"Day (\d+\.\d)", page.locator(WALK_HUD).inner_text())
        assert snapshot is not None
        middle = float(snapshot[1])
        page.click(VIEW.format("4D"))
        page.wait_for_selector('[data-testid="timeline-day"]')
        assert page.evaluate(DAY_JS) == middle
        page.wait_for_timeout(SETTLE_MS)
        assert page.evaluate(DAY_JS) == middle, "the schedule played on after Walk"
        # -- the last day ------------------------------------------------------------ #
        _scrub_to_last_day(page)
        last = page.evaluate(DAY_JS)
        assert last == round(end, 1)
        walk_and_return(last)
        # the day belongs to the schedule, not to the control: 3D and back keeps it
        page.click(VIEW.format("3D"))
        page.wait_for_selector(f"{VIEW.format('3D')}[aria-pressed='true']")
        page.click(VIEW.format("4D"))
        page.wait_for_selector('[data-testid="timeline-day"]')
        assert page.evaluate(DAY_JS) == last
        assert errors == [], errors


@pytest.mark.parametrize("fault", ["refused", "not-a-ramp"])
def test_a2_a_walk_entry_whose_mesh_cannot_be_used_says_why_and_returns(
    chromium: Any, production: dict[str, Any], walk_mine: dict[str, Any], fault: str
) -> None:
    """Acceptance A2 (I03) — the ramp mesh file REFUSED, or answered with a
    mesh that is not a ramp: the entry ends where it stopped with the reason,
    the view returns to 3D with its canvas and shell, every entry is a new
    attempt; with the file back the same entry is walked."""
    state = {"fault": True}

    def answer(route: Any) -> None:
        if not state["fault"]:
            route.continue_()
        elif fault == "refused":
            route.abort()
        else:
            route.fulfill(status=200, content_type="model/gltf-binary", body=_minimal_glb())

    with _fresh_page(chromium, production) as (page, errors):
        page.route("**/design/tunnel/mesh.glb*", answer)
        _open_saved(page, production["web"], walk_mine["name"], "SCHEDULE", "DONE")
        page.wait_for_selector(f"{VIEW.format('WALK')}:enabled")
        failed = page.locator(WALK_FAILED)
        reason = "MESH_NOT_LOADED" if fault == "refused" else "RAMP_MESH_INVALID"
        entries: list[str] = []
        for _ in range(2):
            page.click(VIEW.format("WALK"))
            failed.wait_for(timeout=JOB_TIMEOUT_MS)
            assert failed.get_attribute("data-reason") == reason
            assert failed.get_attribute("data-stage") == "LOADING"
            entries.append(str(failed.get_attribute("data-entry")))
            said = failed.inner_text()
            assert "WALK COULD NOT BE STARTED" in said.upper()
            assert "It stopped at this step: Loading the Walk runtime and the mesh files" in said
            assert "The view is back where Walk was entered from." in said
            # back in 3D, with its canvas, and nothing of Walk left over
            assert _pressed_view(page) == "3D"
            assert page.locator("canvas").count() == 1
            assert page.locator(WALK_HUD).count() == 0
            _assert_shell_alive_with_mine(page, f"after a failed Walk entry ({fault})")
            # the notice can be closed; the next entry is a new one
            failed.locator('[data-action="dismiss"]').click()
            failed.wait_for(state="detached")
        assert entries[0] != entries[1], entries
        page.click(VIEW.format("WALK"))
        failed.wait_for(timeout=JOB_TIMEOUT_MS)
        if fault == "refused":
            # the connection is back: the entry the notice offers is walked
            state["fault"] = False
            failed.locator('[data-action="retry"]').click()
            spawn = _wait_walk_ready(page)
            assert failed.count() == 0
            start, walked = _walk_forward(page, 1200)
            assert start == spawn and walked["CH"] > start["CH"], (spawn, start, walked)
            # a refused file is reported by the loader; nothing else went wrong
            assert errors and all("Could not load" in e for e in errors), errors
        else:
            # a file that is not a ramp stays one (its address names its content):
            # the notice names the remedy, and nothing was thrown
            assert "Regenerate the ramp tunnel mesh" in failed.inner_text()
            assert errors == [], errors


# --------------------------------------------------------------------------- #
# acceptance A3 — production support is told before production is asked for
# --------------------------------------------------------------------------- #

PRODUCTION_SUPPORT = '[data-testid="production-support-notice"]'
SCHEDULE_SUPPORT = '[data-testid="schedule-support-notice"]'
METHOD_SUPPORT = '[data-testid="method-production-support"]'
PRESET_SCOPE = '[data-testid="preset-production-scope"]'


@pytest.fixture(scope="module")
def warped_mine(stack: dict[str, Any]) -> dict[str, Any]:
    """RANDOM_WARPED_VEIN seed 301 with one fault under Cut & Fill, designed
    through everything that IS supported for it: world, mine layout, level
    development, network and capability graph."""
    status, document = _api_call(
        stack,
        "POST",
        "/scenarios/realize",
        {"preset": "RANDOM_WARPED_VEIN", "seed": 301, "faultCount": 1},
    )
    assert status == 200, document
    name = "Acceptance warped vein"
    document["name"] = name
    document["mining"]["method"] = "CUT_AND_FILL"
    document["mining"]["methodParameters"] = None
    status, created = _api_call(stack, "POST", "/scenarios", document)
    assert status == 201, created
    sid = str(created["id"])
    assert _api_call(stack, "POST", f"/scenarios/{sid}/world/generate")[0] == 200
    _to_levels(stack, sid)
    for step in ("network/generate", "design/capability-graph"):
        status, out = _api_call(stack, "POST", f"/scenarios/{sid}/{step}")
        assert status == 200 and out["status"] == "SUCCESS", (step, out)
    return {"name": name, "sid": sid, "dir": stack["data_dir"] / "scenarios" / sid}


def test_a3_a_warped_vein_mine_keeps_its_design_and_is_told_why_production_is_closed(
    chromium: Any, production: dict[str, Any], stack: dict[str, Any], warped_mine: dict[str, Any]
) -> None:
    """Acceptance A3 (I04) — a mine whose orebody the method generates no
    production for: a direct production request answers the PRODUCTION
    stage's own refusal and writes nothing; in the browser the design it has
    stays done and usable, and the Production card, the Schedule card and the
    method card say — before anything is asked for, in English and in Korean
    — why production is closed. Choosing such a preset says it beforehand."""
    sid = warped_mine["sid"]
    before = _tree(warped_mine["dir"])
    status, body = _api_call(stack, "POST", f"/scenarios/{sid}/design/production")
    assert status == 422, body
    detail = body["detail"]
    assert detail["code"] == "PRODUCTION_UNSUPPORTED_FOR_OREBODY", detail
    assert detail["stage"] == "PRODUCTION"
    assert detail["support"]["orebodyType"] == "WARPED_VEIN"
    assert detail["support"]["method"] == "CUT_AND_FILL"
    assert detail["support"]["supportedOrebodyTypes"] == ["TABULAR"]
    assert detail["support"]["blockedStages"] == ["PRODUCTION", "SCHEDULE"]
    assert "legacy" not in detail["message"].lower() and "Phase" not in detail["message"]
    # the refusal wrote nothing: layout, levels, network and capability graph are what they were
    assert _tree(warped_mine["dir"]) == before
    status, table = _api_call(stack, "GET", "/mining/production-support")
    assert status == 200 and table["presetOrebodyTypes"]["RANDOM_WARPED_VEIN"] == "WARPED_VEIN"

    with _fresh_page(chromium, production) as (page, errors):
        asked: list[str] = []
        page.on(
            "request",
            lambda r: asked.append(r.url) if r.method == "POST" and "/design/" in r.url else None,
        )
        _open_saved(page, production["web"], warped_mine["name"], "CAPABILITY", "DONE")
        glyphs = _glyphs(page)
        for stage in ("SCENARIO", "LAYOUT", "LEVELS", "NETWORK", "CAPABILITY"):
            assert glyphs[stage] == "DONE", (stage, glyphs)
        # -- the Production card: closed, with the reason and the choice -------------- #
        _click_stage(page, "PRODUCTION")
        notice = page.locator(PRODUCTION_SUPPORT)
        notice.wait_for()
        assert notice.get_attribute("data-code") == "PRODUCTION_UNSUPPORTED_FOR_OREBODY"
        said = notice.inner_text()
        assert (
            "This orebody (WARPED_VEIN) supports the layout and the level design. Cut & Fill "
            "production geometry can be generated for TABULAR orebodies only." in said
        )
        page.wait_for_function(
            "selector => document.querySelector(selector).innerText.includes('To plan production')",
            arg=PRODUCTION_SUPPORT,
        )
        said = notice.inner_text()
        assert "Baseline (fixed reference mine)" in said and "Randomized · tabular orebody" in said
        button = _controls(page, "Not available for this orebody")
        assert button.count() == 1 and button.is_disabled()
        assert _controls(page, "Generate Cut & Fill").count() == 0
        assert _primaries(page) == 0  # nothing to do here is offered as the next step
        # -- the Schedule card, and the method card ----------------------------------- #
        _click_stage(page, "SCHEDULE")
        schedule = page.locator(SCHEDULE_SUPPORT)
        schedule.wait_for()
        assert (
            "The schedule is built from the production plan, and Cut & Fill has none for this "
            "orebody (WARPED_VEIN)." in schedule.inner_text()
        )
        assert _controls(page, "Schedule development").is_disabled()
        _click_stage(page, "METHOD")
        method = page.locator(METHOD_SUPPORT)
        method.wait_for()
        assert method.get_attribute("data-code") == "PRODUCTION_UNSUPPORTED_FOR_OREBODY"
        # the method can still be chosen: the selector is not closed with the production
        assert page.locator('[data-testid="mining-method-select"]').is_enabled()
        # -- in Korean ---------------------------------------------------------------- #
        page.click('[data-testid="locale-switch"] [data-locale="ko"]')
        _click_stage(page, "PRODUCTION")
        korean = page.locator(PRODUCTION_SUPPORT).inner_text()
        assert (
            "현재 이 광체(굴곡 맥상)는 배치와 레벨 설계를 지원합니다." in korean
            and "생산 형상은 판상 광체에서만 생성할 수 있습니다." in korean
        ), korean
        assert _controls(page, "이 광체에서는 사용할 수 없음").is_disabled()
        page.click('[data-testid="locale-switch"] [data-locale="en"]')
        # -- the design that IS supported still works: the ramp can be walked --------- #
        status, report = _api_call(stack, "POST", f"/scenarios/{sid}/design/tunnel?sync=true")
        assert status == 200 and report["status"] == "SUCCESS", report
        # -- choosing such a preset says it before a mine exists ---------------------- #
        _click_stage(page, "SCENARIO")
        form = page.locator('[data-testid="setup-form"]')
        preset = form.locator("select").first
        scope = page.locator(PRESET_SCOPE)
        preset.select_option("BASELINE")
        assert scope.count() == 0
        preset.select_option("RANDOM_WARPED_VEIN")
        scope.wait_for()
        assert (
            "An orebody of this type (WARPED_VEIN) supports the layout, the level design, the "
            "network and the excavation. Production and the schedule are not available for it"
            in scope.inner_text()
        )
        preset.select_option("RANDOM_TABULAR")
        scope.wait_for(state="detached")
        # nothing in this walk asked the server to generate anything
        assert asked == [], asked
        assert errors == [], errors
    after = _tree(warped_mine["dir"])
    assert {k: v for k, v in after.items() if "tunnel_mesh" not in k} == before


# --------------------------------------------------------------------------- #
# Acceptance A·B·C — the integration walks (directive §8, I01 … I09)
# --------------------------------------------------------------------------- #
FOURD_AS_OF = '[data-testid="fourd-as-of"]'
FOURD_CHART = '[data-testid="fourd-chart"]'
DAY_FIELD = '[data-testid="timeline-day-input"]'
FILL_COMPARE = '[data-testid="fill-compare"]'
FILL_COMPARE_RESULT = '[data-testid="fill-compare-result"]'
FILL_COMPARE_PATH = "/analysis/fill-cycle-comparison"
DEV_MESH_STATE = '[data-testid="development-mesh-state"]'
DEV_MESH_PATH = "/design/development-mesh"
#: the order a mesh job reports its steps in (``tunnel_mesh.py::MESH_STEPS``)
MESH_STEP_ORDER = ("", "SWEEP", "JUNCTIONS", "RENDER", "GLB", "PUBLISH")
#: what the 4D results card shows: the day it is read at, its rows and, per
#: chart, where the day line is and where the chart library drew its OWN
#: vertical grid lines and day labels (screen pixels)
FOURD_CARD_JS = """() => {
    const asOf = document.querySelector('[data-testid="fourd-as-of"]')
    if (asOf === null) return null
    const rows = {}
    for (const row of asOf.querySelectorAll('.flex.justify-between')) {
        const [label, value] = row.querySelectorAll('span')
        rows[label.textContent.trim()] = value.textContent.trim()
    }
    const whole = {}
    const block = document.querySelector('[data-testid="fourd-whole-schedule"]')
    for (const row of block ? block.querySelectorAll('.flex.justify-between') : []) {
        const [label, value] = row.querySelectorAll('span')
        whole[label.textContent.trim()] = value.textContent.trim()
    }
    const charts = [...document.querySelectorAll('[data-testid="fourd-chart"]')].map((figure) => {
        const box = figure.querySelector('.relative').getBoundingClientRect()
        const line = figure.querySelector('[data-testid="fourd-day-line"]')
        const veil = figure.querySelector('[data-testid="fourd-future"]')
        const lines = [...figure.querySelectorAll('.recharts-cartesian-grid-vertical line')]
        const labels = [...figure.querySelectorAll(
            '.recharts-xAxis .recharts-cartesian-axis-tick-value')]
        return {
            title: figure.querySelector('figcaption').textContent,
            box: [box.x, box.right],
            line: line === null ? null : line.getBoundingClientRect().x,
            lineDay: line === null ? null : Number(line.getAttribute('data-day')),
            veil: veil === null ? null
                : [veil.getBoundingClientRect().x, veil.getBoundingClientRect().right],
            grid: lines.map((l) => l.getBoundingClientRect().x).sort((a, b) => a - b),
            labels: labels.map((t) => [t.textContent, t.getBoundingClientRect().right]),
            axes: [figure.querySelectorAll('.recharts-xAxis').length,
                   figure.querySelectorAll('.recharts-yAxis').length],
        }
    })
    const noMoney = document.querySelector('[data-testid="fourd-no-money"]')
    return {
        day: Number(asOf.getAttribute('data-day')),
        heading: asOf.querySelector('p').textContent,
        rows, whole, charts,
        noMoney: noMoney === null ? null : noMoney.innerText,
    }
}"""
DAY_OF_CARD_JS = """day => {
    const el = document.querySelector('[data-testid="fourd-as-of"]')
    return el !== null && Math.abs(Number(el.getAttribute('data-day')) - day) < 1e-9
}"""


def _collector() -> Any:
    """``scripts/acceptance_abc_collect.py`` as a module: the days of a case,
    the number format of the card and the Node run of the frontend's lookup
    are the collector's own — the tests here use them, they do not restate them."""
    import importlib.util

    path = REPO / "scripts" / "acceptance_abc_collect.py"
    spec = importlib.util.spec_from_file_location("acceptance_abc_collect", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ledger_at(playback: dict[str, Any], day: float) -> dict[str, float | None]:
    """The BACKEND's reading of a playback answer at a day (``value_at``), by
    the names the answer uses — the reference the card is held against."""
    from minegen.analysis.playback import PlaybackSeries, value_at

    return {
        name: None if raw is None else value_at(PlaybackSeries.model_validate(raw), day)
        for name, raw in playback["series"].items()
    }


def _api_requests(page: Any) -> list[tuple[str, str]]:
    """Every API request of the page as (method, path after /api/v1), as sent."""
    seen: list[tuple[str, str]] = []
    page.on(
        "request",
        lambda r: (
            seen.append((r.method, r.url.split("/api/v1", 1)[1])) if "/api/v1/" in r.url else None
        ),
    )
    return seen


def _writes(seen: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [r for r in seen if r[0] != "GET"]


def _type_day(page: Any, day: float) -> dict[str, Any]:
    """Type a day into the day field, as a user does; the card read at it."""
    field = page.locator(DAY_FIELD)
    field.fill(repr(float(day)))
    field.press("Enter")
    page.wait_for_function(DAY_OF_CARD_JS, arg=float(day))
    card: dict[str, Any] = page.evaluate(FOURD_CARD_JS)
    return card


def _assert_day_line(card: dict[str, Any], start: float, end: float, where: str) -> None:
    """The day line of every chart is at the card's day ON THE CHART'S OWN
    AXIS: between the first and the last vertical grid line the chart library
    drew (the first and the last day), in proportion to the day; the days
    after it are dimmed up to the last day; no day label is cut off."""
    day = card["day"]
    assert len(card["charts"]) >= 2, (where, card["charts"])
    for chart in card["charts"]:
        assert chart["axes"] == [1, 1], (where, chart["title"], chart["axes"])
        grid = chart["grid"]
        assert len(grid) >= 3, (where, chart["title"], grid)
        left, right = grid[0], grid[-1]
        assert right - left > 100, (where, chart["title"], grid)
        # the axis is linear in days: every labelled day is where its grid line is
        assert len(chart["labels"]) == len(grid), (where, chart["labels"], grid)
        for index, ((label, label_right), x) in enumerate(zip(chart["labels"], grid, strict=True)):
            if 0 < index < len(grid) - 1:  # the two ends are the anchors themselves
                labelled = float(label.replace(",", ""))
                at = left + (labelled - start) / (end - start) * (right - left)
                assert x == pytest.approx(at, abs=1.0), (where, chart["title"], label)
            assert label_right <= chart["box"][1] + 0.5, (where, chart["title"], label)
        expected = left + (day - start) / (end - start) * (right - left)
        assert chart["lineDay"] == pytest.approx(day, abs=1e-9)
        assert chart["line"] == pytest.approx(expected, abs=1.0), (where, chart["title"], day)
        assert chart["veil"][0] == pytest.approx(chart["line"], abs=1.0), (where, chart)
        assert chart["veil"][1] == pytest.approx(right, abs=1.0), (where, chart)
    # one day axis for all of them: the line is at the same place in every chart
    offsets = {round(c["line"] - c["grid"][0], 1) for c in card["charts"]}
    assert len(offsets) == 1, (where, offsets)


class _HeldRequests:
    """Requests of one method whose path ends with ``suffix`` under the test's
    control: while armed they are parked until ``release`` (``first_only``:
    only the first one is parked, the ones after it pass)."""

    def __init__(self, page: Any, method: str, suffix: str, *, first_only: bool = False) -> None:
        self.armed = False
        self.requests = 0
        self._method, self._suffix, self._first_only = method, suffix, first_only
        self._parked: list[Any] = []
        page.route(re.compile(re.escape(suffix) + r"(\?.*)?$"), self._handle)

    def _handle(self, route: Any) -> None:
        if route.request.method == self._method:
            self.requests += 1
            if self.armed and not (self._first_only and self._parked):
                self._parked.append(route)
                return
        route.continue_()

    def wait_parked(self, page: Any) -> None:
        deadline = time.monotonic() + 60.0
        while not self._parked:
            assert time.monotonic() < deadline, f"no {self._method} …{self._suffix} was parked"
            page.wait_for_timeout(100)

    def release(self, page: Any) -> None:
        """Let the parked requests through — also one the page has given up
        on (an aborted request has nothing to continue)."""
        self.armed = False
        parked, self._parked = self._parked, []
        for route in parked:
            with contextlib.suppress(playwright.Error):
                route.continue_()
        page.wait_for_timeout(800)


@pytest.fixture(scope="module")
def fill_mine(stack: dict[str, Any]) -> dict[str, Any]:
    """ONE small Cut & Fill mine with the per-cut fill cycle and planning
    economics, scheduled. The tests that share it read it and never change it."""
    name = "Acceptance fill mine"
    sid = _planned_mine(stack, name, method="CUT_AND_FILL")
    return {"name": name, "sid": sid, "dir": stack["data_dir"] / "scenarios" / sid}


def test_collector_the_frontend_lookup_under_node_is_the_backend_reading_of_the_ledger(
    stack: dict[str, Any], fill_mine: dict[str, Any], tmp_path: Path
) -> None:
    """Acceptance §9 — what ``scripts/acceptance_abc_collect.py`` hands to the
    external check, on a mine built here: at the twelve days of a case the
    frontend's lookup (the file as it is, run by Node) gives the backend's own
    reading of the same playback answer for every quantity; the last day is
    the mine totals, the last partial bucket included; the initial capital is
    there on day 0 and only once; tonnes mined before the first mucking have
    earned nothing; and the card rendered for the representative days shows
    those figures."""
    script = _collector()
    sid = fill_mine["sid"]
    playback = _api_call(stack, "GET", f"/scenarios/{sid}/analysis/playback")[1]
    timeline = _api_call(stack, "GET", f"/scenarios/{sid}/design/timeline")[1]
    facts = _api_call(stack, "GET", f"/scenarios/{sid}/analysis/schedule-facts")[1]["facts"]
    config = _api_call(stack, "GET", f"/scenarios/{sid}/analysis/economics-config")[1]["config"]
    days = script.sample_days(timeline, facts["milestones"]["firstProductionDay"])
    assert [key for key, _ in days] == [
        "start",
        "before30",
        "day30",
        "after30",
        "beforeFirst",
        "first",
        "midFirstSTOPING",
        "midFirstMUCKING",
        "midFirstBACKFILL",
        "lastComplete",
        "lastHalfDay",
        "end",
    ]
    node_dir = script.build_frontend_lookup(tmp_path / "work")
    answer = script.run_frontend(
        node_dir,
        {
            "mine": {
                "playback": playback,
                "days": [day for _, day in days],
                "render": [day for key, day in days if key in script.RENDERED_KEYS],
            }
        },
    )["mine"]
    by_key: dict[str, dict[str, Any]] = {}
    for (key, day), row in zip(days, answer["samples"], strict=True):
        reference = _ledger_at(playback, day)
        assert set(script.QUANTITIES) <= set(reference), sorted(reference)
        for name in script.QUANTITIES:
            if reference[name] is None:
                assert row[name] is None, (key, name, row[name])
            else:
                assert row[name] == pytest.approx(reference[name], rel=1e-12, abs=1e-9), (key, name)
        by_key[key] = row
    # the last day: the mine totals, the last partial bucket included
    end = float(timeline["endDay"])
    assert end % script.BUCKET_DAYS != 0.0, "this mine must end inside a bucket"
    for name in script.QUANTITIES:
        total = playback["totals"][name]
        if total is not None:
            assert by_key["end"][name] == pytest.approx(total, rel=1e-12, abs=1e-9), name
    assert by_key["lastComplete"]["productionTonnes"] <= by_key["end"]["productionTonnes"]
    # the initial capital: all of it on day 0, and nothing earned yet
    capital = config["initialCapitalCost"]
    assert by_key["start"]["cost"] == pytest.approx(capital, abs=1e-9)
    assert by_key["start"]["revenue"] == 0.0
    assert by_key["start"]["netCashflow"] == pytest.approx(-capital, abs=1e-9)
    # tonnes are mined before the first mucking starts; they have earned nothing yet
    first_mucking = min(t["startDay"] for t in timeline["tasks"] if t["taskType"] == "MUCKING")
    mid_stoping = dict(days)["midFirstSTOPING"]
    assert mid_stoping < first_mucking
    assert by_key["midFirstSTOPING"]["productionTonnes"] > 0.0
    assert by_key["midFirstSTOPING"]["revenue"] == 0.0
    assert by_key["midFirstMUCKING"]["revenue"] > 0.0
    assert by_key["beforeFirst"]["productionTonnes"] == 0.0
    # the card, rendered for the representative days, shows these figures
    currency = playback["economics"]["currencyCode"]
    shown = dict(zip(script.RENDERED_KEYS, answer["rendered"], strict=True))
    for key in script.RENDERED_KEYS:
        assert "rows" in shown[key], shown[key]
        assert script.rendering_problems(shown[key]["rows"], by_key[key], currency) == []


def test_i07_the_4d_card_reads_the_ledger_at_the_typed_day_and_the_day_line_is_on_that_day(
    chromium: Any, production: dict[str, Any], stack: dict[str, Any], fill_mine: dict[str, Any]
) -> None:
    """Acceptance C (I07) in a real browser, on the production bundle: the 4D
    card read at days 0, 29.9, 30, 30.1, around the first production, in the
    middle of the first stoping, mucking and backfill, at the last complete
    bucket, half a day before the end and at the end shows the backend's
    reading of the ledger AT that day; the last day is the whole schedule;
    going back shows what was there (the initial capital once); a looped
    playback wraps to figures of the day it is on and asks the server for
    nothing. The day line of every chart is at the day on the chart's own
    axis — at two days, after the window is resized and after a zoom."""
    script = _collector()
    sid = fill_mine["sid"]
    playback = _api_call(stack, "GET", f"/scenarios/{sid}/analysis/playback")[1]
    timeline = _api_call(stack, "GET", f"/scenarios/{sid}/design/timeline")[1]
    facts = _api_call(stack, "GET", f"/scenarios/{sid}/analysis/schedule-facts")[1]["facts"]
    start, end = float(timeline["startDay"]), float(timeline["endDay"])
    days = script.sample_days(timeline, facts["milestones"]["firstProductionDay"])
    currency = playback["economics"]["currencyCode"]

    def problems(card: dict[str, Any]) -> list[str]:
        reference = _ledger_at(playback, card["day"])
        found: list[str] = script.rendering_problems(card["rows"], reference, currency)
        backfill = f"{script.whole(reference['backfillM3'])} m³"
        if not card["rows"].get("Backfill", "").startswith(backfill):
            found.append(f"Backfill: the card shows {card['rows'].get('Backfill')!r}")
        return found

    with _fresh_page(chromium, production) as (page, errors):
        seen = _api_requests(page)
        _open_saved(page, production["web"], fill_mine["name"], "SCHEDULE", "DONE")
        page.click(VIEW.format("4D"))
        page.wait_for_selector(FOURD_AS_OF, timeout=JOB_TIMEOUT_MS)
        page.wait_for_selector(
            f"{FOURD_CHART} .recharts-cartesian-grid-vertical line", state="attached"
        )
        # -- the twelve days: the ledger AT the day ---------------------------------- #
        cards: dict[str, dict[str, Any]] = {}
        for key, day in days:
            card = cards[key] = _type_day(page, day)
            assert card["day"] == pytest.approx(day, abs=1e-9)
            assert problems(card) == [], (key, day)
            assert len(card["charts"]) == 4, (key, [c["title"] for c in card["charts"]])
            _assert_day_line(card, start, end, key)
        # day 0: the capital is spent, nothing is earned; the line is on the first day
        assert cards["start"]["rows"]["Revenue"] == f"{currency} 0"
        assert cards["start"]["rows"]["Cost"] != f"{currency} 0"
        assert cards["start"]["charts"][0]["line"] == pytest.approx(
            cards["start"]["charts"][0]["grid"][0], abs=1.0
        )
        # mined before the first mucking: tonnes, and no revenue yet
        assert cards["midFirstSTOPING"]["rows"]["Production"] != "0 t"
        assert cards["midFirstSTOPING"]["rows"]["Revenue"] == f"{currency} 0"
        assert cards["beforeFirst"]["rows"]["Production"] == "0 t"
        # around day 30 the figures differ from day to day (no jump to a bucket's sum)
        around = [cards[k]["rows"]["Development"] for k in ("before30", "day30", "after30")]
        assert len(set(around)) == 3, around
        # the last day is the whole schedule — the last partial bucket included
        last = cards["end"]
        assert last["whole"]["Production"] == last["rows"]["Production"]
        assert (
            last["whole"]["Net cashflow (undiscounted)"]
            == last["rows"]["Net cashflow (undiscounted)"]
        )
        assert (
            last["rows"]["Production"]
            == f"{script.whole(playback['totals']['productionTonnes'])} t"
        )
        assert cards["lastHalfDay"]["rows"]["Cost"] != last["rows"]["Cost"]
        assert last["charts"][0]["line"] == pytest.approx(last["charts"][0]["grid"][-1], abs=1.0)
        # the whole-schedule block does not move with the day
        assert cards["start"]["whole"] == last["whole"]
        # -- back from the end: what was there, the capital once -------------------- #
        for key in ("first", "start", "midFirstBACKFILL"):
            again = _type_day(page, dict(days)[key])
            assert again["rows"] == cards[key]["rows"], key
        # -- two days, a resized window, a zoom: the line stays on its day ------------ #
        one, two = cards["after30"], cards["midFirstBACKFILL"]
        moved = two["charts"][0]["line"] - one["charts"][0]["line"]
        width = one["charts"][0]["grid"][-1] - one["charts"][0]["grid"][0]
        assert moved == pytest.approx((two["day"] - one["day"]) / (end - start) * width, abs=1.5)
        assert moved > 5.0
        page.set_viewport_size({"width": 1180, "height": 760})
        page.wait_for_timeout(SETTLE_MS)
        resized = page.evaluate(FOURD_CARD_JS)
        assert resized["day"] == pytest.approx(two["day"], abs=1e-9)
        _assert_day_line(resized, start, end, "after a resize")
        page.evaluate("document.documentElement.style.zoom = '1.25'")
        page.wait_for_timeout(SETTLE_MS)
        _assert_day_line(page.evaluate(FOURD_CARD_JS), start, end, "after a zoom")
        page.evaluate("document.documentElement.style.zoom = ''")
        page.set_viewport_size({"width": 1600, "height": 950})
        # -- a looped playback: the figures of the day it is on, and no request ------- #
        _type_day(page, end - 8.0)
        loop = page.locator('[data-testid="timeline-loop"]')
        if loop.get_attribute("aria-pressed") != "true":
            loop.click()
        page.click('[data-testid="timeline-speed-20"]')
        asked = len(seen)
        page.click('[data-testid="timeline-play"]')
        page.wait_for_function(f"() => ({DAY_JS})() < {end - 8.0}", timeout=60_000)
        page.wait_for_timeout(700)
        page.click('[data-testid="timeline-play"]')  # pause
        page.wait_for_timeout(300)
        wrapped = page.evaluate(FOURD_CARD_JS)
        assert start <= wrapped["day"] < end - 8.0, wrapped["day"]
        assert problems(wrapped) == [], wrapped["day"]
        _assert_day_line(wrapped, start, end, "after the loop wrapped")
        # (the top bar asks the server whether it is alive every 15 s, whatever is shown)
        while_playing = [r for r in seen[asked:] if r[1] != "/health"]
        assert while_playing == [], "the mine was asked for while the schedule played"
        assert _writes(seen) == [], _writes(seen)
        assert errors == [], errors


def _compare_rows(page: Any) -> dict[str, list[str]]:
    """The comparison table as it is shown: row key → [label, stored, alternative, difference]."""
    rows: dict[str, list[str]] = {}
    for row in page.locator('[data-testid="fill-compare-table"] tbody tr').all():
        cells = [" ".join(c.split()) for c in row.locator("td, th").all_inner_texts()]
        rows[str(row.get_attribute("data-row"))] = cells
    return rows


def _compare(page: Any, preparation: str, strike: str) -> Any:
    """Fill both numbers of the alternative, compare, and return the server's answer."""
    page.fill('[data-testid="fill-compare-preparationDaysPerCycle"]', preparation)
    page.fill('[data-testid="fill-compare-maxCycleStrikeM"]', strike)
    with page.expect_response(
        lambda r: r.url.endswith(FILL_COMPARE_PATH) and r.request.method == "POST",
        timeout=JOB_TIMEOUT_MS,
    ) as answered:
        page.locator(f'{FILL_COMPARE} button[data-variant="primary"]').click()
    return answered.value


def test_i05_i06_two_fill_cycles_are_compared_without_a_write_and_applied_only_by_the_method_card(
    chromium: Any, stack: dict[str, Any]
) -> None:
    """Acceptance B (I05, I06) — the user path in a real browser over the real
    API, on a small Cut & Fill mine: the schedule says what its end day is
    made of; the per-panel-and-lift cycle is compared with the stored per-cut
    cycle on the SAME mine and the table is the server's answer; a strike
    limit the panels exceed is a failed alternative, not a broken page; a
    cancelled comparison keeps the result before it and a late answer is
    dropped. Comparing — and the capacity comparison and the experiments
    workspace opened beside it — writes nothing: every stored file is the
    same, and the 4D view shows the stored schedule. Only "Apply method" on
    the method card changes the mine; the regenerated schedule is the one the
    comparison described, with the same cuts, tonnes and backfill."""
    name = "Acceptance compare mine"
    sid = _planned_mine(stack, name, method="CUT_AND_FILL")
    scenario_dir = stack["data_dir"] / "scenarios" / sid
    before = _tree(scenario_dir)
    read = ("/design/timeline", "/analysis", "/analysis/playback", "/analysis/schedule-facts")
    answers_before = {tail: _api_call(stack, "GET", f"/scenarios/{sid}{tail}")[1] for tail in read}
    playback = answers_before["/analysis/playback"]
    facts = answers_before["/analysis/schedule-facts"]["facts"]
    assert facts["fillCycles"]["mode"] == "PER_CUT_V1"
    cuts = facts["fillCycles"]["cutCount"]
    assert facts["fillCycles"]["fillCycleCount"] == cuts and cuts > 0
    stored_end = facts["milestones"]["endDay"]
    script = _collector()

    context = chromium.new_context(viewport={"width": 1600, "height": 1100})
    guard = _ExternalGuard(context, (stack["web"], stack["api"]))
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    seen = _api_requests(page)
    held = _HeldRequests(page, "POST", FILL_COMPARE_PATH)
    try:
        _open_saved(page, stack["web"], name, "SCHEDULE", "DONE")
        _open_capacity(page)  # Analysis › Schedule
        # -- B1: what the end day is made of ------------------------------------------ #
        page.wait_for_selector('[data-testid="schedule-critical-path"]', timeout=JOB_TIMEOUT_MS)
        milestones = page.locator('[data-testid="schedule-milestones"]').inner_text()
        assert f"{stored_end:,.1f}" in milestones, milestones
        assert f"{facts['milestones']['lastDevelopmentDay']:,.1f}" in milestones
        chain = page.locator('[data-testid="schedule-critical-path"]')
        assert chain.get_attribute("data-ties") == "0"
        cycles = page.locator('[data-testid="schedule-fill-cycles"]')
        assert cycles.get_attribute("data-mode") == "PER_CUT_V1"
        assert page.locator('[data-testid="schedule-panel-concurrency"]').count() == 1
        # -- B2: nothing compared yet; the button says why it is closed --------------- #
        section = page.locator(FILL_COMPARE)
        section.scroll_into_view_if_needed()
        compare = section.locator('button[data-variant="primary"]')
        assert compare.inner_text().strip().lower() == "compare fill cycles"
        assert page.locator(FILL_COMPARE_RESULT).count() == 0
        assert compare.is_disabled()
        assert page.locator('[data-testid="fill-compare-input-note"]').inner_text().strip()
        assert held.requests == 0
        # -- the comparison, as the server answered it -------------------------------- #
        response = _compare(page, "5", "60")
        assert response.status == 200
        assert response.request.post_data_json == {
            "mode": "PANEL_LIFT_V2",
            "preparationDaysPerCycle": 5,
            "maxCycleStrikeM": 60,
        }
        answer = response.json()
        page.wait_for_selector(f'{FILL_COMPARE_RESULT}[data-outcome="COMPARED"]')
        assert answer["baselineReproduced"] is True and answer["persisted"] is False
        assert answer["sameMine"]["equivalent"] is True
        stored, other, delta = answer["baseline"], answer["alternative"], answer["differences"]
        assert stored["facts"]["milestones"]["endDay"] == stored_end
        new_cycles = other["facts"]["fillCycles"]["fillCycleCount"]
        new_end = other["facts"]["milestones"]["endDay"]
        assert 0 < new_cycles < cuts and new_end < stored_end
        rows = _compare_rows(page)
        assert rows["fill-cycles"][1:] == [
            f"{cuts:,}",
            f"{new_cycles:,}",
            f"{MINUS_SIGN}{cuts - new_cycles:,}",
        ], rows["fill-cycles"]
        assert f"{stored_end:,.1f}" in rows["end"][1] and f"{new_end:,.1f}" in rows["end"][2]
        assert rows["end"][3].startswith(MINUS_SIGN), rows["end"]
        # the same cuts: the tonnes and the backfill are the same, and said to be
        tonnes = f"{script.whole(stored['productionTonnes'])} t"
        assert rows["tonnes"][1:] == [tonnes, tonnes, "same cuts"], rows["tonnes"]
        fill = f"{script.whole(stored['backfillM3'])} m³"
        assert rows["backfill"][1:] == [fill, fill, "same cuts"], rows["backfill"]
        assert stored["productionTonnes"] == other["productionTonnes"]
        assert stored["backfillM3"] == other["backfillM3"]
        same = page.locator('[data-testid="fill-compare-same-mine"]')
        assert same.get_attribute("data-equivalent") == "true"
        assert same.locator('li[data-same="false"]').count() == 0
        assert same.locator('li[data-same="true"]').count() == 7
        # the NPV difference is split into its two parts, and they add up
        assert delta["planningNpvFromFixedCost"] + delta["planningNpvFromTiming"] == pytest.approx(
            delta["planningNpv"], abs=1e-6
        )
        assert page.locator('[data-testid="fill-compare-npv-parts"]').count() == 1
        assert rows["npv"][1] == f"USD {script.whole(stored['economics']['planningNpv'])}"
        # … and it wrote nothing
        assert _writes(seen) == [("POST", f"/scenarios/{sid}{FILL_COMPARE_PATH}")]
        assert _tree(scenario_dir) == before
        # -- a strike limit the panels exceed: a failed alternative ------------------- #
        page.fill('[data-testid="fill-compare-maxCycleStrikeM"]', "30")
        page.wait_for_selector('[data-testid="fill-compare-stale"]')
        failed = _compare(page, "5", "30")
        assert failed.status == 200
        page.wait_for_selector(f'{FILL_COMPARE_RESULT}[data-outcome="ALTERNATIVE_FAILED"]')
        said = page.locator('[data-testid="fill-compare-failed"]').inner_text()
        assert "FILL_CYCLE_STRIKE_LIMIT_EXCEEDED" in said, said
        assert page.locator('[data-testid="fill-compare-table"]').count() == 0
        assert _tree(scenario_dir) == before
        # -- a cancelled comparison: the result before it stays, a late answer is dropped #
        held.armed = True
        page.fill('[data-testid="fill-compare-preparationDaysPerCycle"]', "4")
        page.fill('[data-testid="fill-compare-maxCycleStrikeM"]', "60")
        compare.click()
        held.wait_parked(page)
        page.wait_for_selector('[data-testid="fill-compare-pending"]')
        assert compare.is_disabled(), "a second comparison could be started while one runs"
        section.locator("button", has_text="Cancel").click()
        page.wait_for_selector('[data-testid="fill-compare-pending"]', state="detached")
        held.release(page)
        page.wait_for_timeout(SETTLE_MS)
        kept = page.locator(FILL_COMPARE_RESULT)
        assert kept.get_attribute("data-outcome") == "ALTERNATIVE_FAILED"
        assert page.locator('[data-testid="fill-compare-stale"]').count() == 1
        # -- I06: the capacity comparison and the experiments beside it --------------- #
        again = _compare(page, "5", "60")
        assert again.json()["alternative"]["facts"]["milestones"]["endDay"] == new_end
        page.wait_for_selector(f'{FILL_COMPARE_RESULT}[data-outcome="COMPARED"]')
        _capacity_button(page, "Load example (2 / 2 / 2 / 1)").click()
        with page.expect_response(
            lambda r: r.url.endswith("/analysis/capacity") and r.request.method == "POST"
        ):
            _capacity_button(page, "Compare (not saved)").click()
        page.wait_for_selector(f'{CAPACITY_RESULT}[data-freshness="CURRENT"]')
        # both are on the page, each under its own name, neither is the schedule
        assert page.locator(FILL_COMPARE_RESULT).get_attribute("data-outcome") == "COMPARED"
        assert "NOT THE BASELINE SCHEDULE" in page.locator(CAPACITY_RESULT).inner_text()
        page.locator('[data-testid="analysis-center"] [role="tab"]', has_text="Experiments").click()
        page.wait_for_selector(f'{EXPERIMENTS}[data-active="true"]', timeout=60_000)
        page.locator('[data-testid="analysis-center"] [role="tab"]', has_text="Schedule").click()
        page.wait_for_selector(f'{FILL_COMPARE_RESULT}[data-outcome="COMPARED"]')
        assert _writes(seen) == [
            ("POST", f"/scenarios/{sid}{FILL_COMPARE_PATH}"),
            ("POST", f"/scenarios/{sid}{FILL_COMPARE_PATH}"),
            ("POST", f"/scenarios/{sid}{FILL_COMPARE_PATH}"),
            ("POST", f"/scenarios/{sid}{FILL_COMPARE_PATH}"),
            ("POST", f"/scenarios/{sid}/analysis/capacity"),
        ], _writes(seen)
        assert _tree(scenario_dir) == before
        for tail in read:
            assert _api_call(stack, "GET", f"/scenarios/{sid}{tail}")[1] == answers_before[tail], (
                tail
            )
        # … and the 4D view shows the STORED schedule, read at a day
        _click_stage(page, "SCHEDULE")
        page.click(VIEW.format("4D"))
        page.wait_for_selector(FOURD_AS_OF, timeout=JOB_TIMEOUT_MS)
        card = _type_day(page, new_end)  # the day the alternative would end on
        assert f"{stored_end:,.1f}" in card["whole"]["Schedule end"], card["whole"]
        assert script.rendering_problems(card["rows"], _ledger_at(playback, new_end), "USD") == []
        assert card["rows"]["Production"] != card["whole"]["Production"]  # not mined out yet
        # -- the hand-over: a draft of the method card, and still no write ------------ #
        page.click('[data-testid="flow-graph"] [data-stage="ANALYSIS"]')
        page.wait_for_selector('[data-testid="analysis-center"]')
        page.click('[data-testid="analysis-center"] [role="tab"][id$="SCHEDULE"]')
        page.locator(FILL_COMPARE).wait_for(timeout=JOB_TIMEOUT_MS)
        _compare(page, "5", "60")
        page.wait_for_selector(f'{FILL_COMPARE_RESULT}[data-outcome="COMPARED"]')
        take = page.locator(
            f"{FILL_COMPARE} button", has_text="Take the alternative to the method card"
        )
        take.scroll_into_view_if_needed()
        take.click()
        page.wait_for_selector('[data-testid="fill-cycle-state"][data-state="DRAFT"]')
        assert _current_stage(page) == "METHOD"
        assert page.input_value(FILL_SELECT) == "PANEL_LIFT_V2"
        assert page.input_value(FILL_PREP) == "5" and page.input_value(FILL_LIMIT) == "60"
        assert page.locator('[data-testid="fill-cycle-from-comparison"]').count() == 1
        assert "per cut" in page.locator('[data-testid="fill-cycle-stored"]').inner_text().lower()
        assert [r for r in seen if r[0] in ("PUT", "DELETE", "PATCH")] == []
        assert _tree(scenario_dir) == before
        stored_fill = _api_call(stack, "GET", f"/scenarios/{sid}")[1]["mining"]["methodParameters"]
        assert "fillCycle" not in stored_fill
        # -- Apply method: the one way the mine changes -------------------------------- #
        listed = _apply_method(page)
        assert any("timeline" in item.lower() for item in listed), listed
        applied = _api_call(stack, "GET", f"/scenarios/{sid}")[1]["mining"]["methodParameters"]
        assert applied["fillCycle"] == {
            "mode": "PANEL_LIFT_V2",
            "preparationDaysPerCycle": 5.0,
            "maxCycleStrikeM": 60.0,
        }
        assert _api_call(stack, "GET", f"/scenarios/{sid}/design/timeline")[0] != 200
        # the planning economics are an input of the user: they are kept
        kept_economics = _api_call(stack, "GET", f"/scenarios/{sid}/analysis/economics-config")[1]
        assert kept_economics["configured"] is True
        assert (
            kept_economics["revision"]
            == answers_before["/analysis/playback"]["sources"]["economicsRevision"]
        )
        # -- regenerated: the schedule the comparison described, the same cuts -------- #
        _to_levels(stack, sid)
        for step in ("design/production", "network/generate", "design/timeline"):
            status, out = _api_call(stack, "POST", f"/scenarios/{sid}/{step}")
            assert status == 200 and out["status"] == "SUCCESS", (step, out)
        new_facts = _api_call(stack, "GET", f"/scenarios/{sid}/analysis/schedule-facts")[1]["facts"]
        new_playback = _api_call(stack, "GET", f"/scenarios/{sid}/analysis/playback")[1]
        assert new_facts["fillCycles"]["mode"] == "PANEL_LIFT_V2"
        assert new_facts["fillCycles"]["fillCycleCount"] == new_cycles
        assert new_facts["fillCycles"]["cutCount"] == cuts
        assert new_facts["milestones"]["endDay"] == pytest.approx(new_end, abs=1e-6)
        assert new_facts["taskCounts"]["STOPING"] == facts["taskCounts"]["STOPING"]
        for total in ("productionTonnes", "backfillM3", "cementedBackfillM3"):
            assert new_playback["totals"][total] == pytest.approx(
                playback["totals"][total], rel=1e-12
            ), total
        assert new_playback["totals"]["netCashflow"] == pytest.approx(
            other["economics"]["undiscountedNetCashflow"], abs=1e-4
        )
        # … and the page, opened again, shows the new schedule and only it
        _open_saved(page, stack["web"], name, "SCHEDULE", "DONE")
        page.click(VIEW.format("4D"))
        page.wait_for_selector(FOURD_AS_OF, timeout=JOB_TIMEOUT_MS)
        assert page.locator('[data-testid="fourd-other-schedule"]').count() == 0
        ended = _type_day(page, new_facts["milestones"]["endDay"])
        assert f"{new_end:,.1f}" in ended["whole"]["Schedule end"], ended["whole"]
        assert ended["rows"]["Production"] == ended["whole"]["Production"]
        assert page.locator(FOURD_CYCLES).count() == 1  # the per-panel cycle has its own row
        assert (
            script.rendering_problems(ended["rows"], _ledger_at(new_playback, ended["day"]), "USD")
            == []
        )
        assert errors == [], errors
        assert guard.problems() == []
    finally:
        context.close()


def _open_economics_editor(page: Any) -> None:
    """Analysis › Economics, down to the assumptions editor."""
    page.click('[data-testid="flow-graph"] [data-stage="ANALYSIS"]')
    page.wait_for_selector('[data-testid="analysis-center"]')
    tab = page.locator('[data-testid="analysis-center"] [role="tab"]', has_text="Economics")
    if tab.get_attribute("aria-selected") != "true":
        tab.click()
    editor = page.locator('[data-testid="economics-config-editor"]')
    editor.wait_for(timeout=JOB_TIMEOUT_MS)
    editor.scroll_into_view_if_needed()


def _save_economics(page: Any, sid: str) -> dict[str, Any]:
    """Press "Save assumptions" and return the document the server stored."""
    with page.expect_response(
        lambda r: (
            r.url.endswith(f"/scenarios/{sid}/analysis/economics-config")
            and r.request.method == "PUT"
        ),
        timeout=JOB_TIMEOUT_MS,
    ) as saved:
        page.locator(
            '[data-testid="economics-config-editor"] button', has_text="Save assumptions"
        ).click()
    assert saved.value.status == 200, saved.value.text()
    document: dict[str, Any] = saved.value.json()
    return document


def _back_to_4d(page: Any) -> None:
    """Leave the Analysis workspace for the scene, in the 4D view."""
    page.click('[data-testid="flow-graph"] [data-stage="SCHEDULE"]')
    page.wait_for_selector('[data-testid="analysis-center"]', state="detached")
    page.click(VIEW.format("4D"))
    page.wait_for_selector(f"{VIEW.format('4D')}[aria-pressed='true']")


def test_i08_saving_the_assumptions_changes_the_money_of_the_4d_card_and_nothing_else(
    chromium: Any, production: dict[str, Any], stack: dict[str, Any]
) -> None:
    """Acceptance C (I08) — a mine with a ramp mesh and NO planning economics:
    the 4D card shows its quantities, says once why no amount is shown (an
    absent amount is not a zero; a zero backfill IS shown as zero), and the
    excavated volume is there although no host-rock density makes tonnes of
    it. Saving assumptions puts the money of the same day on the card;
    saving other assumptions (another currency) replaces it, the card never
    shows an amount of the assumptions before — not while the new answer is
    on its way, and not when the answer of the old ones arrives after it.
    Nothing but the assumptions was written: no mesh was generated or loaded
    again, and Walk enters and moves afterwards."""
    name = "Acceptance economics mine"
    sid = _planned_mine(stack, name, economics=False)
    status, report = _api_call(stack, "POST", f"/scenarios/{sid}/design/tunnel?sync=true")
    assert status == 200 and report["status"] == "SUCCESS", report
    scenario_dir = stack["data_dir"] / "scenarios" / sid
    derived_before = _tree(scenario_dir / "derived")
    bare = _api_call(stack, "GET", f"/scenarios/{sid}/analysis/playback")[1]
    assert bare["economics"]["availability"] == "NOT_CONFIGURED"
    assert bare["developmentTonnes"]["status"] == "NOT_CONFIGURED"
    end = float(bare["endDay"])
    day = round(end * 0.8, 1)
    script = _collector()

    with _fresh_page(chromium, production) as (page, errors):
        seen = _api_requests(page)
        held = _HeldRequests(page, "GET", "/analysis/playback", first_only=True)
        _open_saved(page, production["web"], name, "SCHEDULE", "DONE")
        page.click(VIEW.format("4D"))
        page.wait_for_selector(FOURD_AS_OF, timeout=JOB_TIMEOUT_MS)
        # -- no assumptions: quantities, the reason once, no amount, no zero for it ---- #
        card = _type_day(page, day)
        assert "Planning economics is not configured." in card["noMoney"]
        for label in ("Cost", "Revenue", "Net cashflow (undiscounted)"):
            assert label not in card["rows"], card["rows"]
        assert "Net cashflow (undiscounted)" not in card["whole"]
        assert card["rows"]["Development tonnes"] == "NOT_CONFIGURED (no host-rock density)"
        reference = _ledger_at(bare, day)
        assert (reference["developmentExcavationM3"] or 0.0) > 0.0
        assert card["rows"]["Development"] == (
            f"{script.whole(reference['developmentLengthM'])} m · "
            f"{script.whole(reference['developmentExcavationM3'])} m³ excavated development rock"
        )
        assert card["rows"]["Production"] == f"{script.whole(reference['productionTonnes'])} t"
        assert card["rows"]["Backfill"] == "0 m³"  # Longhole: a real zero, shown as zero
        assert len(card["charts"]) == 2
        _assert_day_line(card, float(bare["startDay"]), end, "without assumptions")
        # -- the first assumptions: the money of the same day -------------------------- #
        _open_economics_editor(page)
        page.click('[data-testid="use-demo-assumptions"]')
        first = _save_economics(page, sid)
        code = first["config"]["currencyCode"]
        priced = _api_call(stack, "GET", f"/scenarios/{sid}/analysis/playback")[1]
        assert priced["sources"]["economicsRevision"] == first["revision"]
        # the answer for these assumptions is held back on its way to the card
        held.armed = True
        _back_to_4d(page)
        held.wait_parked(page)
        page.wait_for_timeout(SETTLE_MS)
        # … and until it arrives the card shows nothing of the mine without assumptions
        assert page.locator(FOURD_AS_OF).count() == 0
        assert page.locator('[data-testid="fourd-no-money"]').count() == 0
        assert page.evaluate(DAY_JS) == day  # the day that was left is the day that is back
        # -- other assumptions, saved while that answer is still on its way ------------ #
        _open_economics_editor(page)
        currency = page.locator(
            '[data-testid="economics-config-editor"] label', has_text="Currency code"
        ).locator("input")
        currency.fill("AUD")
        capital = page.locator(
            '[data-testid="economics-config-editor"] label', has_text="Initial capital"
        ).locator("input")
        capital.fill(str(int(first["config"]["initialCapitalCost"]) + 1_000_000))
        second = _save_economics(page, sid)
        assert second["config"]["currencyCode"] == "AUD" and second["revision"] != first["revision"]
        newest = _api_call(stack, "GET", f"/scenarios/{sid}/analysis/playback")[1]
        assert newest["sources"]["economicsRevision"] == second["revision"]
        _back_to_4d(page)
        page.wait_for_function(DAY_OF_CARD_JS, arg=day, timeout=JOB_TIMEOUT_MS)
        card = page.evaluate(FOURD_CARD_JS)
        assert card["noMoney"] is None
        assert script.rendering_problems(card["rows"], _ledger_at(newest, day), "AUD") == []
        assert len(card["charts"]) == 4
        # -- the answer of the assumptions before arrives now: it is not shown --------- #
        held.release(page)
        page.wait_for_timeout(SETTLE_MS)
        late = page.evaluate(FOURD_CARD_JS)
        assert late["rows"] == card["rows"], (late["rows"], card["rows"])
        assert code not in json.dumps(late["rows"]) and "AUD" in late["rows"]["Cost"]
        assert page.locator('[data-testid="fourd-other-economics"]').count() == 0
        assert len(late["charts"]) == 4
        _assert_day_line(late, float(bare["startDay"]), end, "with the newest assumptions")
        # the two sets of amounts really differ (the check above could not pass by chance)
        assert _ledger_at(priced, day)["cost"] != _ledger_at(newest, day)["cost"]
        # -- nothing but the assumptions was written; no mesh was made or loaded again - #
        assert _writes(seen) == [
            ("PUT", f"/scenarios/{sid}/analysis/economics-config"),
            ("PUT", f"/scenarios/{sid}/analysis/economics-config"),
        ], _writes(seen)
        assert len([r for r in seen if "mesh.glb" in r[1]]) == 1, [
            r for r in seen if "mesh" in r[1]
        ]
        assert _tree(scenario_dir / "derived") == derived_before
        # … and the physics of Walk start from the mesh that was there all along
        _scrub_to_last_day(page)
        page.click(VIEW.format("WALK"))
        spawn = _wait_walk_ready(page)
        start, walked = _walk_forward(page, 1200)
        assert start == spawn and walked["CH"] > start["CH"], (spawn, start, walked)
        page.click(VIEW.format("4D"))
        page.wait_for_selector(FOURD_AS_OF)
        assert _writes(seen)[2:] == [], _writes(seen)
        assert errors == [], errors


def test_i09_korean_and_a_narrow_window_keep_the_4d_controls_the_charts_and_the_reasons_readable(
    chromium: Any, production: dict[str, Any], fill_mine: dict[str, Any]
) -> None:
    """Acceptance (I09) — the production bundle in a narrow window, in Korean
    and in English: the 4D controls and the charts on the right can be
    reached and are not cut off, the page does not scroll sideways, the
    figures carry the reviewed Korean terms, the reason Walk is closed and
    the reason a comparison cannot be run can be read, a failed alternative
    says its cause — and no other host was asked for anything."""
    hangul = re.compile(r"[\uac00-\ud7a3]")
    with _session(chromium, production) as (page, errors, guard):
        page.set_viewport_size({"width": 1280, "height": 720})
        _open_saved(page, production["web"], fill_mine["name"], "SCHEDULE", "DONE")
        page.click(VIEW.format("4D"))
        page.wait_for_selector(FOURD_AS_OF, timeout=JOB_TIMEOUT_MS)
        english = _type_day(page, 400.0)

        def in_window(selector: str) -> bool:
            return bool(
                page.locator(selector).first.evaluate(
                    """el => {
                        const r = el.getBoundingClientRect()
                        return r.width > 0 && r.height > 0 && r.left >= 0 && r.top >= 0
                            && r.right <= window.innerWidth && r.bottom <= window.innerHeight
                    }"""
                )
            )

        def check_layout(where: str) -> None:
            sideways = page.evaluate(
                "document.documentElement.scrollWidth > document.documentElement.clientWidth"
            )
            assert not sideways, f"the page scrolls sideways {where}"
            for control in ("timeline-play", "timeline-loop", "timeline-day", "timeline-day-input"):
                assert in_window(f'[data-testid="{control}"]'), f"{control} is out of reach {where}"
            figures = page.locator(FOURD_CHART)
            assert figures.count() == 4, where
            for index in range(4):
                figures.nth(index).scroll_into_view_if_needed()
                assert in_window(f"{FOURD_CHART} >> nth={index}"), (
                    f"chart {index} is cut off {where}"
                )
            page.locator(FOURD_AS_OF).scroll_into_view_if_needed()

        check_layout("in English at 1280 by 720")
        # -- Korean: the same figures under the reviewed terms ------------------------ #
        page.click('[data-testid="locale-switch"] [data-locale="ko"]')
        page.wait_for_function(
            """() => {
                const el = document.querySelector('[data-testid="fourd-as-of"]')
                return el !== null && /[\\uac00-\\ud7a3]/.test(el.innerText)
            }"""
        )
        korean = page.evaluate(FOURD_CARD_JS)
        assert korean["day"] == english["day"]
        assert "일까지" in korean["heading"], korean["heading"]
        for term, source in (("비용", "Cost"), ("수익", "Revenue")):
            assert korean["rows"][term] == english["rows"][source], (term, korean["rows"])
        # the backfill row is a sentence in each language; its figure is the same
        assert korean["rows"]["충전"].split("(")[0].strip() == (
            english["rows"]["Backfill"].split("(")[0].strip()
        ), korean["rows"]
        assert korean["rows"]["생산"] == english["rows"]["Production"]
        net = [k for k in korean["rows"] if "순현금흐름" in k]
        assert len(net) == 1
        assert korean["rows"][net[0]] == english["rows"]["Net cashflow (undiscounted)"]
        check_layout("in Korean at 1280 by 720")
        page.set_viewport_size({"width": 1100, "height": 700})
        page.wait_for_timeout(SETTLE_MS)
        check_layout("in Korean at 1100 by 700")
        # -- why Walk is closed, in Korean -------------------------------------------- #
        field = page.locator(DAY_FIELD)
        field.fill("0")
        field.press("Enter")
        blocked = page.locator(WALK_BLOCKED)
        blocked.wait_for()
        assert page.locator(VIEW.format("WALK")).is_disabled()
        # (this mine has no ramp mesh: the reason is that, whatever the day)
        assert blocked.get_attribute("data-reason"), blocked.inner_text()
        assert hangul.search(blocked.inner_text()), blocked.inner_text()
        # -- why a comparison cannot be run, and why an alternative failed ------------ #
        page.click('[data-testid="flow-graph"] [data-stage="ANALYSIS"]')
        page.wait_for_selector('[data-testid="analysis-center"]')
        page.click('[data-testid="analysis-center"] [role="tab"][id$="SCHEDULE"]')
        section = page.locator(FILL_COMPARE)
        section.wait_for(timeout=JOB_TIMEOUT_MS)
        section.scroll_into_view_if_needed()
        compare = section.locator('button[data-variant="primary"]')
        assert compare.is_disabled()
        note = page.locator('[data-testid="fill-compare-input-note"]').inner_text()
        assert hangul.search(note), note
        assert hangul.search(page.locator('[data-testid="schedule-milestones"]').inner_text())
        page.fill('[data-testid="fill-compare-preparationDaysPerCycle"]', "5")
        page.fill('[data-testid="fill-compare-maxCycleStrikeM"]', "30")
        compare.click()
        page.wait_for_selector(
            f'{FILL_COMPARE_RESULT}[data-outcome="ALTERNATIVE_FAILED"]', timeout=JOB_TIMEOUT_MS
        )
        failed = page.locator('[data-testid="fill-compare-failed"]').inner_text()
        assert "FILL_CYCLE_STRIKE_LIMIT_EXCEEDED" in failed and hangul.search(failed), failed
        # -- back in English: the same place, the same words as the wide window ------- #
        page.click('[data-testid="locale-switch"] [data-locale="en"]')
        page.wait_for_function(
            """() => {
                const el = document.querySelector('[data-testid="fill-compare-input-note"]')
                return el !== null && !/[\\uac00-\\ud7a3]/.test(el.innerText)
            }"""
        )
        assert (
            "FILL_CYCLE_STRIKE_LIMIT_EXCEEDED"
            in page.locator('[data-testid="fill-compare-failed"]').inner_text()
        )
        assert errors == [], errors
        assert guard.problems() == []


#: record what the development-mesh card says, every change of it, until told otherwise
MESH_RECORDER_JS = """() => {
    if (window.__meshTimer) clearInterval(window.__meshTimer)
    window.__meshSeen = []
    let last = ''
    window.__meshTimer = setInterval(() => {
        const card = document.querySelector('[data-testid="development-mesh-state"]')
        const q = (id) => (card === null ? null : card.querySelector(`[data-testid="${id}"]`))
        const job = q('job-progress')
        const scene = q('mesh-scene-state')
        const row = {
            state: job ? job.dataset.jobState : null,
            kind: job ? job.dataset.jobKind : null,
            step: job ? job.dataset.jobStep : null,
            percent: job
                ? job.querySelector('[data-testid="job-progress-percent"]').textContent
                : null,
            submitting: q('job-submitting') !== null,
            awaiting: q('job-awaiting-status') !== null,
            scene: scene ? scene.dataset.meshSceneTone : null,
        }
        const now = JSON.stringify(row)
        if (now !== last) {
            window.__meshSeen.push(row)
            last = now
        }
    }, 25)
}"""
MESH_SHOWN = f'{DEV_MESH_STATE} [data-testid="mesh-scene-state"][data-mesh-scene-tone="ok"]'
MESH_RUNNING = f'{DEV_MESH_STATE} [data-testid="job-progress"][data-job-state="RUNNING"]'


def _open_in_app(page: Any, name: str, sid: str, stage: str, glyph: str) -> None:
    """Open another saved mine INSIDE the running application (no reload)."""
    page.click('header button:has-text("File")')
    page.click('[role="menu"] [role="menuitem"]:has-text("Open…")')
    with page.expect_response(
        lambda r: f"/scenarios/{sid}/scene" in r.url and r.status == 200, timeout=JOB_TIMEOUT_MS
    ):
        page.locator('[role="menu"] ul [role="menuitem"]', has_text=name).first.click()
    _wait_glyph(page, stage, glyph)


def _go_to_stage(page: Any, stage: str) -> None:
    page.click(f'[data-testid="flow-graph"] [data-stage="{stage}"]')
    page.wait_for_selector(
        f'[data-testid="flow-graph"] [data-stage="{stage}"][aria-current="step"]'
    )


def _mesh_button_says(page: Any, text: str, *, enabled: bool) -> Any:
    """The development-mesh button once it carries ``text`` (its lettering is
    upper-cased by its style) and is enabled / disabled as stated."""
    button = _controls(page, "development mesh").first
    page.wait_for_function(
        """([text, enabled]) => {
            const found = [...document.querySelectorAll('[data-testid="controls-host"] button')]
                .find((b) => b.textContent.toLowerCase().includes('development mesh'))
            return found !== undefined && found.textContent.trim().toLowerCase() === text
                && found.disabled === !enabled
        }""",
        arg=[text, enabled],
        timeout=JOB_TIMEOUT_MS,
    )
    return button


def test_i01_i02_a_mesh_job_is_followed_while_4d_plays_and_is_never_doubled_or_mistaken(
    chromium: Any, production: dict[str, Any], stack: dict[str, Any], walk_mine: dict[str, Any]
) -> None:
    """Acceptance A1 (I01, I02) in a real browser, on the production bundle.

    I01 — the level development mesh is generated WHILE the 4D schedule
    plays: the card names the job and its steps in their order, a running
    step never reads 100 %, the schedule plays on, and the scene says the
    mesh is loaded only after the server finished — the file it loads is the
    one the server's report names. On the last day Walk enters and moves, and
    leaving it returns to that day with the same figures and charts.

    I02 — a submission that is slow says so and shows nothing of the job
    before it; a status check that does not answer is said, is not taken for
    an end or a failure of the job, and leaves no free button; another mine
    opened meanwhile shows nothing of this job and keeps its own analysis;
    back, the mine shows what the server published; a submission the network
    refuses is said and can be repeated. Every click was one job: the server
    ran them one after the other, and the analysis of the mine is unchanged."""
    name = "Acceptance mesh mine"
    sid = _planned_mine(stack, name)
    status, report = _api_call(stack, "POST", f"/scenarios/{sid}/design/tunnel?sync=true")
    assert status == 200 and report["status"] == "SUCCESS", report
    analysis_before = _api_call(stack, "GET", f"/scenarios/{sid}/analysis")[1]
    timeline = _api_call(stack, "GET", f"/scenarios/{sid}/design/timeline")[1]
    start_day, end_day = float(timeline["startDay"]), float(timeline["endDay"])
    post = ("POST", f"/scenarios/{sid}{DEV_MESH_PATH}")
    other_sid = walk_mine["sid"]

    with _fresh_page(chromium, production) as (page, errors):
        seen = _api_requests(page)
        held_post = _HeldRequests(page, "POST", DEV_MESH_PATH)
        _open_saved(page, production["web"], name, "SCHEDULE", "DONE")
        page.click(VIEW.format("4D"))
        page.wait_for_selector(FOURD_AS_OF, timeout=JOB_TIMEOUT_MS)
        page.click('[data-testid="timeline-play"]')
        page.wait_for_function(f"() => ({DAY_JS})() > 0")
        # -- I01: generate while the schedule plays ----------------------------------- #
        _go_to_stage(page, "EXCAVATION")
        assert _pressed_view(page) == "4D"
        button = _mesh_button_says(page, "generate development mesh", enabled=True)
        assert page.locator(DEV_MESH_STATE).count() == 0  # nothing was generated yet
        page.evaluate(MESH_RECORDER_JS)
        day_before = page.evaluate(DAY_JS)
        button.click()
        page.wait_for_selector(MESH_RUNNING, timeout=JOB_TIMEOUT_MS)
        assert button.is_disabled()
        page.wait_for_selector(MESH_SHOWN, timeout=JOB_TIMEOUT_MS)
        assert page.evaluate(DAY_JS) > day_before, "the schedule stopped while the job ran"
        rows = page.evaluate("window.__meshSeen")
        jobs = [r for r in rows if r["state"] is not None]
        assert jobs and {r["kind"] for r in jobs} == {"DEVELOPMENT_MESH"}, rows
        assert "FAILED" not in {r["state"] for r in jobs}, rows
        running = [r for r in jobs if r["state"] == "RUNNING"]
        assert running, rows
        # the steps that were seen are in the job's order (how many of them a status
        # check every 400 ms happens to see is not a property of the job: the server's
        # own record of every job is read at the end of this test)
        steps = [MESH_STEP_ORDER.index(r["step"]) for r in running]
        assert steps == sorted(steps) and min(steps) >= 1, [r["step"] for r in running]
        assert all(r["percent"] != "100 %" for r in running), running
        # the scene says "loaded" only after the last word of the job
        shown = [i for i, r in enumerate(rows) if r["scene"] == "ok"]
        last_job = max(i for i, r in enumerate(rows) if r["state"] is not None)
        assert shown and shown[0] > last_job, rows
        _wait_glyph(page, "EXCAVATION", "DONE")
        _mesh_button_says(page, "regenerate development mesh", enabled=True)
        assert [r for r in seen if r == post] == [post]
        # the file the scene loaded is the one the server's report names
        scene = _api_call(stack, "GET", f"/scenarios/{sid}/scene")[1]
        assert scene["developmentMesh"]["status"] == "SUCCESS"
        loaded = [r[1] for r in seen if "/design/development-mesh/mesh.glb" in r[1]]
        assert len(loaded) == 1, loaded
        assert scene["developmentMesh"]["meshUrl"].endswith(loaded[0]), (scene, loaded)
        # -- 3D, the last day, Walk, and back ------------------------------------------ #
        play = page.locator('[data-testid="timeline-play"]')
        if play.inner_text().strip().lower() == "pause":
            play.click()
        page.click(VIEW.format("3D"))
        page.wait_for_selector(f"{VIEW.format('3D')}[aria-pressed='true']")
        page.click(VIEW.format("4D"))
        page.wait_for_selector('[data-testid="timeline-day"]')
        _scrub_to_last_day(page)
        last = page.evaluate(DAY_JS)
        assert last == round(end_day, 1)
        page.wait_for_function(DAY_OF_CARD_JS, arg=end_day)
        at_the_end = page.evaluate(FOURD_CARD_JS)
        assert len(at_the_end["charts"]) == 4
        page.click(VIEW.format("WALK"))
        spawn = _wait_walk_ready(page)
        before, walked = _walk_forward(page, 1500)
        assert before == spawn and walked["CH"] > before["CH"], (spawn, before, walked)
        page.click(VIEW.format("4D"))
        page.wait_for_selector(FOURD_AS_OF)
        assert page.evaluate(DAY_JS) == last
        page.wait_for_selector(
            f"{FOURD_CHART} .recharts-cartesian-grid-vertical line", state="attached"
        )
        back = page.evaluate(FOURD_CARD_JS)
        assert back["day"] == at_the_end["day"] and back["rows"] == at_the_end["rows"]
        assert [c["title"] for c in back["charts"]] == [c["title"] for c in at_the_end["charts"]]
        _assert_day_line(back, start_day, end_day, "back from Walk")
        # -- I02: a slow submission says so, and shows nothing of the job before ------- #
        _go_to_stage(page, "EXCAVATION")
        button = _mesh_button_says(page, "regenerate development mesh", enabled=True)
        held_post.armed = True
        button.click()
        held_post.wait_parked(page)
        state = page.locator(DEV_MESH_STATE)
        state.locator('[data-testid="job-submitting"]').wait_for()
        _mesh_button_says(page, "sweeping development mesh…", enabled=False)
        assert state.locator('[data-testid="job-progress"]').count() == 0
        assert "finished" not in state.inner_text().lower()
        # -- the status check does not answer: said; not an end, not a failure --------- #
        polls = {"refused": True}
        page.route(
            re.compile(r"/api/v1/jobs/[0-9a-f]+$"),
            lambda route: route.abort() if polls["refused"] else route.continue_(),
        )
        held_post.release(page)
        state.locator('[data-testid="job-awaiting-status"]').wait_for()
        state.locator('[data-testid="job-progress-poll-failing"]').wait_for(timeout=60_000)
        said = state.inner_text()
        assert "it may still be running" in said, said
        assert "finished" not in said.lower() and "failed" not in said.lower(), said
        _mesh_button_says(page, "sweeping development mesh…", enabled=False)
        assert [r for r in seen if r == post] == [post, post]
        # -- another mine, opened meanwhile: nothing of this job, its own analysis ----- #
        _open_in_app(page, walk_mine["name"], other_sid, "SCHEDULE", "DONE")
        _go_to_stage(page, "EXCAVATION")
        _mesh_button_says(page, "generate development mesh", enabled=True)
        assert page.locator(DEV_MESH_STATE).count() == 0
        with page.expect_response(
            lambda r: r.url.endswith(f"/scenarios/{other_sid}/analysis") and r.status == 200,
            timeout=JOB_TIMEOUT_MS,
        ):
            page.click('[data-testid="flow-graph"] [data-stage="ANALYSIS"]')
        page.wait_for_selector('[data-testid="analysis-center"]')
        assert page.locator('[data-testid="analysis-error"]').count() == 0
        assert [r for r in seen if r[0] != "GET" and other_sid in r[1]] == []
        assert [r for r in seen if other_sid in r[1] and "development-mesh/mesh.glb" in r[1]] == []
        # -- back: what the server published, and nothing submitted twice -------------- #
        polls["refused"] = False
        _open_in_app(page, name, sid, "SCHEDULE", "DONE")
        _go_to_stage(page, "EXCAVATION")
        button = _mesh_button_says(page, "regenerate development mesh", enabled=True)
        assert page.locator(f'{DEV_MESH_STATE} [data-testid="job-awaiting-status"]').count() == 0
        assert page.locator(f'{DEV_MESH_STATE} [data-testid="job-lost"]').count() == 0
        assert [r for r in seen if r == post] == [post, post]
        # -- a submission the network refuses: said, free again, repeated once --------- #
        network = {"refused": True}
        page.route(
            re.compile(re.escape(DEV_MESH_PATH) + "$"),
            lambda route: (
                route.abort()
                if network["refused"] and route.request.method == "POST"
                else route.fallback()
            ),
        )
        button.click()
        alert = page.locator('[data-testid="controls-host"] [role="alert"]').first
        alert.wait_for()
        assert alert.inner_text().strip()
        _mesh_button_says(page, "regenerate development mesh", enabled=True)
        assert page.locator(f'{DEV_MESH_STATE} [data-testid="job-progress"]').count() == 0
        network["refused"] = False
        button.click()
        page.wait_for_selector(MESH_RUNNING, timeout=JOB_TIMEOUT_MS)
        _mesh_button_says(page, "sweeping development mesh…", enabled=False)
        _mesh_button_says(page, "regenerate development mesh", enabled=True)
        page.wait_for_selector(MESH_SHOWN, timeout=JOB_TIMEOUT_MS)
        assert [r for r in seen if r == post] == [post, post, post, post]
        assert errors == [], errors
    # every click that reached the server was one job, and they never overlapped
    status, listed = _api_call(stack, "GET", f"/jobs?scenario_id={sid}")
    assert status == 200, listed
    mesh_jobs = sorted(
        (j for j in listed if j["kind"] == "DEVELOPMENT_MESH"), key=lambda j: j["startedAt"]
    )
    assert [j["status"] for j in mesh_jobs] == ["SUCCEEDED"] * 3, mesh_jobs
    # each went through its steps to the last one, and says so
    for job in mesh_jobs:
        progress = job["progress"]
        assert progress["step"] == MESH_STEP_ORDER[-1], progress
        assert progress["step_index"] == progress["step_count"] == len(MESH_STEP_ORDER) - 1
    for earlier, later in itertools.pairwise(mesh_jobs):
        assert later["startedAt"] >= earlier["finishedAt"], (earlier, later)
    # the analysis of the mine is what it was before any of it
    assert _api_call(stack, "GET", f"/scenarios/{sid}/analysis")[1] == analysis_before


# --------------------------------------------------------------------------- #
# PR #73 independent review — R1 (the day field) and R2 (a comparison left behind)
# --------------------------------------------------------------------------- #
def _day_lines(card: dict[str, Any]) -> list[float]:
    return [round(chart["line"] - chart["grid"][0], 2) for chart in card["charts"]]


def test_review73_r1_the_day_field_writes_a_day_only_when_one_was_typed_and_confirmed(
    chromium: Any, production: dict[str, Any], stack: dict[str, Any], fill_mine: dict[str, Any]
) -> None:
    """PR #73 review R1 — in a real browser, on the production bundle. The day
    field shows the day with one decimal. Entering it and leaving it WITHOUT
    typing used to write that rounded text back as the day (the schedule's
    last day became a day just before it, and the cumulative amounts moved),
    and Escape used to confirm what had been typed. Now: a day is written
    only when one was typed — by Enter, or by leaving the field — and once;
    Escape and an unedited visit write nothing. Held on the day the card is
    read at, the day line of all four charts and the amounts, not on the
    text of the field alone."""
    script = _collector()
    sid = fill_mine["sid"]
    playback = _api_call(stack, "GET", f"/scenarios/{sid}/analysis/playback")[1]
    timeline = _api_call(stack, "GET", f"/scenarios/{sid}/design/timeline")[1]
    start, end = float(timeline["startDay"]), float(timeline["endDay"])
    currency = playback["economics"]["currencyCode"]

    with _fresh_page(chromium, production) as (page, errors):
        _open_saved(page, production["web"], fill_mine["name"], "SCHEDULE", "DONE")
        page.click(VIEW.format("4D"))
        page.wait_for_selector(FOURD_AS_OF, timeout=JOB_TIMEOUT_MS)
        page.wait_for_selector(
            f"{FOURD_CHART} .recharts-cartesian-grid-vertical line", state="attached"
        )
        field = page.locator(DAY_FIELD)

        def shown() -> dict[str, Any]:
            page.wait_for_timeout(SETTLE_MS)  # a wrong day is given the time to show up
            card: dict[str, Any] = page.evaluate(FOURD_CARD_JS)
            assert len(card["charts"]) == 4
            _assert_day_line(card, start, end, f"day {card['day']}")
            assert (
                script.rendering_problems(card["rows"], _ledger_at(playback, card["day"]), currency)
                == []
            ), card["day"]
            return card

        def visit_without_typing() -> None:
            field.click()  # the text is selected, nothing is typed
            assert page.evaluate("document.activeElement.dataset.testid") == "timeline-day-input"
            page.keyboard.press("Tab")
            assert page.evaluate("document.activeElement.dataset.testid") != "timeline-day-input"

        # -- a day with more decimals than the field shows: written as typed ---------- #
        typed = _type_day(page, 450.26)
        assert typed["day"] == 450.26 and field.input_value() == "450.3"
        before = shown()
        # … and a visit of the field without typing leaves it what it is
        visit_without_typing()
        after = shown()
        assert after["day"] == 450.26, "an unedited visit of the day field moved the day"
        assert after["rows"] == before["rows"] and _day_lines(after) == _day_lines(before)
        assert field.input_value() == "450.3"
        # -- Escape drops what was typed ------------------------------------------------ #
        assert _type_day(page, 450.0)["day"] == 450.0
        kept = shown()
        field.click()
        field.fill("650")
        page.keyboard.press("Escape")
        assert page.evaluate("document.activeElement.dataset.testid") != "timeline-day-input"
        dropped = shown()
        assert dropped["day"] == 450.0, "Escape confirmed the day that was typed"
        assert dropped["rows"] == kept["rows"] and _day_lines(dropped) == _day_lines(kept)
        assert field.input_value() == "450.0"
        # Escape on an unedited field, and text that is no day, write nothing either
        field.click()
        page.keyboard.press("Escape")
        field.click()
        field.fill("soon")
        page.keyboard.press("Enter")
        assert shown()["day"] == 450.0 and field.input_value() == "450.0"
        # -- Enter confirms, once; leaving the field afterwards adds nothing ----------- #
        field.click()
        field.fill("650.75")
        page.keyboard.press("Enter")
        page.wait_for_function(DAY_OF_CARD_JS, arg=650.75)
        assert shown()["day"] == 650.75 and field.input_value() == "650.8"
        # -- leaving the field confirms a typed day as well ----------------------------- #
        field.click()
        field.fill("700.5")
        page.keyboard.press("Tab")
        page.wait_for_function(DAY_OF_CARD_JS, arg=700.5)
        assert shown()["day"] == 700.5
        # -- the last day: a visit without typing keeps the schedule's own end --------- #
        # (the slider at its maximum: the end day itself, with all its decimals)
        page.evaluate(
            """() => {
                const el = document.querySelector('[data-testid="timeline-day"]')
                const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set
                set.call(el, el.max)
                el.dispatchEvent(new Event('input', { bubbles: true }))
                el.dispatchEvent(new Event('change', { bubbles: true }))
            }"""
        )
        page.wait_for_function(DAY_OF_CARD_JS, arg=end)
        last = shown()
        visit_without_typing()
        still = shown()
        assert still["day"] == end, (still["day"], end)
        assert still["rows"] == last["rows"] and _day_lines(still) == _day_lines(last)
        net = "Net cashflow (undiscounted)"
        assert still["rows"][net] == still["whole"][net]
        assert still["rows"][net] == f"{currency} {script.whole(playback['totals']['netCashflow'])}"
        assert still["charts"][0]["line"] == pytest.approx(still["charts"][0]["grid"][-1], abs=1.0)
        # the day before the end, typed with its decimals, is that day and not the end
        almost = _type_day(page, end - 0.04)
        assert almost["day"] == pytest.approx(end - 0.04, abs=1e-9)
        visit_without_typing()
        assert shown()["day"] == pytest.approx(end - 0.04, abs=1e-9)
        assert errors == [], errors


def _open_schedule_tab(page: Any) -> Any:
    """Analysis › Schedule of the open mine; the fill-cycle comparison section."""
    page.click('[data-testid="flow-graph"] [data-stage="ANALYSIS"]')
    page.wait_for_selector('[data-testid="analysis-center"]')
    tab = page.locator('[data-testid="analysis-center"] [role="tab"][id$="SCHEDULE"]')
    if tab.get_attribute("aria-selected") != "true":
        tab.click()
    section = page.locator(FILL_COMPARE)
    section.wait_for(timeout=JOB_TIMEOUT_MS)
    section.scroll_into_view_if_needed()
    return section


def test_review73_r2_a_comparison_left_behind_is_cleared_and_can_be_asked_again(
    chromium: Any,
    production: dict[str, Any],
    stack: dict[str, Any],
    fill_mine: dict[str, Any],
    experiment_mine: dict[str, Any],
) -> None:
    """PR #73 review R2 — in a real browser. A comparison is being computed
    (its request HELD) and the reader goes to another Analysis tab: the
    request is given up. Back on the Schedule tab nothing is "being compared"
    any more — it used to stay so for good, with the button closed — the
    numbers that were typed are still there, and the comparison can be asked
    again at once. The same through Cancel, and through opening another mine
    while a request is on its way: that mine shows nothing of it, and this
    one, opened again, starts from nothing. Every request sent is counted;
    none of them writes."""
    sid = fill_mine["sid"]
    before = _tree(fill_mine["dir"])
    pending = '[data-testid="fill-compare-pending"]'
    prep = '[data-testid="fill-compare-preparationDaysPerCycle"]'
    strike = '[data-testid="fill-compare-maxCycleStrikeM"]'
    post = ("POST", f"/scenarios/{sid}{FILL_COMPARE_PATH}")

    with _fresh_page(chromium, production) as (page, errors):
        seen = _api_requests(page)
        held = _HeldRequests(page, "POST", FILL_COMPARE_PATH)
        _open_saved(page, production["web"], fill_mine["name"], "SCHEDULE", "DONE")
        section = _open_schedule_tab(page)
        compare = section.locator('button[data-variant="primary"]')

        def leave_and_come_back() -> None:
            page.click('[data-testid="analysis-center"] [role="tab"][id$="OVERVIEW"]')
            page.wait_for_selector(FILL_COMPARE, state="detached")
            page.click('[data-testid="analysis-center"] [role="tab"][id$="SCHEDULE"]')
            section.wait_for(timeout=JOB_TIMEOUT_MS)
            page.wait_for_timeout(SETTLE_MS)  # a state that is wrong is given time to show

        # -- a request on its way, and the tab is left ---------------------------------- #
        page.fill(prep, "5")
        page.fill(strike, "60")
        held.armed = True
        compare.click()
        held.wait_parked(page)
        page.wait_for_selector(pending)
        assert compare.is_disabled()
        leave_and_come_back()
        assert page.locator(pending).count() == 0, "a comparison nobody waits for is still pending"
        assert (
            compare.is_enabled() and compare.inner_text().strip().lower() == "compare fill cycles"
        )
        assert page.locator(FILL_COMPARE_RESULT).count() == 0
        assert page.locator('[data-testid="fill-compare-error"]').count() == 0
        # the numbers that were typed are this mine's draft: kept
        assert page.input_value(prep) == "5" and page.input_value(strike) == "60"
        assert [r for r in seen if r == post] == [post]
        # -- asked again at once: a new request, and its answer ------------------------- #
        held.release(page)  # the request that was given up has nothing to deliver
        answer = _compare(page, "5", "60")
        assert answer.status == 200
        page.wait_for_selector(f'{FILL_COMPARE_RESULT}[data-outcome="COMPARED"]')
        assert page.locator(pending).count() == 0
        assert [r for r in seen if r == post] == [post, post]
        # the answer stays through a visit of another tab (nothing was on its way)
        leave_and_come_back()
        assert page.locator(FILL_COMPARE_RESULT).get_attribute("data-outcome") == "COMPARED"
        assert page.locator('[data-testid="fill-compare-stale"]').count() == 0
        # -- Cancel is the same clean-up ------------------------------------------------ #
        held.armed = True
        page.fill(prep, "4")
        compare.click()
        held.wait_parked(page)
        page.wait_for_selector(pending)
        section.locator("button", has_text="Cancel").click()
        page.wait_for_selector(pending, state="detached")
        held.release(page)
        assert compare.is_enabled()
        assert page.locator(FILL_COMPARE_RESULT).get_attribute("data-outcome") == "COMPARED"
        assert page.locator('[data-testid="fill-compare-stale"]').count() == 1  # 5 d, not 4 d
        # -- another mine opened while a request is on its way -------------------------- #
        held.armed = True
        compare.click()
        held.wait_parked(page)
        page.wait_for_selector(pending)
        _open_in_app(page, experiment_mine["name"], experiment_mine["sid"], "SCHEDULE", "DONE")
        page.wait_for_selector('[data-testid="analysis-center"]', state="detached")
        held.release(page)
        page.click('[data-testid="flow-graph"] [data-stage="ANALYSIS"]')
        page.wait_for_selector('[data-testid="analysis-center"]')
        page.click('[data-testid="analysis-center"] [role="tab"][id$="SCHEDULE"]')
        page.wait_for_selector('[data-testid="schedule-facts"]', timeout=JOB_TIMEOUT_MS)
        page.wait_for_timeout(SETTLE_MS)
        assert page.locator(FILL_COMPARE).count() == 0  # a Longhole mine has no fill cycle
        assert page.locator(pending).count() == 0
        # … and this mine, opened again, starts from nothing: no request, no answer, no draft
        _open_in_app(page, fill_mine["name"], sid, "SCHEDULE", "DONE")
        section = _open_schedule_tab(page)
        page.wait_for_timeout(SETTLE_MS)
        compare = section.locator('button[data-variant="primary"]')
        assert page.locator(pending).count() == 0
        assert page.locator(FILL_COMPARE_RESULT).count() == 0
        assert page.input_value(prep) == "" and page.input_value(strike) == ""
        assert compare.is_disabled()
        # it can be compared here again
        assert _compare(page, "5", "60").status == 200
        page.wait_for_selector(f'{FILL_COMPARE_RESULT}[data-outcome="COMPARED"]')
        # five requests were sent — one per click — and nothing else was written
        assert _writes(seen) == [post] * 5, _writes(seen)
        assert errors == [], errors
    assert _tree(fill_mine["dir"]) == before


# --------------------------------------------------------------------------- #
# PR #73 manual acceptance follow-up — Walk under React's StrictMode
# --------------------------------------------------------------------------- #
#: the character controllers that exist right now (`characterController.ts`):
#: one while a body is in Walk, none outside it
WALK_CONTROLLERS_JS = """() => Number(document
    .querySelector('[data-testid="view-switcher"]').getAttribute('data-walk-controllers'))"""
#: an entry that is not ready after this long is not slow, it is stuck
WALK_ENTRY_LIMIT_MS = 120_000


@pytest.mark.parametrize("bundle", ["dev", "production"])
def test_followup73_walk_is_entered_and_moves_on_the_dev_server_and_in_the_production_bundle(
    chromium: Any,
    stack: dict[str, Any],
    production: dict[str, Any],
    walk_mine: dict[str, Any],
    bundle: str,
) -> None:
    """PR #73 manual acceptance follow-up (A2) — in a real browser, on BOTH
    ways the application is served. The development server runs React's
    StrictMode, which sets up, cleans up and sets up again the effects of a
    component that mounts: the Walk body's character controller was made
    while rendering and given back by an effect's cleanup, so on the
    development server every physics step called a controller that was gone
    ("Cannot read properties of undefined (reading 'computeColliderMovement')")
    and the entry stayed at "Placing the body at the start point" for good.
    The production bundle has no such second pass and never showed it — which
    is why the Walk tests, all on the production bundle, passed.

    Held here, on each: from 3D the entry becomes ready and a key held since
    before it moves nothing; a new press moves the body and a release stops
    it; each navigation mode is entered and moves; three more entries each
    start at the start point and move; from a day of the 4D schedule Walk is
    entered, walked and left for the same day. At every point there is one
    character controller while a body is in Walk and none outside it, and not
    one error of the page — an error alone fails the test."""
    web = stack["web"] if bundle == "dev" else production["web"]
    context = chromium.new_context(viewport={"width": 1600, "height": 950})
    guard = _ExternalGuard(context, (web, stack["api"]))
    context.add_init_script("try { localStorage.setItem('minegen.locale', 'en') } catch (e) {}")
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on(
        "console",
        lambda m: errors.append(f"console: {m.text}") if "[walk]" in m.text else None,
    )

    def controllers() -> int:
        return int(page.evaluate(WALK_CONTROLLERS_JS))

    def enter_walk() -> dict[str, int]:
        page.click(VIEW.format("WALK"))
        try:
            page.wait_for_selector(WALK_IS_READY, timeout=WALK_ENTRY_LIMIT_MS)
        except playwright.TimeoutError as e:
            stage = page.locator(WALK_PREPARING)
            raise AssertionError(
                f"Walk was not ready after {WALK_ENTRY_LIMIT_MS // 1000} s on the {bundle} "
                f"bundle; stage = "
                f"{stage.get_attribute('data-walk-stage') if stage.count() else None}; "
                f"{len(errors)} page error(s), the first: {errors[:1]}"
            ) from e
        page.wait_for_function(WALK_READOUT_JS)
        place = _walk_place(page)
        assert place is not None
        assert page.locator(WALK_FAILED).count() == 0
        assert controllers() == 1, "a body in Walk has exactly one character controller"
        return place

    def leave_walk(view: str) -> None:
        page.click(VIEW.format(view))
        page.wait_for_selector(f"{VIEW.format(view)}[aria-pressed='true']")
        assert page.locator(WALK_HUD).count() == 0
        assert controllers() == 0, "a character controller outlived its Walk entry"

    try:
        _open_saved(page, web, walk_mine["name"], "SCHEDULE", "DONE")
        page.wait_for_selector(f"{VIEW.format('WALK')}:enabled")
        assert controllers() == 0
        # -- from 3D: a key that is down before the entry is ready moves nothing -------- #
        page.keyboard.down("KeyW")
        spawn = enter_walk()
        _hold_key(page, "KeyW", SETTLE_MS, press=False)
        assert _walk_place(page) == spawn, "a key held from before the entry was ready moved it"
        held = page.locator(WALK_HELD_KEYS)
        held.wait_for()
        page.keyboard.up("KeyW")
        held.wait_for(state="detached")
        assert _walk_at_rest(page) == spawn
        # -- a new press moves the body, a release stops it ----------------------------- #
        start, walked = _walk_forward(page)
        assert start == spawn
        assert walked["CH"] >= start["CH"] + 3, (start, walked)
        page.wait_for_timeout(SETTLE_MS)
        assert _walk_place(page) == walked, "the body kept moving after the key was released"
        # -- every navigation mode: its own body and controller, and it moves ----------- #
        for key, label in (("Digit2", "Vehicle"), ("Digit3", "Drone"), ("Digit1", "Person")):
            page.keyboard.press(key)
            page.locator(f'{WALK_HUD} button[aria-pressed="true"]', has_text=label).wait_for()
            before = _walk_at_rest(page)
            assert controllers() == 1, f"{label}: the controller of the body before it is left"
            _hold_key(page, "KeyW", 1600)
            page.keyboard.up("KeyW")
            after = _walk_at_rest(page)
            assert after["CH"] > before["CH"], (label, before, after)
            assert page.locator(WALK_FAILED).count() == 0
        # -- three more entries: each starts at the start point and moves ---------------- #
        for _ in range(3):
            leave_walk("3D")
            again = enter_walk()
            assert again == spawn, (again, spawn)
            start, walked = _walk_forward(page, 1200)
            assert walked["CH"] > start["CH"], (start, walked)
        leave_walk("3D")
        # -- from a day of the 4D schedule, and back to that day ------------------------- #
        page.click(VIEW.format("4D"))
        page.wait_for_selector('[data-testid="timeline-day"]')
        _scrub_to_last_day(page)
        last = page.evaluate(DAY_JS)
        enter_walk()
        assert f"Day {last:.1f}" in page.locator(WALK_HUD).inner_text()
        start, walked = _walk_forward(page, 1200)
        assert walked["CH"] > start["CH"], (start, walked)
        leave_walk("4D")
        page.wait_for_selector('[data-testid="timeline-day"]')
        assert page.evaluate(DAY_JS) == last
        page.wait_for_timeout(SETTLE_MS)
        assert page.evaluate(DAY_JS) == last, "the day moved after Walk was left"
        assert errors == [], (len(errors), errors[:3])
        assert guard.problems() == []
    finally:
        context.close()
