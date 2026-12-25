"""Wait for intercepted requests without re-entering the page from a handler."""

import time
from collections.abc import Sequence

from playwright.sync_api import Page, Route


def wait_for_held(
    page: Page, held: Sequence[Route], count: int, *, timeout_ms: int = 15_000
) -> None:
    """Wait until ``count`` requests have been held by a route handler.

    Route handlers run on the driver thread. A handler that calls back into the
    page (for example ``page.evaluate``) can be left suspended when the test
    ends, and Playwright then fails teardown with an unraisable warning while
    finalizing the abandoned ``Page._on_route`` coroutine. Handlers therefore
    only record the route, and this helper pumps the driver until they have run.
    """
    deadline = time.monotonic() + timeout_ms / 1000
    while len(held) < count:
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"expected {count} intercepted request(s), saw {len(held)}"
            )
        page.wait_for_timeout(10)
