"""Job sources. Each collector is a module with NAME and collect(client) -> list[Job].

To add a source: write one module with that shape and list it in COLLECTORS.
"""

import logging
from collections.abc import Callable

import httpx

from alore.collectors import boards, himalayas, hn
from alore.jobs import Job

log = logging.getLogger(__name__)

COLLECTORS: dict[str, Callable[[httpx.Client], list[Job]]] = {
    hn.NAME: hn.collect,
    himalayas.NAME: himalayas.collect,
    boards.NAME: boards.collect,
}


def collect_all(
    client: httpx.Client, collectors: dict[str, Callable[[httpx.Client], list[Job]]] = COLLECTORS
) -> tuple[list[Job], dict[str, str]]:
    """Run every collector. One failing source is recorded and skipped, never fatal."""
    jobs: list[Job] = []
    errors: dict[str, str] = {}
    for name, collect in collectors.items():
        try:
            jobs.extend(collect(client))
        except Exception as exc:  # any failure in one source must not stop the rest
            log.warning("collector %s failed: %s", name, exc)
            errors[name] = f"{type(exc).__name__}: {exc}"
    return jobs, errors
