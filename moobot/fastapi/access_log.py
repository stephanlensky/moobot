import logging
import re

TOKEN_PATH_PATTERN = re.compile(r"(/calendars/|/calendar_setup/)[^/?.\s]+")


def redact_tokens(record: logging.LogRecord) -> bool:
    if isinstance(record.args, tuple):
        record.args = tuple(
            TOKEN_PATH_PATTERN.sub(r"\1[redacted]", arg) if isinstance(arg, str) else arg
            for arg in record.args
        )
    return True


def redact_access_log_tokens() -> None:
    logging.getLogger("uvicorn.access").addFilter(redact_tokens)
