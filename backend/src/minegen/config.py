"""Application configuration.

All settings can be overridden with environment variables prefixed ``MINEGEN_``,
e.g. ``MINEGEN_DATA_DIR=/data``.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

CANONICAL_COORDINATE_SYSTEM = "ENU_Z_UP"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MINEGEN_", env_file=".env", extra="ignore")

    app_name: str = "MineGen-AI"
    version: str = "0.1.0"
    data_dir: Path = Field(
        default=Path(__file__).resolve().parents[3] / "data",
        description="Root for on-disk scenario storage (data/scenarios/{id}/).",
    )
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    demos_autobake: bool = Field(
        default=True,
        description=(
            "PR #54 review B1: bake the demo mines that the catalogue does not list as "
            "available in a background thread at application startup "
            "(services/demo_materializer.py). Off in the test suite, the browser e2e and "
            "the baker's own application (MINEGEN_DEMOS_AUTOBAKE=0)."
        ),
    )

    experiments_max_cases: int = Field(
        default=100,
        ge=1,
        le=9999,
        description=(
            "Phase 24: the most cases one experiment may hold (rule 237). At most 9999: "
            "a case result is stored under its four-digit ordinal."
        ),
    )
    experiments_max_pending_runs: int = Field(
        default=8,
        ge=1,
        description="Phase 24: the most experiment runs that may wait or run at once.",
    )
    experiments_min_free_bytes: int = Field(
        default=64 * 1024 * 1024,
        ge=0,
        description=(
            "Phase 24: free space that stays in reserve — a request that would leave "
            "less is 507 EXPERIMENT_STORAGE_INSUFFICIENT."
        ),
    )
    experiments_case_budget: int = Field(
        default=20_000,
        ge=1,
        description=(
            "Phase 24 (PR #69 review): the most cashflow buckets ONE case of an experiment "
            "run may build its ledger with. A case that needs more is not evaluated "
            "(EVALUATION_BUDGET_EXCEEDED) and the run goes on. The largest need measured on "
            "the four reference mines over the 3-by-3 grid and schedule-rate factors down to "
            "0.1 is 4,314 buckets; 20,000 is about 3 s of one core."
        ),
    )
    experiments_run_budget: int = Field(
        default=500_000,
        ge=1,
        description=(
            "Phase 24 (PR #69 review): the most cashflow buckets the cases of ONE "
            "experiment run may build together."
        ),
    )
    experiments_design_enabled: bool = Field(
        default=True,
        description=(
            "Phase 24C (rule 238): the switch of DESIGN experiments (LAYOUT_CANDIDATE). "
            "Off, this server defines no new design experiment and designs no candidate "
            "again (403 EXPERIMENT_DESIGN_DISABLED); what is stored stays readable and "
            "exportable, and WHAT_IF experiments are untouched. A run that is going when "
            "the server is stopped is ended by the usual recovery at the next start."
        ),
    )
    engine_sha: str | None = Field(
        default=None,
        description=(
            "Phase 24: the commit of the deployed code, recorded with every experiment "
            "result (MINEGEN_ENGINE_SHA). Unset: the commit of the checkout, if it is one."
        ),
    )

    @property
    def scenarios_dir(self) -> Path:
        return self.data_dir / "scenarios"

    @property
    def experiments_dir(self) -> Path:
        """Phase 24 (rule 237): the experiment store — kept inputs, definitions,
        runs and results (``data/experiments/``), beside and never inside
        ``data/scenarios/``. ``services/experiment_store.py`` is its one writer,
        and it writes nowhere else."""
        return self.data_dir / "experiments"

    @property
    def experiments_work_dir(self) -> Path:
        """Phase 24C (rule 238): where the candidates of DESIGN runs are
        designed again (``data/experiments-work/<runId>/<nnnn>-…/``) — one
        private root per case, made when the case starts and removed when it
        ends. Beside the scenarios and the experiment store, never inside
        either; it holds copies only, no record and nothing of a mine."""
        return self.data_dir / "experiments-work"

    @property
    def demos_dir(self) -> Path:
        """Hardening PR-2 H4: the baked, READ-ONLY demo mines
        (``data/demos/{id}/`` + ``data/demos/index.json``, written only by the
        demo baker — ``scripts/bake_demos.py`` and, PR #54 review B1, the
        automatic materialization at startup / dev-setup). The scenario store
        resolves a demo id here when no saved scenario carries it, and refuses
        every write to it."""
        return self.data_dir / "demos"


@lru_cache
def get_settings() -> Settings:
    return Settings()
