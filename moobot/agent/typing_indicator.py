from __future__ import annotations

from contextlib import AsyncExitStack
from types import TracebackType
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from discord.abc import Messageable


class TypingIndicator:
    def __init__(self, channel: Messageable) -> None:
        self.channel = channel
        self.stack: AsyncExitStack | None = None

    async def start(self) -> None:
        if self.stack is not None:
            return
        stack = AsyncExitStack()
        await stack.enter_async_context(self.channel.typing())
        self.stack = stack

    async def stop(self) -> None:
        if self.stack is None:
            return
        stack = self.stack
        self.stack = None
        await stack.aclose()

    async def __aenter__(self) -> Self:
        await self.start()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.stop()
