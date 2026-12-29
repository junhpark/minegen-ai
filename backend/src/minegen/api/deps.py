"""FastAPI dependencies."""

from __future__ import annotations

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


@lru_cache
def get_experiment_service() -> ExperimentService:
    """Phase 24 (rule 237): ONE experiment service per process — it owns the
    experiment store and the one worker that runs experiments."""
    settings = get_settings()
    return ExperimentService(
        get_analysis_service(),
        ExperimentStore(settings.experiments_dir),
        max_cases=settings.experiments_max_cases,
        max_pending_runs=settings.experiments_max_pending_runs,
        min_free_bytes=settings.experiments_min_free_bytes,
        engine_sha=engine_revision(settings.engine_sha),
    )


@lru_cache
def get_adapter_service() -> AdapterService:
    return AdapterService(get_exchange_service())


@lru_cache
def get_result_service() -> ResultService:
    return ResultService(get_scenario_store(), get_exchange_service())
