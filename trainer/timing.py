"""Shared by the lightweight Modal clock and the Django process. Contains no ORM code."""

WINDOW_MINUTES = 10


def is_due(time_text, now, window=WINDOW_MINUTES):
    if not time_text:
        return False
    hh, mm = map(int, time_text.split(":"))
    return 0 <= now.hour * 60 + now.minute - (hh * 60 + mm) < window


def should_tick(schedule, now):
    # The marker is valid only on its original local day. It contains no profile information.
    if now.hour == 0 and now.minute == 5:
        return True
    marker = "@" + now.date().isoformat()
    return any(value == marker if value.startswith("@") else is_due(value, now) for value in schedule)
