"""Adapt the OpenAI SDK stream to FCC's asynchronous cleanup contract."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from typing import Protocol

from openai import AsyncStream

from .stream_recovery import ProviderStallError


class ClosableEventStream[EventT](Protocol):
    """What the adapter needs from a provider stream: reads and a close."""

    def __aiter__(self) -> AsyncIterator[EventT]: ...

    async def __anext__(self) -> EventT: ...

    async def close(self) -> None: ...


class OpenAIStreamAdapter[EventT](AsyncIterator[EventT]):
    """Own an SDK response stream without closing its reusable client.

    Every read is bounded so a provider that stops sending is detected in
    seconds instead of waiting for the HTTP read timeout. The first read gets a
    longer allowance because reasoning models can think before they emit.
    """

    def __init__(
        self,
        stream: AsyncStream[EventT] | ClosableEventStream[EventT],
        *,
        on_event: Callable[[EventT], None] | None = None,
        idle_timeout: float | None = None,
        first_chunk_timeout: float | None = None,
        provider_name: str = "provider",
    ) -> None:
        self._stream = stream
        self._on_event = on_event
        self._idle_timeout = idle_timeout
        self._first_chunk_timeout = first_chunk_timeout
        self._provider_name = provider_name
        self._received = False

    def __aiter__(self) -> AsyncIterator[EventT]:
        return self

    async def __anext__(self) -> EventT:
        timeout = self._idle_timeout if self._received else self._first_chunk_timeout
        if timeout is None or timeout <= 0:
            event = await anext(self._stream)
        else:
            pending = asyncio.ensure_future(anext(self._stream))
            done, _ = await asyncio.wait({pending}, timeout=timeout)
            if not done:
                pending.cancel()
                with suppress(asyncio.CancelledError):
                    await pending
                phase = "after its first chunk" if self._received else "to start"
                raise ProviderStallError(
                    f"{self._provider_name} stream went silent for "
                    f"{timeout:g}s {phase}."
                )
            event = pending.result()
        self._received = True
        if self._on_event is not None:
            self._on_event(event)
        return event

    async def aclose(self) -> None:
        await self._stream.close()
