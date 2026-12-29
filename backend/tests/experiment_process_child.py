"""A REAL server process for ``test_experiment_process.py`` (Phase 24, rule
237): the application as ``uvicorn`` serves it, on a data directory of its
own — and, when asked, a process that KILLS ITSELF (SIGKILL: no handler, no
clean-up, no lifespan exit) at one named point of a run.

    python -m tests.experiment_process_child DATA_DIR PORT [POINT[:ORDINAL]]

Without a point this is exactly the product: ``create_app()`` and the
providers of ``api/deps.py``. With one, the experiment service is the
product's too, built by the same provider code — only its checkpoint callback
is set (the product leaves it empty). Not a test module; never imported by
the product.
"""

from __future__ import annotations

import os
import signal
import sys


def main() -> None:
    data, port = sys.argv[1], int(sys.argv[2])
    point = sys.argv[3] if len(sys.argv) > 3 else ""
    os.environ["MINEGEN_DATA_DIR"] = data
    os.environ["MINEGEN_DEMOS_AUTOBAKE"] = "0"

    import uvicorn

    from minegen.api import deps
    from minegen.main import create_app

    if point:
        name, _, ordinal = point.partition(":")

        def die(reached: str, case: int | None) -> None:
            if reached == name and (not ordinal or case == int(ordinal)):
                os.kill(os.getpid(), signal.SIGKILL)

        # the product's own service (deps.get_experiment_service is cached),
        # with the one thing the product leaves empty
        deps.get_experiment_service()._checkpoint = die
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
