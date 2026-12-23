from agents import Tool

from moobot.agent.tools.birthdays import clear_birthday, get_birthdays, set_birthday
from moobot.agent.tools.calendar_sync import start_calendar_sync, stop_calendar_sync
from moobot.agent.tools.channels import get_channels
from moobot.agent.tools.event_actions import create_event, delete_event, update_event
from moobot.agent.tools.events import get_events
from moobot.agent.tools.members import get_members
from moobot.agent.tools.messages import send_message
from moobot.agent.tools.reactions import add_reactions, get_reactions

TOOLS: list[Tool] = [
    send_message,
    add_reactions,
    get_reactions,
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
