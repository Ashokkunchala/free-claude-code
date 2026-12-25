"""A provider that stops sending must be detected fast, not at the read timeout."""

import asyncio

import pytest

from free_claude_code.providers.openai_stream import OpenAIStreamAdapter
from free_claude_code.providers.stream_recovery import (
    ProviderStallError,
    TruncatedProviderStreamError,
)


class StallingStream:
    """Yield the given chunks, then hang until cancelled."""

    def __init__(self, chunks, *, error=None):
        self._chunks = list(chunks)
        self._error = error
        self.closed = False

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._chunks:
            return self._chunks.pop(0)
        if self._error is not None:
            raise self._error
        await asyncio.sleep(3600)
        raise StopAsyncIteration

    async def close(self):
        self.closed = True


@pytest.mark.asyncio
async def test_first_chunk_stall_is_reported_with_its_phase():
    adapter = OpenAIStreamAdapter(
        StallingStream([]),
        idle_timeout=5.0,
        first_chunk_timeout=0.05,
        provider_name="OPENROUTER",
    )

    with pytest.raises(ProviderStallError) as exc_info:
        await anext(adapter)

    message = str(exc_info.value)
    assert "OPENROUTER" in message
    assert "to start" in message
    assert "0.05s" in message


@pytest.mark.asyncio
async def test_idle_stall_after_first_chunk_uses_the_idle_allowance():
    adapter = OpenAIStreamAdapter(
        StallingStream(["first"]),
        idle_timeout=0.05,
        first_chunk_timeout=5.0,
        provider_name="GEMINI",
    )

    assert await anext(adapter) == "first"
    with pytest.raises(ProviderStallError) as exc_info:
        await anext(adapter)

    assert "after its first chunk" in str(exc_info.value)


@pytest.mark.asyncio
async def test_stall_error_is_retryable():
    """The stall must reach the retry and failover path, not end the turn."""
    adapter = OpenAIStreamAdapter(
        StallingStream([]),
        idle_timeout=5.0,
        first_chunk_timeout=0.02,
        provider_name="OPENROUTER",
    )

    with pytest.raises(TruncatedProviderStreamError):
        await anext(adapter)


@pytest.mark.asyncio
async def test_stream_own_timeout_error_is_not_mistaken_for_a_stall():
    """A provider-raised TimeoutError keeps its own identity."""
    adapter = OpenAIStreamAdapter(
        StallingStream([], error=TimeoutError("upstream cutoff")),
        idle_timeout=5.0,
        first_chunk_timeout=5.0,
        provider_name="OPENROUTER",
    )

    with pytest.raises(TimeoutError) as exc_info:
        await anext(adapter)

    assert "upstream cutoff" in str(exc_info.value)


@pytest.mark.asyncio
async def test_provider_stall_fails_over_instead_of_hanging():
    """A silent provider surfaces a retryable failure naming the stall."""
    from unittest.mock import AsyncMock, patch

    from free_claude_code.core.failures import ExecutionFailure
    from free_claude_code.providers.open_router import OpenRouterProvider
    from tests.providers.request_factory import make_messages_request
    from tests.providers.support import immediate_admission, make_provider_config

    provider = OpenRouterProvider(
        make_provider_config(
            api_key="k",
            base_url="https://openrouter.ai/api/v1",
            stream_idle_timeout=0.05,
            stream_first_chunk_timeout=0.05,
        ),
        admission=immediate_admission(),
    )
    attempts = 0

    def fresh_stream(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        return StallingStream([])

    request = make_messages_request(
        "moonshotai/kimi-k2.6:free",
        messages=[{"role": "user", "content": "hi"}],
        max_tokens=100,
        temperature=None,
        top_p=None,
        system=None,
        tools=[],
        extra_body={},
        thinking=None,
        stream=True,
    )
    with (
        patch.object(
            provider._client.chat.completions,
            "create",
            new_callable=AsyncMock,
            side_effect=fresh_stream,
        ),
        pytest.raises(ExecutionFailure) as exc_info,
    ):
        [event async for event in provider.stream_messages(request)]

    assert "went silent" in exc_info.value.message
    assert attempts > 1
