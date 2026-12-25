"""Error chunk during tool-call streaming (his 9:31 repro shape)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from free_claude_code.core.anthropic.stream_contracts import parse_sse_text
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
        super().__init__(self._iter(), close=self.aclose)

    async def _iter(self):
        for chunk in self._chunks:
            yield chunk

    async def aclose(self):
        return None


def _chunk(*, content=None, finish_reason=None, tool_calls=None):
    delta = SimpleNamespace(content=content, reasoning_content=None, tool_calls=tool_calls)
    choice = SimpleNamespace(delta=delta, finish_reason=finish_reason)
    return SimpleNamespace(choices=[choice], usage=None)


def _tool_delta(*, name, arguments, tool_id="call_1", index=0):
    tc = SimpleNamespace(
        index=index,
        id=tool_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )
    return _chunk(tool_calls=[tc])


@pytest.mark.asyncio
async def test_error_chunk_during_tool_call_fails_the_turn():
    provider = OpenRouterProvider(
        make_provider_config(
            api_key="k", base_url="https://openrouter.ai/api/v1"
        ),
        admission=immediate_admission(),
    )
    request = make_messages_request(
        "moonshotai/kimi-k2.6:free",
        messages=[],
        max_tokens=4096,
        temperature=None,
        top_p=None,
        system=None,
        tools=[{"name": "Read", "input_schema": {"type": "object"}}],
        extra_body=None,
        thinking=None,
        stream=True,
    )

    def fresh_stream(*args, **kwargs):
        return AsyncStream(
            [
                _chunk(content="I'll explore the codebase."),
                _tool_delta(name="Read", arguments='{"path": "src'),
                _chunk(
                    finish_reason="error",
                    content="",
                ),
            ]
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
        [e async for e in provider.stream_messages(request)]

    assert "finish_reason 'error'" in exc_info.value.message
