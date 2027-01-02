"""FastAPI application entry point.

Run locally:  uvicorn minegen.main:app --reload --app-dir src
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from minegen import __version__
from minegen.api import (
    adapters,
    analysis,
    demos,
    design,
    exchange,
    experiments,
    health,
    infrastructure,
    jobs,
    mining,
    network,
    results,
    scenarios,
    world,
)
from minegen.api.demo_guard import refuse_demo_writes
from minegen.api.deps import (
    close_experiment_service,
    get_demo_materializer,
    get_experiment_service,
)
from minegen.config import get_settings
from minegen.services.demo_materializer import DemoMaterializer
from minegen.services.experiment_service import ExperimentService
from minegen.services.scenario_migration import UnsupportedSchemaVersionError

API_PREFIX = "/api/v1"


def _sanitize_validation_errors(exc: RequestValidationError) -> list[dict[str, Any]]:
    """Strip the echoed ``input`` (which may contain NaN/inf and would make the
    422 body itself non-JSON) and stringify ``ctx`` values."""
    out: list[dict[str, Any]] = []
    for raw in exc.errors():
        e = dict(raw)
        e.pop("input", None)
        e.pop("url", None)
        ctx = e.get("ctx")
        if isinstance(ctx, dict):
            e["ctx"] = {k: str(v) for k, v in ctx.items()}
        out.append(e)
    return out


async def validation_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={
            "detail": {
                "code": "VALIDATION_ERROR",
                "message": "request failed schema validation",
                "errors": _sanitize_validation_errors(exc),
            }
        },
    )


async def unsupported_schema_handler(_: Request, exc: Exception) -> JSONResponse:
    """A persisted document newer than this backend is a typed 422, never a
    500 and never a silent downgrade (Phase 18 migration contract)."""
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": {"code": "SCENARIO_SCHEMA_UNSUPPORTED", "message": str(exc)}},
    )


def create_app(
    *, autobake: bool | None = None, materializer: DemoMaterializer | None = None
) -> FastAPI:
    """The application. ``autobake`` (default: ``Settings.demos_autobake``)
    decides whether the lifespan starts the demo materializer of PR #54
    review B1 — the demo baker's own in-process application and the test
    suite pass ``False``; ``materializer`` injects one (tests)."""
    settings = get_settings()
    enabled = settings.demos_autobake if autobake is None else autobake

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # PR #54 review B1: bake the demo mines the catalogue does not list,
        # in a daemon thread, once per process; never in the tests, the e2e
        # or the baker itself (they pass / configure autobake off)
        if enabled:
            (materializer or get_demo_materializer()).start()
        # Phase 24 (rule 237): the experiment service takes its store and ends
        # the runs a dead process left — at start-up, when there IS a store to
        # look at (nothing is built or created for an application that never
        # had an experiment; the first request that changes something starts
        # the service then). When the application stops, the worker stops.
        # A service handed in by an override belongs to whoever made it: it is
        # started here like the product's and is NOT closed by this application.
        override = _app.dependency_overrides.get(get_experiment_service)
        if override is not None:
            started: ExperimentService | None = override()
        elif settings.experiments_dir.is_dir():
            started = get_experiment_service()
        else:
            started = None
        if started is not None and started.store.root.is_dir():
            try:
                started.start()
            except Exception:
                # A store that cannot be taken (a lock file that cannot be
                # opened, a link planted in it, a read-only volume) is the
                # experiments' problem alone: every other route is served, and
                # the first experiment request that changes something asks for
                # the store again and answers with what is wrong.
                logging.getLogger("minegen.experiments").warning(
                    "the experiment store could not be taken at start-up; "
                    "experiments stay readable and the next request tries again",
                    exc_info=True,
                )
        try:
            yield
        finally:
            # the service of this process — whichever request built it — gives
            # its worker and its lock on the store back; a later application
            # of this process gets a service of its own
            close_experiment_service()

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description=(
            "Generative underground mine design research platform. "
            "All coordinates are ENU Z-up meters."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        # Phase 23C: a browser may read the download filename and the version
        # headers of the export / result routes only when they are exposed
        expose_headers=[
            "Content-Disposition",
            "X-MineExchange-Version",
            "X-Adapter-Name",
            "X-Adapter-Version",
            "X-MineResult-Version",
        ],
        allow_headers=["*"],
    )

    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(UnsupportedSchemaVersionError, unsupported_schema_handler)

    api = APIRouter(prefix=API_PREFIX)
    api.include_router(health.router)
    api.include_router(demos.router)
    # acceptance A3: the registry's production-support table (no scenario, read-only)
    api.include_router(mining.router)
    # hardening PR-2 H4: every scenario-scoped router refuses writes to a
    # baked demo through ONE dependency (api/demo_guard.py)
    demo_guard = [Depends(refuse_demo_writes)]
    api.include_router(scenarios.router, dependencies=demo_guard)
    api.include_router(world.router, dependencies=demo_guard)
    api.include_router(design.router, dependencies=demo_guard)
    api.include_router(network.router, dependencies=demo_guard)
    api.include_router(infrastructure.router, dependencies=demo_guard)
    api.include_router(jobs.router)
    api.include_router(exchange.router, dependencies=demo_guard)
    api.include_router(adapters.router, dependencies=demo_guard)
    api.include_router(analysis.router, dependencies=demo_guard)
    api.include_router(results.router, dependencies=demo_guard)
    # Phase 24: creating an experiment names a scenario (a demo is refused as
    # any other POST on it); everything else answers from the experiment store
    api.include_router(experiments.scenario_router, dependencies=demo_guard)
    api.include_router(experiments.router)
    app.include_router(api)
    app.include_router(jobs.ws_router)
    return app


app = create_app()
