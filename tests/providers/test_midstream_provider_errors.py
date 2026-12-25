"""Mid-stream provider errors on the OpenAI-compatible chat transport."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from free_claude_code.core.anthropic.stream_contracts import (
    parse_sse_text,
    text_content,
)
from free_claude_code.core.failures import ExecutionFailure
from free_claude_code.providers.open_router import OpenRouterProvider
from tests.providers.request_factory import make_messages_request
from tests.providers.support import (
    SDKStreamDouble,
    immediate_admission,
    make_provider_config,
)


class AsyncStream(SDKStreamDouble):
    def __init__(self, chunks):
        self._chunks = chunks
        self.closed = False
        super().__init__(self._iter(), close=self.aclose)

    async def _iter(self):
        for chunk in self._chunks:
            yield chunk

    async def aclose(self):
        self.closed = True


@pytest.fixture
def open_router_provider():
    return OpenRouterProvider(
        make_provider_config(
            api_key="test_openrouter_key",
            base_url="https://openrouter.ai/api/v1",
        ),
        admission=immediate_admission(),
    )


def make_request():
    return make_messages_request("moonshotai/kimi-k2.6:free")


def _chunk(*, content: str | None = None, finish_reason: str | None = None):
    delta = SimpleNamespace(content=content, reasoning_content=None, tool_calls=None)
    choice = SimpleNamespace(delta=delta, finish_reason=finish_reason)
    return SimpleNamespace(choices=[choice], usage=None)


def _error_chunk(*, error: dict | None = None, finish_reason: str = "error"):
    """The chat-completions error chunk OpenRouter documents for a dead provider."""
    chunk = _chunk(content="", finish_reason=finish_reason)
    if error is not None:
        chunk.error = error
    return chunk


def _disconnect() -> dict:
    return {"code": 502, "message": "Provider disconnected unexpectedly"}


@pytest.mark.asyncio
async def test_midstream_provider_error_fails_the_turn_instead_of_ending_it(
    open_router_provider,
):
    def fresh_stream(*args, **kwargs):
        return AsyncStream(
            [_chunk(content="partial "), _error_chunk(error=_disconnect())]
        )

    with (
        patch.object(
            open_router_provider._client.chat.completions,
            "create",
            new_callable=AsyncMock,
            side_effect=fresh_stream,
        ),
        pytest.raises(ExecutionFailure) as exc_info,
    ):
        [event async for event in open_router_provider.stream_messages(make_request())]

    assert "Provider disconnected unexpectedly" in exc_info.value.message
    assert "502" in exc_info.value.message


@pytest.mark.asyncio
async def test_error_finish_reason_without_payload_fails_the_turn(
    open_router_provider,
):
    def fresh_stream(*args, **kwargs):
        return AsyncStream([_chunk(content="partial "), _error_chunk()])

    with (
        patch.object(
            open_router_provider._client.chat.completions,
            "create",
            new_callable=AsyncMock,
            side_effect=fresh_stream,
        ),
        pytest.raises(ExecutionFailure) as exc_info,
    ):
        [event async for event in open_router_provider.stream_messages(make_request())]

    assert "finish_reason 'error'" in exc_info.value.message


@pytest.mark.asyncio
async def test_midstream_provider_error_recovers_on_the_next_attempt(
    open_router_provider,
):
    streams = [
        AsyncStream([_chunk(content="partial "), _error_chunk(error=_disconnect())]),
        AsyncStream([_chunk(content="done", finish_reason="stop")]),
    ]
    with patch.object(
        open_router_provider._client.chat.completions,
        "create",
        new_callable=AsyncMock,
        side_effect=streams,
    ):
        events = [
            event
            async for event in open_router_provider.stream_messages(make_request())
        ]

    parsed = parse_sse_text("".join(events))
    assert text_content(parsed) == "done"
    assert [event.event for event in parsed][-1] == "message_stop"
