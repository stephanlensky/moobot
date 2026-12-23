import asyncio
import json
from collections.abc import AsyncIterator, Generator
from datetime import date
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from agents import Model, ModelResponse, TResponseInputItem, Usage
from agents.items import TResponseOutputItem, TResponseStreamEvent
from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session, sessionmaker

from moobot.agent.agent import continue_turn, get_agent, run_turn
from moobot.agent.context import AgentContext, SentMessage
from moobot.agent.model import get_client, get_model
from moobot.constants import AGENT_REPLY_ALLOWED_MENTIONS, AGENT_SEND_MESSAGE_REMINDER
from moobot.db.models import MoobloomEvent


class FakeModel(Model):
    def __init__(self, responses: list[list[TResponseOutputItem]]) -> None:
        self.responses = responses
        self.inputs: list[str | list[TResponseInputItem]] = []

    async def get_response(self, *args: Any, **kwargs: Any) -> ModelResponse:
        self.inputs.append(kwargs["input"])
        return ModelResponse(output=self.responses.pop(0), usage=Usage(), response_id=None)

    def stream_response(self, *args: Any, **kwargs: Any) -> AsyncIterator[TResponseStreamEvent]:
        raise NotImplementedError


@pytest.fixture
def set_model(mocker: MockerFixture) -> Generator[None]:
    mocker.patch("moobot.agent.model.settings.litellm_api_key", "test")
    get_client.cache_clear()
    get_model.cache_clear()
    yield
    get_client.cache_clear()
    get_model.cache_clear()


def _get_tool_call(
    name: str, arguments: dict[str, Any], call_id: str = "call_1"
) -> ResponseFunctionToolCall:
    return ResponseFunctionToolCall(
        id=f"fc_{call_id}",
        call_id=call_id,
        name=name,
        arguments=json.dumps(arguments),
        type="function_call",
    )


def _get_message(text: str) -> ResponseOutputMessage:
    return ResponseOutputMessage(
        id="msg_1",
        role="assistant",
        status="completed",
        type="message",
        content=[ResponseOutputText(text=text, type="output_text", annotations=[])],
    )


def test_run_turn__calls_get_events_and_returns_final_output(
    test_db_session: sessionmaker[Session], mocker: MockerFixture, set_model: None
) -> None:
    mocker.patch("moobot.agent.tools.events.Session", test_db_session)
    mocker.patch("moobot.agent.tools.events.local_today", return_value=date(2026, 10, 25))
    with test_db_session() as session:
        session.add(
            MoobloomEvent(
                name="Hayride", start_date=date(2026, 10, 26), end_date=date(2026, 10, 26)
            )
        )
        session.commit()

    model = FakeModel(
        [
            [_get_tool_call("get_events", {"name": "hay", "include_past": False})],
            [_get_message("The hayride is tomorrow! 🐄")],
        ]
    )
    mocker.patch("moobot.agent.model.OpenAIChatCompletionsModel", return_value=model)
    transcript: list[TResponseInputItem] = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "moo!"},
    ]
    context = AgentContext(
        bot=MagicMock(), channel_id=1, author_id=2, author_name="Alice", message=MagicMock()
    )

    result = asyncio.run(run_turn(transcript, "when is the hayride?", context))

    assert result.final_output == "The hayride is tomorrow! 🐄"
    new_transcript = result.to_input_list()
    assert new_transcript[:3] == [*transcript, {"role": "user", "content": "when is the hayride?"}]
    tool_output = next(
        cast(dict[str, Any], item)
        for item in new_transcript
        if item.get("type") == "function_call_output"
    )
    assert json.loads(tool_output["output"])[0]["name"] == "Hayride"
    assert len(model.inputs) == 2


def _get_context() -> tuple[AgentContext, MagicMock]:
    message = MagicMock()
    message.reply = AsyncMock(return_value=MagicMock(id=1001))
    context = AgentContext(
        bot=MagicMock(), channel_id=1, author_id=2, author_name="Alice", message=message
    )
    return context, message


def test_run_turn__send_message__sends_text_and_keeps_tool_call_in_transcript(
    mocker: MockerFixture, set_model: None
) -> None:
    model = FakeModel(
        [[_get_tool_call("send_message", {"text": "mooo hi"})], [_get_message("Done.")]]
    )
    mocker.patch("moobot.agent.model.OpenAIChatCompletionsModel", return_value=model)
    context, message = _get_context()

    result = asyncio.run(run_turn([], "hi", context))

    assert result.final_output == "Done."
    message.reply.assert_awaited_once_with("mooo hi", allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS)
    assert context.sent_messages == [SentMessage(id=1001, channel_id=1, text="mooo hi")]
    new_transcript = [cast(dict[str, Any], item) for item in result.to_input_list()]
    tool_call = next(item for item in new_transcript if item.get("type") == "function_call")
    tool_output = next(
        item for item in new_transcript if item.get("type") == "function_call_output"
    )
    assert tool_call["name"] == "send_message"
    assert json.loads(tool_call["arguments"]) == {"text": "mooo hi"}
    assert tool_output["output"] == "Sent as message 1001"


def test_continue_turn__appends_input_to_previous_run(
    mocker: MockerFixture, set_model: None
) -> None:
    model = FakeModel(
        [
            [_get_message("moo")],
            [_get_tool_call("send_message", {"text": "moo"})],
            [_get_message("Done.")],
        ]
    )
    mocker.patch("moobot.agent.model.OpenAIChatCompletionsModel", return_value=model)
    context, _ = _get_context()

    result = asyncio.run(run_turn([], "hi", context))
    assert context.sent_messages == []
    continued_result = asyncio.run(continue_turn(result, AGENT_SEND_MESSAGE_REMINDER, context))

    assert context.sent_messages == [SentMessage(id=1001, channel_id=1, text="moo")]
    new_transcript = continued_result.to_input_list()
    assert new_transcript[0] == {"role": "user", "content": "hi"}
    assert new_transcript[2] == {"role": "user", "content": AGENT_SEND_MESSAGE_REMINDER}
    assert len(model.inputs) == 3


def test_run_turn__tool_after_send_message__restarts_typing(
    test_db_session: sessionmaker[Session], mocker: MockerFixture, set_model: None
) -> None:
    mocker.patch("moobot.agent.tools.events.Session", test_db_session)
    model = FakeModel(
        [
            [_get_tool_call("send_message", {"text": "checking"})],
            [_get_tool_call("get_events", {"name": "hay", "include_past": False}, "call_2")],
            [_get_tool_call("send_message", {"text": "no hayride"}, "call_3")],
            [_get_message("Done.")],
        ]
    )
    mocker.patch("moobot.agent.model.OpenAIChatCompletionsModel", return_value=model)
    context, message = _get_context()
    message.channel.send = AsyncMock(return_value=MagicMock(id=1002))
    typing_indicator = MagicMock(start=AsyncMock(), stop=AsyncMock())
    context.typing_indicator = typing_indicator

    asyncio.run(run_turn([], "is there a hayride?", context))

    assert [call[0] for call in typing_indicator.method_calls] == ["stop", "start", "stop"]


def test_run_turn__only_send_message__does_not_restart_typing(
    mocker: MockerFixture, set_model: None
) -> None:
    model = FakeModel(
        [[_get_tool_call("send_message", {"text": "mooo hi"})], [_get_message("Done.")]]
    )
    mocker.patch("moobot.agent.model.OpenAIChatCompletionsModel", return_value=model)
    context, _ = _get_context()
    typing_indicator = MagicMock(start=AsyncMock(), stop=AsyncMock())
    context.typing_indicator = typing_indicator

    asyncio.run(run_turn([], "hi", context))

    typing_indicator.stop.assert_awaited_once()
    typing_indicator.start.assert_not_awaited()


def test_get_agent__requires_a_tool_call_before_resetting_tool_choice(set_model: None) -> None:
    agent = get_agent()

    assert agent.model_settings.tool_choice == "required"
    assert agent.reset_tool_choice
