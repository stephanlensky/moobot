from cryptography.fernet import Fernet

from moobot.settings import get_settings

settings = get_settings()


def _get_fernet() -> Fernet:
    if settings.caldav_encryption_key is None:
        raise ValueError("CALDAV_ENCRYPTION_KEY is not set")
    return Fernet(settings.caldav_encryption_key)


def encrypt(value: str) -> str:
    return _get_fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return _get_fernet().decrypt(value.encode()).decode()
