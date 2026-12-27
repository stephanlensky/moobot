from datetime import timedelta

from discord import AllowedMentions

CALENDAR_SYNC_ENABLE_DM_TEMPLATE = (
    "**Mooooo!** :cow:\n\nTo finish setting up {label},"
    " [authorize access to your Google account]({auth_url}).\n\nAfter authorizing access,"
    " {description} will be automatically synced to your Google Calendar."
    "\n\n-# Don't use Google Calendar? [Set up a different app]({setup_url})"
)
CALENDAR_SYNC_FEED_DM_TEMPLATE = (
    "**Mooooo!** :cow:\n\nHere's your link for {label}. Add it to your calendar app the same way as"
    " the last one, and keep it private:\n{feed_url}"
    "\n\n-# [Use a different app]({setup_url})"
)
CALENDAR_SYNC_ALREADY_ENABLED_DM = (
    "Hm... {label} is already enabled, so I won't do anything. To disable it, remove your reaction"
    " on the calendar page or ask me to stop it."
)
CALENDAR_SYNC_NOT_ENABLED_DM = "Hm... {label} isn't enabled, so there's nothing to disable."
CALENDAR_SYNC_DISABLE_DM = "Your {label} has been successfully disabled."
CALENDAR_SYNC_SETUP_COMPLETE_DM = (
    "Your {label} has been set up successfully.\n\n-# [Use a different app]({setup_url})"
)
CALENDAR_SYNC_NOT_AUTHORIZED_DM = (
    "Hi {name}, I just tried syncing to your {provider}, but it seems like Moobot's authorization"
    " has either expired or been revoked, so all of your calendar syncing has been disabled.\n\nIf"
    " you would like to continue syncing, please set it up again by removing and re-adding your"
    " reaction on the calendar page, or by asking me to set up sync again."
)

DISCORD_MESSAGE_LENGTH_LIMIT = 2000
AGENT_CONTEXT_MESSAGE_LIMIT = 25
AGENT_TRANSCRIPT_TURN_LIMIT = 30
AGENT_TURN_FAILED_MESSAGE = "Sorry {mention}! Something went wrong while I was working on that."
AGENT_EMPTY_OUTPUT_MESSAGE = "moo?? i forgot what i was gonna say"
AGENT_CONVERSATION_CLEARED_MESSAGE = "Okay, I've cleared our conversation in this channel."
AGENT_NO_CONVERSATION_MESSAGE = "There's no conversation to clear in this channel."
AGENT_ACTION_VIEW_TIMEOUT = timedelta(minutes=15)
AGENT_BUTTON_ATTEMPT_TTL = timedelta(hours=1)
AGENT_BUTTON_EASTER_EGG_ATTEMPTS = 30
AGENT_NOT_YOUR_BUTTON_MESSAGES: list[tuple[int, list[str]]] = [
    (
        1,
        [
            "not ur button bozo",
            "hands off moo",
            "moo hey thats not ur button. ask me urself if u want one",
            "nope. not urs moo",
        ],
    ),
    (
        3,
        [
            "still not ur button",
            "moo. MOO. not yours",
            "u can keep clicking but its still not ur button",
            "mooo stop thats somebody elses",
        ],
    ),
    (
        6,
        [
            "this isnt ur button, are u stupid?",
            "do u know how to read?",
            "moo im begging u. NOT. YOURS.",
            "even the chickens know this isnt ur button",
        ],
    ),
    (
        11,
        [
            "im telling the farmer",
            "every click makes me lose a stomach",
            "moo ok ur actually scaring the herd now",
            "i have 4 stomachs and all of them are disappointed in u",
            "the farmer has been notified. hes coming. moo",
        ],
    ),
    (
        21,
        [
            "ok at this point i respect the commitment. still no",
            "uve clicked this more times than ive been milked today",
            "moo... do u not have grass to eat or smth",
            "this is genuinely impressive. still not ur button tho",
            "i would simply stop. but u wont. moo",
        ],
    ),
]
AGENT_ACTION_ALREADY_USED_MESSAGE = "mooo that button already got used"
AGENT_REPLY_ALLOWED_MENTIONS = AllowedMentions(
    everyone=False, roles=False, users=True, replied_user=True
)
AGENT_TRANSCRIPT_NOTE_PREFIX = "Button update:"
AGENT_SYSTEM_REMINDER_TAG = "system-reminder"
AGENT_SEND_MESSAGE_REMINDER = (
    "Your reply was not sent. Text you write outside of send_message is never shown to anyone,"
    " so the user saw nothing. Call the send_message tool now with the message you want them to"
    ' see, then write just "Done."'
)
AGENT_SEND_MESSAGE_LIMIT = 30
AGENT_SEND_MESSAGE_RETRY_LIMIT = 2
AGENT_REACTION_LIMIT = 20
AGENT_REACTION_USER_LIMIT = 50
AGENT_HISTORY_DEFAULT_LIMIT = 25
AGENT_HISTORY_MAX_LIMIT = 50
AGENT_SEARCH_PAGE_SIZE = 25
AGENT_SEARCH_MAX_OFFSET = 9975
AGENT_SEARCH_INDEX_RETRY_LIMIT = 3
AGENT_IMAGE_FILENAME = "moobot.png"
AGENT_IMAGE_MAX_BYTES = 20 * 1024 * 1024
AGENT_IMAGE_MAX_SIZE = 1024
AGENT_IMAGE_QUALITY = 85
AGENT_TURN_IMAGE_LIMIT = 8
AGENT_TRANSCRIPT_IMAGE_TURN_LIMIT = 3
AGENT_OMITTED_IMAGE_TEXT = "[image no longer available]"
AGENT_DRAWING_MIN_SIZE = 32
AGENT_DRAWING_MAX_SIZE = 800
AGENT_DRAWING_DISPLAY_SIZE = 512
AGENT_DRAWING_COMMAND_LIMIT = 300
AGENT_DRAWING_COORDINATE_LIMIT = 10000
AGENT_DRAWING_BRUSH_LIMIT = 40
AGENT_DRAWING_MAX_WHITE_FRACTION = 0.75
AGENT_DRAWING_COLORS = {
    "black": (0, 0, 0),
    "white": (255, 255, 255),
    "gray": (127, 127, 127),
    "red": (237, 28, 36),
    "orange": (255, 127, 39),
    "yellow": (255, 242, 0),
    "green": (34, 177, 76),
    "blue": (63, 72, 204),
    "sky": (0, 162, 232),
    "purple": (163, 73, 164),
    "pink": (255, 174, 201),
    "brown": (185, 122, 87),
}
AGENT_EVENT_CREATED_MESSAGES = [
    "ok {name} is on the calendar moo. dont be late",
    "mooo {name} is official now. its on teh calendar",
    "{mention} added {name} moo. ok im kinda excited ngl",
    "done moo {name} is in. MOOO",
    "{name} is happening!! its on the calendar now mooooo",
    "added {name}. bring snacks moo",
    "{name} is on the calendar moo. clearing my grazing schedule",
    "{name} is in moo\nwait theres a fly\nok anyway its on the calendar",
    "mooo {name} is on teh calendar\n*the",
    "ok {name} exists now. sooo ready moo",
    "{mention} made {name} happen moo. see u there",
]
AGENT_EVENT_UPDATED_MESSAGES = [
    "ok updated {name} moo. its all fxied",
    "mooo {name} got changed. check the calendar",
    "{mention} updated {name} moo. calendar is all up to date",
    "done. {name} is updated m o o",
    "ok {name} is sorted now moo... i think. yea it is",
    "{name} is updated moo\ncalendar looks good",
    "mooo ok {name} is diffrent now\n*different",
    "updated {name}. noted in my brain moo",
    "{mention} changed {name} moo. all set",
    "ok {name} is all fixed up moooo",
]
AGENT_EVENT_DELETED_MESSAGES = [
    "ok {name} is gone moo. rip",
    "mooo deleted {name}. its off the calendar",
    "{mention} deleted {name} moo. sad but ok",
    "{name} is no more. MOO",
    "done moo {name} got deleted. nooooo",
    "{name} is gone. i was gonna go to that moo",
    "ok {name} is off the calendar moo",
    "moo... {name} is gone\ngonna go stare at a fence for a bit",
    "{name} has left the pasture. moooooo",
    "deleted {name} moo. pour one out",
]
AGENT_EVENT_DELETE_CANCELLED_MESSAGES = [
    "ok not deleting {name} moo. it lives",
    "phew moo {name} stays on the calendar",
    "{mention} changed their mind. {name} is safe moo",
    "mooo ok {name} is staying. good",
    "nvm then. {name} isnt going anywhere moo",
    "ok {name} survives moo",
    "cancelled. {name} is still on. moooo",
    "{name} lives\nMOO",
    "ok keeping {name} moo. i liked that one anyway",
    "{name} stays on the calendar moo. crisis averted",
]
AGENT_CALENDAR_SYNC_STARTED_MESSAGES = [
    "ok {mention} check ur dms for the {name} stuff moo",
    "mooo sent u a dm {mention}. {name} is almost set up",
    "{mention} check ur dms moo. {name} is like one click away",
    "slid into ur dms {mention} moo. finish the {name} there",
    "ok dm sent moo\ngo finish the {name} thing {mention}",
    "{name} is happening moo. check ur dms {mention}",
    "mooo {mention} ur dms have the {name} stuff. go go go",
    "check ur dms {mention}\nwait theres a bird\nok yea the {name} stuff is in there moo",
    "ok {mention} dm'd u moo. {name} is basically done",
    "{mention} ur {name} stuff is in ur dms moooo",
]
AGENT_CALENDAR_SYNC_STOPPED_MESSAGES = [
    "ok {mention} {name} is off moo",
    "mooo stopped the {name} for {mention}. sent u a dm",
    "{name} is off now {mention} moo. ur calendar can rest",
    "done moo no more {name} for {mention}",
    "ok {name} is turned off moo\nfreedom",
    "{mention} turned off {name} moo. check ur dms",
    "stopped {name} moo. byeee",
    "ok {mention} {name} is gone moo. ur calendar is free",
    "mooo {name} is off {mention}. it was fun while it lasted",
    "{name} is off moo. back to grazing",
]
AGENT_CALENDAR_SYNC_DM_FAILED_MESSAGE = (
    "moo i couldnt dm u. turn on dms from server members in ur privacy settings and ask me again"
)
