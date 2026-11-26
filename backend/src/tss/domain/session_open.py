"""Session-open window used by the MACD paper SHADOW copy (never by the live copy).

Same timing as research/s6_macd_tm_combo.py: judged on the last 5m bar closed at or before the
setup time. A setup is inside the window when that bar closed no more than `minutes` after the
latest session open at or before the bar's open: 00:00 UTC, 01:00 UTC or 09:30 New York.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")
BAR_S = 300


def latest_open(ts: int) -> int:
    """Latest session open (epoch seconds) at or before ts."""
    day = datetime.fromtimestamp(ts, UTC).date()
    best = 0
    for d in (day - timedelta(days=1), day):
        midnight = datetime(d.year, d.month, d.day, tzinfo=UTC)
        new_york = datetime(d.year, d.month, d.day, 9, 30, tzinfo=NEW_YORK)
        for opened in (midnight, midnight + timedelta(hours=1), new_york):
            o = int(opened.timestamp())
            if best < o <= ts:
                best = o
    return best


def in_session_open_window(minute_of_time: int, minutes: int) -> bool:
    """minute_of_time = epoch minute of the setup time; minutes <= 0 means the filter is off."""
    if minutes <= 0:
        return False
    bar_open = (minute_of_time * 60 // BAR_S) * BAR_S - BAR_S
    return bar_open + BAR_S - latest_open(bar_open) <= minutes * 60
