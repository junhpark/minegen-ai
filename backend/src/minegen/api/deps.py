"""FastAPI dependencies."""

from __future__ import annotations

import threading
from functools import lru_cache

from minegen.config import get_settings
from minegen.services.adapter_service import AdapterService
from minegen.services.analysis_service import AnalysisService
from minegen.services.demo_materializer import DemoMaterializer
from minegen.services.demo_service import DemoService
from minegen.services.design_service import DesignService
from minegen.services.exchange_service import ExchangeService
from minegen.services.experiment_service import ExperimentService, engine_revision
from minegen.services.experiment_store import ExperimentStore
from minegen.services.infrastructure_service import InfrastructureService
from minegen.services.job_service import JobService
from minegen.services.result_service import ResultService
from minegen.services.scenario_service import ScenarioStore
from minegen.services.world_service import WorldService


@lru_cache
def get_scenario_store() -> ScenarioStore:
    settings = get_settings()
    # hardening PR-2 H4: baked demos are resolved in place, read-only
    return ScenarioStore(settings.scenarios_dir, demo_root=settings.demos_dir)


@lru_cache
def get_demo_materializer() -> DemoMaterializer:
    """PR #54 review B1: ONE materializer per process — started by the
    application lifespan when ``Settings.demos_autobake`` allows it, asked
    for its state by every catalogue read."""
    settings = get_settings()
    return DemoMaterializer(
        settings.demos_dir, settings.scenarios_dir, enabled=settings.demos_autobake
    )


@lru_cache
def get_demo_service() -> DemoService:
    return DemoService(
        get_scenario_store(),
        get_settings().demos_dir,
        state_provider=get_demo_materializer().state,
    )


@lru_cache
def get_world_service() -> WorldService:
    return WorldService(get_scenario_store())


@lru_cache
def get_design_service() -> DesignService:
    return DesignService(get_scenario_store(), get_world_service())


@lru_cache
def get_infrastructure_service() -> InfrastructureService:
    return InfrastructureService(get_scenario_store(), get_design_service())


@lru_cache
def get_job_service() -> JobService:
    return JobService()


@lru_cache
def get_exchange_service() -> ExchangeService:
    return ExchangeService(get_scenario_store(), get_world_service())


@lru_cache
def get_analysis_service() -> AnalysisService:
    return AnalysisService(get_scenario_store())


_experiment_guard = threading.Lock()
_experiment_service: ExperimentService | None = None


def get_experiment_service() -> ExperimentService:
    """Phase 24 (rule 237): ONE experiment service per process — it owns the
    experiment store and the one worker that runs experiments.

    ONE also when the first requests of a process arrive together (PR #69
    review 69-01). ``lru_cache`` does not give that: it runs its function for
    EVERY caller that finds the cache empty and keeps one of the results, so
    two first requests built two services — and the one that was not kept
    could take the lock of the store, after which the one every later request
    was handed answered 503 for the life of the process. The service is built
    under a lock and looked for again inside it.

    Building it creates nothing on disk: the store directory appears with the
    first request that changes something (an application that never has an
    experiment has no experiment directory)."""
    global _experiment_service
    service = _experiment_service
    if service is None:
        with _experiment_guard:
            service = _experiment_service
            if service is None:
                settings = get_settings()
                service = ExperimentService(
                    get_analysis_service(),
                    ExperimentStore(settings.experiments_dir),
                    max_cases=settings.experiments_max_cases,
                    max_pending_runs=settings.experiments_max_pending_runs,
                    min_free_bytes=settings.experiments_min_free_bytes,
                    case_budget=settings.experiments_case_budget,
                    run_budget=settings.experiments_run_budget,
                    engine_sha=engine_revision(settings.engine_sha),
                    work_root=settings.experiments_work_dir,
                    design_enabled=settings.experiments_design_enabled,
                )
                _experiment_service = service
    return service


def close_experiment_service() -> None:
    """Stop THE service of this process, if one was built — its worker, its
    lock on the store — and forget it: a later application of this process
    builds its own. Builds nothing."""
    global _experiment_service
    with _experiment_guard:
        service, _experiment_service = _experiment_service, None
    if service is not None:
        service.close()


@lru_cache
def get_adapter_service() -> AdapterService:
    return AdapterService(get_exchange_service())


@lru_cache
def get_result_service() -> ResultService:
    return ResultService(get_scenario_store(), get_exchange_service())
