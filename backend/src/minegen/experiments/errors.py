"""Typed experiment refusals (Phase 24). Each carries its wire code and HTTP
status; the router maps them verbatim. A message never holds a path of this
machine or a traceback."""

from __future__ import annotations

from typing import Any, ClassVar

__all__ = [
    "ExperimentContractUnsupportedError",
    "ExperimentDefinitionError",
    "ExperimentDesignDisabledError",
    "ExperimentDesignUnsupportedError",
    "ExperimentError",
    "ExperimentInputsDamagedError",
    "ExperimentLimitExceededError",
    "ExperimentNotFoundError",
    "ExperimentObjectivesUnavailableError",
    "ExperimentQueueFullError",
    "ExperimentRecordDamagedError",
    "ExperimentRequestKeyConflictError",
    "ExperimentRunNotFinishedError",
    "ExperimentRunNotFoundError",
    "ExperimentScenarioUpgradeRequiredError",
    "ExperimentStorageError",
    "ExperimentStorageInsufficientError",
    "ExperimentStoreUnavailableError",
]


class ExperimentError(Exception):
    code: ClassVar[str] = "EXPERIMENT_ERROR"
    http_status: ClassVar[int] = 500

    def __init__(self, message: str, **details: Any) -> None:
        self.message = message
        #: small JSON values the response carries beside code and message
        self.details: dict[str, Any] = details
        super().__init__(message)


class ExperimentDefinitionError(ExperimentError):
    """The request is well-formed JSON of the right shape and still is not an
    experiment: no baseline, a duplicate, an unknown factor, both a case list
    and axes. Nothing was captured and nothing stored."""

    code = "EXPERIMENT_DEFINITION_INVALID"
    http_status = 422


class ExperimentDesignUnsupportedError(ExperimentError):
    """The mine is not one a layout candidate can be designed again for by
    this build (it declares a shaft, its catalogue is no success). The
    reasons are in the response; nothing was kept, and no candidate is
    designed with a part of the mine left out."""

    code = "EXPERIMENT_DESIGN_UNSUPPORTED"
    http_status = 422


class ExperimentDesignDisabledError(ExperimentError):
    """Design experiments are switched off in this server
    (``MINEGEN_EXPERIMENTS_DESIGN_ENABLED=0``): no new one is defined and no
    candidate is designed again. What is stored stays readable and
    exportable, and a WHAT_IF experiment is untouched by the switch. The
    request was understood and refused by configuration — sending it again
    changes nothing."""

    code = "EXPERIMENT_DESIGN_DISABLED"
    http_status = 403


class ExperimentLimitExceededError(ExperimentError):
    """More cases than the configured limit — decided from the sizes of the
    axes, before one case is generated."""

    code = "EXPERIMENT_LIMIT_EXCEEDED"
    http_status = 422


class ExperimentNotFoundError(ExperimentError):
    code = "EXPERIMENT_NOT_FOUND"
    http_status = 404


class ExperimentRunNotFoundError(ExperimentError):
    code = "EXPERIMENT_RUN_NOT_FOUND"
    http_status = 404


class ExperimentRunNotFinishedError(ExperimentError):
    """A retry names a run that has not ended yet."""

    code = "EXPERIMENT_RUN_NOT_FINISHED"
    http_status = 409


class ExperimentRequestKeyConflictError(ExperimentError):
    """The request key was used before, in the same scope, for another
    request."""

    code = "EXPERIMENT_REQUEST_KEY_CONFLICT"
    http_status = 409


class ExperimentScenarioUpgradeRequiredError(ExperimentError):
    """The scenario document is of an earlier schema version. An experiment
    never migrates what it captures; the remedy is in the message."""

    code = "SCENARIO_UPGRADE_REQUIRED"
    http_status = 409


class ExperimentInputsDamagedError(ExperimentError):
    """The kept inputs of an experiment cannot be evaluated again: a file is
    missing or is not the bytes that were kept, or what was kept no longer
    validates. Stored results stay readable; nothing of a mine that exists
    today is put in their place."""

    code = "EXPERIMENT_INPUTS_DAMAGED"
    http_status = 409


class ExperimentRecordDamagedError(ExperimentError):
    """A kept record (an experiment, a run, a result) cannot be read as what
    it claims to be — or is a sound record of SOMETHING ELSE than the record
    that names it means (another capture, another definition). It is not
    served as if it were sound, and nothing is evaluated on it."""

    code = "EXPERIMENT_RECORD_DAMAGED"
    http_status = 409


class ExperimentContractUnsupportedError(ExperimentError):
    """The experiment, or the run a retry names, was recorded under an
    evaluation contract (or a store format) this build does not evaluate. It
    is READ-ONLY here: what is stored stays readable as it is, and nothing is
    registered or evaluated — numbers of one meaning are never continued
    under another."""

    code = "EXPERIMENT_CONTRACT_UNSUPPORTED"
    http_status = 409


class ExperimentObjectivesUnavailableError(ExperimentError):
    """The objectives of a run are not compared here although the run can be
    read (Phase 24E, rule 239): ``reasonCode`` says why.

    ``CONTRACT_UNSUPPORTED`` — the run was recorded under a store format or
    an evaluation contract this build does not read: what its numbers mean is
    not what this build's numbers mean, so they are not held against one
    another. ``CURRENCY_NOT_ESTABLISHED`` — the record of the capture the run
    names cannot be read as that capture (or it names no currency while the
    run holds amounts): the currency of its amounts is not known, and an
    answer states amounts — refused whatever the question.
    ``ECONOMICS_NOT_CONFIGURED`` — the capture reads and holds no economic
    assumptions, so the run stores no amount and has no currency, and THIS
    question names an amount (``amounts``: an objective in the currency, or
    the planning-NPV bound): a question that names none is answered.

    ONLY the comparison is refused. The run, its history and its export
    answer as they did; nothing is repaired, guessed or evaluated."""

    code = "EXPERIMENT_OBJECTIVES_UNAVAILABLE"
    http_status = 409


class ExperimentQueueFullError(ExperimentError):
    code = "EXPERIMENT_QUEUE_FULL"
    http_status = 429


class ExperimentStorageInsufficientError(ExperimentError):
    """Not enough free space for what the request would keep."""

    code = "EXPERIMENT_STORAGE_INSUFFICIENT"
    http_status = 507


class ExperimentStorageError(ExperimentError):
    """A record could not be published. Nothing half-written is visible."""

    code = "EXPERIMENT_STORAGE_FAILED"
    http_status = 500


class ExperimentStoreUnavailableError(ExperimentError):
    """This process does not own the experiment store (another server process
    does), so it starts and changes nothing in it."""

    code = "EXPERIMENT_STORE_UNAVAILABLE"
    http_status = 503
