from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from discord import ClientUser, Message

    from moobot.agent.typing_indicator import TypingIndicator
    from moobot.discord.discord_bot import DiscordBot
    from moobot.discord.views.agent_action import AgentActionView


@dataclass
class SentMessage:
    id: int
    channel_id: int
    text: str


@dataclass
class AgentContext:
    bot: DiscordBot
    channel_id: int
    author_id: int
    author_name: str
    message: Message
    views: list[AgentActionView] = field(default_factory=list)
    sent_messages: list[SentMessage] = field(default_factory=list)
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    typing_indicator: TypingIndicator | None = None

    def get_bot_user(self) -> ClientUser:
        if self.bot.client.user is None:
            raise ValueError("Bot user is not set")
        return self.bot.client.user

    def get_unsent_views(self) -> list[AgentActionView]:
        return [view for view in self.views if view.message is None]

    async def start_typing(self) -> None:
        if self.typing_indicator is not None:
            await self.typing_indicator.start()

    async def stop_typing(self) -> None:
        if self.typing_indicator is not None:
            await self.typing_indicator.stop()

    def get_reply_to(self) -> Message | None:
        if any(sent.channel_id == self.channel_id for sent in self.sent_messages):
            return None
        return self.message
