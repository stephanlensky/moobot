import asyncio
import json
from datetime import datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from agents.tool_context import ToolContext
from discord.utils import time_snowflake
from pytest_mock import MockerFixture

from moobot.agent.context import AgentContext
from moobot.agent.tools import TOOLS
from moobot.agent.tools.search import SEARCH_INDEX_NOT_READY_CODE, search_messages
from moobot.util.time import local_tz
from tests.agent.test_channels_tool import BOT_MEMBER, _get_guild, _get_text_channel

NOT_READY = {"message": "Index not yet available", "code": SEARCH_INDEX_NOT_READY_CODE}


def _get_result(message_id: int, channel_id: int, content: str) -> dict[str, Any]:
    return {"id": str(message_id), "channel_id": str(channel_id), "content": content, "hit": True}


def _get_context(*responses: dict[str, Any]) -> tuple[AgentContext, AsyncMock]:
    guild = _get_guild(
        [
            _get_text_channel(10, "general"),
            _get_text_channel(20, "hayride"),
            _get_text_channel(30, "bot-only", members=(BOT_MEMBER,)),
        ]
    )
    guild.id = 5
    bot = MagicMock()
    bot.client.http.request = AsyncMock(side_effect=list(responses))
    context = AgentContext(
        bot=bot,
        channel_id=10,
        author_id=42,
        author_name="Alice",
        message=MagicMock(id=1, guild=guild),
    )
    return context, bot.client.http.request


@pytest.fixture(autouse=True)
def message_data(mocker: MockerFixture) -> None:
    mocker.patch(
        "moobot.agent.tools.search.discord.Message",
        side_effect=lambda state, channel, data: MagicMock(data=data, channel=channel),
    )
    mocker.patch(
        "moobot.agent.tools.search.get_message_data",
        side_effect=lambda message, bot_user: {
            "id": int(message.data["id"]),
            "channel": f"<#{message.channel.id}>",
            "content": message.data["content"],
        },
    )
    mocker.patch("moobot.agent.tools.search.asyncio.sleep", AsyncMock())


def _invoke(context: AgentContext, **arguments: Any) -> str:
    tool_arguments = json.dumps(arguments)
    tool_context = ToolContext(
        context,
        tool_name=search_messages.name,
        tool_call_id="call_1",
        tool_arguments=tool_arguments,
    )
    return str(asyncio.run(search_messages.on_invoke_tool(tool_context, tool_arguments)))


def _get_params(request: AsyncMock, index: int = 0) -> list[tuple[str, str]]:
    return list(request.await_args_list[index].kwargs["params"])


def test_tools__includes_search_messages() -> None:
    assert search_messages in TOOLS


def test_search_messages__no_channels__searches_every_readable_channel() -> None:
    context, request = _get_context(
        {"total_results": 2, "messages": [[_get_result(7, 20, "cabin trip")]]}
    )

    result = json.loads(_invoke(context, query="cabin"))

    route = request.await_args_list[0].args[0]
    assert route.path == "/guilds/{guild_id}/messages/search"
    assert route.url.endswith("/guilds/5/messages/search")
    assert _get_params(request) == [
        ("limit", "25"),
        ("offset", "0"),
        ("channel_id", "10"),
        ("channel_id", "20"),
        ("content", "cabin"),
        ("sort_by", "timestamp"),
        ("sort_order", "desc"),
    ]
    assert result == {
        "total_results": 2,
        "offset": 0,
        "messages": [{"id": 7, "channel": "<#20>", "content": "cabin trip"}],
    }


def test_search_messages__all_filters__maps_to_search_params() -> None:
    context, request = _get_context({"total_results": 0, "messages": []})

    _invoke(
        context,
        query="link",
        channel_ids=[20],
        author_ids=[42, 43],
        after="2026-12-01",
        before="2026-12-05T18:00",
        has=["link"],
        sort="relevance",
        offset=50,
    )

    assert _get_params(request) == [
        ("limit", "25"),
        ("offset", "50"),
        ("channel_id", "20"),
        ("author_id", "42"),
        ("author_id", "43"),
        ("has", "link"),
        ("content", "link"),
        ("min_id", str(time_snowflake(datetime(2026, 12, 1, tzinfo=local_tz())))),
        ("max_id", str(time_snowflake(datetime(2026, 12, 5, 18, tzinfo=local_tz())))),
        ("sort_by", "relevance"),
    ]


def test_search_messages__more_results__returns_next_offset_and_index_note() -> None:
    context, _ = _get_context(
        {"total_results": 60, "messages": [], "doing_deep_historical_index": True}
    )

    result = json.loads(_invoke(context, query="moo", offset=25))

    assert result["next_offset"] == 50
    assert result["note"] == "Discord is still indexing older messages, so some may be missing."


def test_search_messages__drops_results_from_unreadable_channels() -> None:
    context, _ = _get_context(
        {
            "total_results": 2,
            "messages": [[_get_result(7, 30, "secret")], [_get_result(8, 10, "hello")]],
        }
    )

    result = json.loads(_invoke(context, query="moo"))

    assert [message["id"] for message in result["messages"]] == [8]


def test_search_messages__unreadable_channel__returns_error_without_searching() -> None:
    context, request = _get_context()

    result = _invoke(context, channel_ids=[20, 30, 40])

    assert result.startswith(
        "Error: <#30>, <#40> aren't text channels in this server that you and the user can both"
        " read."
    )
    request.assert_not_awaited()


def test_search_messages__invalid_date__returns_error() -> None:
    context, request = _get_context()

    result = _invoke(context, after="last tuesday")

    assert result.startswith("Error: Invalid isoformat string")
    request.assert_not_awaited()


def test_search_messages__index_not_ready__retries_until_ready() -> None:
    context, request = _get_context(
        NOT_READY, NOT_READY, {"total_results": 1, "messages": [[_get_result(9, 10, "moo")]]}
    )

    result = json.loads(_invoke(context, query="moo"))

    assert request.await_count == 3
    assert result["total_results"] == 1


def test_search_messages__index_never_ready__returns_error() -> None:
    context, request = _get_context(NOT_READY, NOT_READY, NOT_READY, NOT_READY)

    result = _invoke(context, query="moo")

    assert request.await_count == 4
    assert result.startswith("Error: Discord hasn't finished indexing this server's messages")
