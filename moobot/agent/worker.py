from __future__ import annotations

import asyncio
import logging
import traceback
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

import discord
from agents import (
    ItemHelpers,
    MessageOutputItem,
    ReasoningItem,
    RunItem,
    RunResult,
    ToolCallItem,
    ToolCallOutputItem,
)
from discord import Message
from discord.abc import Messageable
from sqlalchemy.exc import IntegrityError

from moobot.agent.agent import continue_turn, run_turn
from moobot.agent.context import AgentContext
from moobot.agent.history import get_channel_context, get_message_content, get_replied_message
from moobot.agent.images import MessageImage, TurnImage, get_message_images, get_turn_images
from moobot.agent.messages import send_views
from moobot.agent.prompts import (
    ChannelMessage,
    format_author,
    get_turn_content,
    get_turn_input,
)
from moobot.agent.tools.channels import get_current_channel_data
from moobot.agent.tools.events import get_channel_event_data
from moobot.agent.tools.messages import send_message_text
from moobot.agent.transcript import (
    get_sent_message_ids,
    get_system_reminder,
    get_transcript_start_index,
    remove_old_images,
)
from moobot.agent.typing_indicator import TypingIndicator
from moobot.constants import (
    AGENT_EMPTY_OUTPUT_MESSAGE,
    AGENT_REPLY_ALLOWED_MENTIONS,
    AGENT_SEND_MESSAGE_REMINDER,
    AGENT_SEND_MESSAGE_RETRY_LIMIT,
    AGENT_TURN_FAILED_MESSAGE,
)
from moobot.db.crud.agent import (
    cancel_cleared_running_turns,
    create_turn,
    get_active_conversation,
    get_channel_ids_with_queued_turns,
    get_next_queued_turn,
    get_or_create_active_conversation,
    reset_running_turns,
    set_last_seen_message_id,
    set_turn_completed,
    set_turn_failed,
    set_turn_running,
)
from moobot.db.session import Session
from moobot.storage import get_transcript, set_transcript

if TYPE_CHECKING:
    from moobot.discord.discord_bot import DiscordBot
    from moobot.discord.views.agent_action import AgentActionView

_logger = logging.getLogger(__name__)


@dataclass
class Turn:
    id: int
    conversation_id: int
    transcript_key: str
    last_seen_message_id: int | None
    message_id: int
    author_id: int
    author_name: str
    content: str


def get_channel_log_prefix(channel_id: int) -> str:
    return f"[channel {channel_id}]"


def get_turn_log_prefix(channel_id: int, turn_id: int) -> str:
    return f"{get_channel_log_prefix(channel_id)} [turn {turn_id}]"


def log_lines(prefix: str, text: str) -> None:
    _logger.info("\n".join(f"{prefix} {line}" for line in text.splitlines() or [""]))


def log_channel(channel_id: int, text: str) -> None:
    log_lines(get_channel_log_prefix(channel_id), text)


def log_turn(channel_id: int, turn_id: int, text: str) -> None:
    log_lines(get_turn_log_prefix(channel_id, turn_id), text)


def get_run_item_text(item: RunItem) -> str:
    if isinstance(item, ToolCallItem):
        raw_item = item.raw_item
        arguments = (
            raw_item.get("arguments")
            if isinstance(raw_item, dict)
            else getattr(raw_item, "arguments", None)
        )
        return f"Tool call {item.tool_name} ({item.call_id}): {arguments}"
    if isinstance(item, ToolCallOutputItem):
        return f"Tool output ({item.call_id}): {item.output}"
    if isinstance(item, MessageOutputItem):
        return f"Agent message: {ItemHelpers.text_message_output(item)}"
    if isinstance(item, ReasoningItem):
        reasoning = [summary.text for summary in item.raw_item.summary]
        reasoning.extend(content.text for content in item.raw_item.content or [])
        return f"Agent reasoning: {'\n'.join(reasoning)}"
    return f"Run item {item.type}: {item.to_input_item()}"


def log_run_items(channel_id: int, turn_id: int, items: list[RunItem]) -> None:
    for item in items:
        log_turn(channel_id, turn_id, get_run_item_text(item))


def get_authored_images(
    channel_messages: list[ChannelMessage],
    replied_message: ChannelMessage | None,
    message: Message,
    message_images: list[MessageImage],
) -> list[tuple[MessageImage, str]]:
    image_messages = [*channel_messages]
    if replied_message is not None and replied_message.id not in {m.id for m in channel_messages}:
        image_messages.append(replied_message)
    authored_images = [
        (image, format_author(m.author_name, m.author_username, m.author_id))
        for m in image_messages
        for image in m.images
    ]
    author = format_author(message.author.display_name, message.author.name, message.author.id)
    authored_images.extend((image, author) for image in message_images)
    return authored_images


def get_images_text(images: list[TurnImage]) -> str:
    return "\n".join(
        f"- {turn_image.image.name} from message {turn_image.image.message_id}:"
        f" {turn_image.image.url}"
        for turn_image in images
    )


def get_views_text(views: Sequence[AgentActionView]) -> str:
    return ", ".join(
        f"{view.label} (message {view.message.id if view.message else None})" for view in views
    )


class AgentWorker:
    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        self.tasks: dict[int, asyncio.Task[None]] = {}
        self.transcript_locks: dict[int, asyncio.Lock] = {}
        self.recovered = False

    def get_bot_user(self) -> discord.ClientUser:
        if self.bot.client.user is None:
            raise ValueError("Bot user is not set")
        return self.bot.client.user

    def get_channel(self, channel_id: int) -> Messageable:
        channel = self.bot.client.get_channel(channel_id)
        if isinstance(channel, Messageable):
            return channel
        return self.bot.client.get_partial_messageable(channel_id)

    def get_transcript_lock(self, channel_id: int) -> asyncio.Lock:
        return self.transcript_locks.setdefault(channel_id, asyncio.Lock())

    async def add_transcript_note(self, channel_id: int, text: str) -> None:
        try:
            async with self.get_transcript_lock(channel_id):
                with Session() as session:
                    conversation = get_active_conversation(session, channel_id)
                    transcript_key = conversation.transcript_key if conversation else None
                if transcript_key is None:
                    log_channel(
                        channel_id, f"No active conversation, skipping transcript note:\n{text}"
                    )
                    return
                transcript = await get_transcript(transcript_key)
                await set_transcript(
                    transcript_key,
                    [*transcript, {"role": "user", "content": get_system_reminder(text)}],
                )
            log_channel(channel_id, f"Added transcript note to {transcript_key}:\n{text}")
        except Exception:
            _logger.exception(
                f"{get_channel_log_prefix(channel_id)} Failed to add transcript note:\n{text}"
            )

    def queue_turn(self, message: Message) -> None:
        channel_id = message.channel.id
        content = get_message_content(message, self.get_bot_user())
        try:
            with Session() as session:
                conversation = get_or_create_active_conversation(session, channel_id)
                turn_id = create_turn(
                    session,
                    conversation_id=conversation.id,
                    message_id=message.id,
                    author_id=message.author.id,
                    author_name=message.author.display_name,
                    content=content,
                ).id
        except IntegrityError:
            _logger.warning(
                f"[channel {channel_id}] Message {message.id} is already queued, ignoring it"
            )
            return
        log_turn(
            channel_id,
            turn_id,
            f"Queued message {message.id} from {message.author.display_name}"
            f" ({message.author.id}):\n{content}",
        )
        self.start_worker(channel_id)

    def start_worker(self, channel_id: int) -> None:
        task = self.tasks.get(channel_id)
        if task is not None and not task.done():
            return
        self.tasks[channel_id] = asyncio.create_task(self.run_worker(channel_id))

    def start_queued_workers(self) -> None:
        with Session() as session:
            if not self.recovered:
                reset_count = reset_running_turns(session)
                cancelled_count = cancel_cleared_running_turns(session)
                _logger.info(
                    f"Reset {reset_count} running agent turns to queued and cancelled"
                    f" {cancelled_count} running agent turns on cleared conversations"
                )
                self.recovered = True
            channel_ids = get_channel_ids_with_queued_turns(session)
        _logger.info(f"Starting agent workers for channels with queued turns: {channel_ids}")
        for channel_id in channel_ids:
            self.start_worker(channel_id)

    async def run_worker(self, channel_id: int) -> None:
        try:
            while (turn := self.start_next_turn(channel_id)) is not None:
                await self.run_queued_turn(channel_id, turn)
        except asyncio.CancelledError:
            raise
        except Exception:
            _logger.exception(f"[channel {channel_id}] Agent worker stopped unexpectedly")

    def start_next_turn(self, channel_id: int) -> Turn | None:
        with Session() as session:
            conversation = get_active_conversation(session, channel_id)
            if conversation is None:
                return None
            db_turn = get_next_queued_turn(session, conversation.id)
            if db_turn is None:
                return None
            turn = Turn(
                id=db_turn.id,
                conversation_id=conversation.id,
                transcript_key=conversation.transcript_key,
                last_seen_message_id=(
                    int(conversation.last_seen_message_id)
                    if conversation.last_seen_message_id is not None
                    else None
                ),
                message_id=int(db_turn.message_id),
                author_id=int(db_turn.author_id),
                author_name=db_turn.author_name,
                content=db_turn.content,
            )
            set_turn_running(session, turn.id)
        return turn

    async def run_queued_turn(self, channel_id: int, turn: Turn) -> None:
        channel = self.get_channel(channel_id)
        message: Message | None = None
        prompt: str | None = None
        context: AgentContext | None = None
        try:
            try:
                message = await channel.fetch_message(turn.message_id)
            except discord.NotFound:
                log_turn(channel_id, turn.id, f"Message {turn.message_id} was deleted, skipping")
                with Session() as session:
                    set_turn_failed(session, turn.id, "The message was deleted before the turn ran")
                return

            async with self.get_transcript_lock(channel_id):
                async with TypingIndicator(channel) as typing_indicator:
                    transcript = await get_transcript(turn.transcript_key)
                    transcript_start_index = get_transcript_start_index(transcript)
                    channel_messages = await get_channel_context(
                        channel,
                        message,
                        turn.last_seen_message_id,
                        get_sent_message_ids(transcript),
                        self.get_bot_user(),
                    )
                    with Session() as session:
                        event = get_channel_event_data(session, self.bot.client, channel_id)
                    log_turn(
                        channel_id,
                        turn.id,
                        f"Started turn for message {turn.message_id} with {len(transcript)}"
                        f" transcript items and {len(channel_messages)} channel context messages",
                    )
                    if event is not None:
                        log_turn(channel_id, turn.id, f"Added context for event {event['id']}")
                    if transcript_start_index > 0:
                        log_turn(
                            channel_id,
                            turn.id,
                            f"Trimmed {transcript_start_index} older transcript items from the model"
                            " input",
                        )
                    replied_message = await get_replied_message(message, self.get_bot_user())
                    message_images = get_message_images(message)
                    turn_images = await get_turn_images(
                        self.bot.client.http,
                        get_authored_images(
                            channel_messages, replied_message, message, message_images
                        ),
                    )
                    prompt = get_turn_input(
                        get_current_channel_data(channel, channel_id, event),
                        channel_messages,
                        turn.author_name,
                        message.author.name,
                        turn.author_id,
                        turn.content,
                        event,
                        message_images,
                        replied_message,
                    )
                    log_turn(channel_id, turn.id, f"Prompt:\n{prompt}")
                    if turn_images:
                        log_turn(channel_id, turn.id, f"Images:\n{get_images_text(turn_images)}")
                    context = AgentContext(
                        bot=self.bot,
                        channel_id=channel_id,
                        author_id=turn.author_id,
                        author_name=turn.author_name,
                        message=message,
                        typing_indicator=typing_indicator,
                    )
                    result = await run_turn(
                        transcript[transcript_start_index:],
                        get_turn_content(prompt, turn_images),
                        context,
                    )
                    log_run_items(channel_id, turn.id, result.new_items)
                    result = await self.ensure_message_sent(channel_id, turn.id, result, context)

                if unsent_views := context.get_unsent_views():
                    await send_views(message.channel, unsent_views)
                if context.views:
                    log_turn(
                        channel_id, turn.id, f"Attached views: {get_views_text(context.views)}"
                    )
                await set_transcript(
                    turn.transcript_key,
                    remove_old_images(
                        [*transcript[:transcript_start_index], *result.to_input_list()]
                    ),
                )
            with Session() as session:
                set_last_seen_message_id(session, turn.conversation_id, turn.message_id)
                set_turn_completed(
                    session,
                    turn.id,
                    prompt=prompt,
                    output="\n\n".join(sent.text for sent in context.sent_messages),
                    response_message_id=context.sent_messages[-1].id,
                )
            log_turn(channel_id, turn.id, "Completed turn")
        except asyncio.CancelledError:
            raise
        except Exception:
            _logger.exception(f"{get_turn_log_prefix(channel_id, turn.id)} Turn failed")
            with Session() as session:
                set_turn_failed(session, turn.id, traceback.format_exc(), prompt)
            if message is not None and not (context is not None and context.sent_messages):
                await self.send_failure_reply(channel_id, turn.id, message)

    async def ensure_message_sent(
        self, channel_id: int, turn_id: int, result: RunResult, context: AgentContext
    ) -> RunResult:
        for _ in range(AGENT_SEND_MESSAGE_RETRY_LIMIT):
            if context.sent_messages:
                return result
            log_turn(
                channel_id, turn_id, "Agent finished without calling send_message, reminding it"
            )
            result = await continue_turn(
                result, get_system_reminder(AGENT_SEND_MESSAGE_REMINDER), context
            )
            log_run_items(channel_id, turn_id, result.new_items)
        if not context.sent_messages:
            _logger.warning(
                f"{get_turn_log_prefix(channel_id, turn_id)} Agent never called send_message,"
                " sending the fallback"
            )
            await send_message_text(context, AGENT_EMPTY_OUTPUT_MESSAGE)
        return result

    async def send_failure_reply(self, channel_id: int, turn_id: int, message: Message) -> None:
        try:
            await message.reply(
                AGENT_TURN_FAILED_MESSAGE.format(mention=message.author.mention),
                allowed_mentions=AGENT_REPLY_ALLOWED_MENTIONS,
            )
        except discord.HTTPException:
            _logger.exception(
                f"{get_turn_log_prefix(channel_id, turn_id)} Failed to send the failure reply"
            )
