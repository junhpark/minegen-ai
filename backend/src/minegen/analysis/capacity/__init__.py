"""E2 (rule 234) — production capacity comparison: a READ-ONLY analysis that
applies per-operation concurrency limits to the verified baseline schedule.

    queue.py        the FIFO_NONPREEMPTIVE_V1 calculation (pure)
    projection.py   the verified timeline + production as queue input
    verify.py       the independent check of a queued result
    statistics.py   milestones, use of the limits, backlog, the binding path, years
    models.py       the request and the response of the API
    builder.py      sources → response (baseline, constrained, delta)

Nothing here writes a file, returns a ``TimelinePayload`` or changes the
baseline schedule, the 4D view or an export.
"""
