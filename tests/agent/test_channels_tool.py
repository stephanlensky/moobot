import asyncio
import json
from collections.abc import Generator
from datetime import date
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from agents import FunctionTool
from agents.tool_context import ToolContext
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session, sessionmaker

from moobot.agent.context import AgentContext
from moobot.agent.tools import TOOLS
from moobot.agent.tools.channels import get_channels, get_current_channel_data
from moobot.db.models import MoobloomEvent

BOT_MEMBER = MagicMock(id=999)
AUTHOR = MagicMock(id=42)


def _get_text_channel(
    channel_id: int,
    name: str,
    category: str | None = None,
    members: tuple[MagicMock, ...] = (BOT_MEMBER, AUTHOR),
) -> MagicMock:
    channel = MagicMock(spec=discord.TextChannel, id=channel_id)
    channel.name = name
    channel.category = None
    if category is not None:
        channel.category = MagicMock()
        channel.category.name = category
    channel.permissions_for.side_effect = lambda member: MagicMock(
        send_messages=member in members,
        view_channel=member in members,
        read_message_history=member in members,
    )
    channel.send = AsyncMock(side_effect=lambda *args, **kwargs: MagicMock(id=channel_id * 10))
    return channel


def _get_guild(channels: list[MagicMock]) -> MagicMock:
    guild = MagicMock(me=BOT_MEMBER, text_channels=channels)
    guild.get_member.side_effect = lambda user_id: AUTHOR if user_id == AUTHOR.id else None
    return guild


def _get_context(channels: list[MagicMock], author_id: int = AUTHOR.id) -> AgentContext:
    message = MagicMock(id=1, guild=_get_guild(channels))
    return AgentContext(
        bot=MagicMock(), channel_id=1, author_id=author_id, author_name="Alice", message=message
    )


def _invoke(tool: FunctionTool, context: AgentContext, **arguments: Any) -> Any:
    tool_arguments = json.dumps(arguments)
    tool_context = ToolContext(
        context, tool_name=tool.name, tool_call_id="call_1", tool_arguments=tool_arguments
    )
    return json.loads(str(asyncio.run(tool.on_invoke_tool(tool_context, tool_arguments))))


@pytest.fixture
def session(test_db_session: sessionmaker[Session], mocker: MockerFixture) -> Generator[Session]:
    mocker.patch("moobot.agent.tools.channels.Session", test_db_session)
    with test_db_session() as session:
        yield session


def test_tools__includes_get_channels() -> None:
    assert get_channels in TOOLS


def test_get_channels__lists_sendable_channels_with_their_events(session: Session) -> None:
    event = MoobloomEvent(
        name="New Year's Eve",
        start_date=date(2026, 12, 31),
        end_date=date(2027, 1, 1),
        channel_id="30",
    )
    session.add(event)
    session.add(
        MoobloomEvent(
            name="Old Party",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 1),
            channel_id="20",
            deleted=True,
        )
    )
    session.commit()
    context = _get_context(
        [
            _get_text_channel(10, "general", category="Text Channels"),
            _get_text_channel(20, "old-party"),
            _get_text_channel(30, "new-years-eve", category="Active Events"),
            _get_text_channel(40, "announcements", members=(BOT_MEMBER,)),
            _get_text_channel(50, "mods-only", members=(AUTHOR,)),
        ]
    )

    result = _invoke(get_channels, context)

    assert result == [
        {
            "id": 10,
            "name": "general",
            "channel": "<#10>",
            "category": "Text Channels",
            "event": None,
        },
        {"id": 20, "name": "old-party", "channel": "<#20>", "category": None, "event": None},
        {
            "id": 30,
            "name": "new-years-eve",
            "channel": "<#30>",
            "category": "Active Events",
            "event": {"id": event.id, "name": "New Year's Eve", "start_date": "2026-12-31"},
        },
    ]


def test_get_channels__unknown_author__returns_no_channels(session: Session) -> None:
    context = _get_context([_get_text_channel(10, "general")], author_id=7)

    assert _invoke(get_channels, context) == []


def test_get_current_channel_data__text_channel__includes_name_and_event() -> None:
    channel = _get_text_channel(30, "new-years-eve", category="Active Events")
    event = {"id": 7, "name": "New Year's Eve", "start_date": "2026-12-31", "location": "Barn"}

    assert get_current_channel_data(channel, 30, event) == {
        "id": 30,
        "name": "new-years-eve",
        "channel": "<#30>",
        "category": "Active Events",
        "event": {"id": 7, "name": "New Year's Eve", "start_date": "2026-12-31"},
    }


def test_get_current_channel_data__uncached_channel__includes_id_and_mention() -> None:
    assert get_current_channel_data(MagicMock(), 30, None) == {
        "id": 30,
        "name": None,
        "channel": "<#30>",
        "category": None,
        "event": None,
    }


def test_get_channels__excludes_calendar_announce_and_blocked_channels(
    session: Session, mocker: MockerFixture
) -> None:
    channel_settings = mocker.patch("moobot.agent.tools.channels.settings")
    channel_settings.calendar_channel_id = 60
    channel_settings.event_announce_channel_id = 70
    channel_settings.agent_blocked_channel_ids = [20]
    context = _get_context(
        [
            _get_text_channel(10, "general"),
            _get_text_channel(20, "rules"),
            _get_text_channel(60, "calendar"),
            _get_text_channel(70, "event-announcements"),
        ]
    )

    assert [channel["id"] for channel in _invoke(get_channels, context)] == [10]
