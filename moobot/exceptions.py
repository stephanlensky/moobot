class CalendarAuthorizationError(Exception):
    pass


class CaldavError(Exception):
    pass


class CaldavAddressError(CaldavError):
    pass


class CaldavConnectionError(CaldavError):
    pass
