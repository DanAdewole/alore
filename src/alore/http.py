"""The HTTP client every collector uses: a clear User-Agent and a timeout on every call."""

import httpx

USER_AGENT = "alore/0.1 (personal job-alert tool)"
TIMEOUT_SECONDS = 20


def make_client() -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=TIMEOUT_SECONDS,
        follow_redirects=True,
    )
