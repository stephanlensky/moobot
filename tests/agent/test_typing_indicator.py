import asyncio
from unittest.mock import MagicMock

from moobot.agent.typing_indicator import TypingIndicator


def _get_channel() -> MagicMock:
    channel = MagicMock()
    channel.typing.return_value.__aenter__.return_value = None
    channel.typing.return_value.__aexit__.return_value = None
    return channel


def test_typing_indicator__start_twice__enters_typing_once() -> None:
    channel = _get_channel()
    typing_indicator = TypingIndicator(channel)

    async def run() -> None:
        await typing_indicator.start()
        await typing_indicator.start()

    asyncio.run(run())

    channel.typing.assert_called_once()
    channel.typing.return_value.__aenter__.assert_awaited_once()


def test_typing_indicator__stop__exits_typing_and_can_start_again() -> None:
    channel = _get_channel()
    typing_indicator = TypingIndicator(channel)

    async def run() -> None:
        await typing_indicator.start()
        await typing_indicator.stop()
        await typing_indicator.stop()
        await typing_indicator.start()

    asyncio.run(run())

    assert channel.typing.call_count == 2
    channel.typing.return_value.__aexit__.assert_awaited_once()


def test_typing_indicator__context_manager__stops_on_exit() -> None:
    channel = _get_channel()

    async def run() -> None:
        async with TypingIndicator(channel):
            pass

    asyncio.run(run())

    channel.typing.return_value.__aenter__.assert_awaited_once()
    channel.typing.return_value.__aexit__.assert_awaited_once()
