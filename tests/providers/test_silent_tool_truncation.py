"""A provider that goes silent mid-tool-call must not complete as a short answer."""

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

TOOL = {
    "name": "list_dir",
    "description": "List files in a directory",
    "input_schema": {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    },
}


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
    delta = SimpleNamespace(
        content=content, reasoning_content=None, tool_calls=tool_calls
    )
    choice = SimpleNamespace(delta=delta, finish_reason=finish_reason)
    return SimpleNamespace(choices=[choice], usage=None)


def _tool_delta(*, name, arguments, tool_id="call_1", index=0):
    tc = SimpleNamespace(
        index=index,
        id=tool_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )
    return _chunk(tool_calls=[tc])


def _provider():
    return OpenRouterProvider(
        make_provider_config(api_key="k", base_url="https://openrouter.ai/api/v1"),
        admission=immediate_admission(),
    )


def _request():
    return make_messages_request(
        "moonshotai/kimi-k2.6:free",
        messages=[{"role": "user", "content": "List the files here."}],
        max_tokens=300,
        temperature=0.0,
        top_p=None,
        system=None,
        tools=[TOOL],
        extra_body={},
        thinking=None,
        stream=True,
    )


@pytest.mark.asyncio
async def test_silent_end_mid_tool_arguments_never_completes_as_a_short_answer():
    """The stream stops with half a tool call and no finish reason."""

    def fresh_stream(*args, **kwargs):
        return AsyncStream(
            [
                _chunk(content="I'll look."),
                _tool_delta(name="list_dir", arguments='{"path": "src'),
            ]
        )

    provider = _provider()
    events: list[str] = []
    with patch.object(
        provider._client.chat.completions,
        "create",
        new_callable=AsyncMock,
        side_effect=fresh_stream,
    ):
        try:
            events.extend(
                [event async for event in provider.stream_messages(_request())]
            )
        except ExecutionFailure as exc:
            assert "finish_reason" in exc.message or "tool" in exc.message.lower()
            return

    parsed = parse_sse_text("".join(events))
    kinds = [event.event for event in parsed]
    # If the provider layer decided to answer, it must have closed the tool
    # block and ended the message properly; a dangling block is the bug.
    assert "message_stop" in kinds
    assert kinds.count("content_block_stop") == kinds.count("content_block_start")
