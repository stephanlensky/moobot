from agents import Tool

from moobot.agent.tools.birthdays import clear_birthday, get_birthdays, set_birthday
from moobot.agent.tools.calendar_sync import start_calendar_sync, stop_calendar_sync
from moobot.agent.tools.channels import get_channels
from moobot.agent.tools.event_actions import create_event, delete_event, update_event
from moobot.agent.tools.events import get_events
from moobot.agent.tools.history import get_channel_history
from moobot.agent.tools.images import generate_image
from moobot.agent.tools.members import get_members
from moobot.agent.tools.messages import send_message
from moobot.agent.tools.reactions import add_reactions, get_reactions
from moobot.agent.tools.search import search_messages

TOOLS: list[Tool] = [
    send_message,
    generate_image,
    add_reactions,
    get_reactions,
    get_channel_history,
    search_messages,
    get_events,
    create_event,
    update_event,
    delete_event,
    get_birthdays,
    set_birthday,
    clear_birthday,
    start_calendar_sync,
    stop_calendar_sync,
    get_members,
    get_channels,
]
