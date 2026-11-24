from datetime import UTC, datetime, timedelta
from itertools import pairwise

from tss.archive.sync import floor_to_step, latest_closed_open, windows

T5 = timedelta(minutes=5)
T4H = timedelta(hours=4)


def test_floor_and_latest_closed() -> None:
    now = datetime(2026, 10, 31, 16, 17, 30, tzinfo=UTC)
    assert floor_to_step(now, T5) == datetime(2026, 10, 31, 16, 15, tzinfo=UTC)
    assert latest_closed_open(now, T5) == datetime(2026, 10, 31, 16, 10, tzinfo=UTC)
    assert latest_closed_open(now, T4H) == datetime(2026, 10, 31, 12, 0, tzinfo=UTC)
    on_edge = datetime(2026, 10, 31, 16, 15, tzinfo=UTC)
    assert latest_closed_open(on_edge, T5) == datetime(2026, 10, 31, 16, 10, tzinfo=UTC)


def test_windows_cover_range_without_overlap() -> None:
    start = datetime(2026, 8, 1, tzinfo=UTC)
    last = datetime(2026, 10, 30, tzinfo=UTC)
    ws = list(windows(start, last, T5, max_bars=1900))
    assert ws[0][0] == start and ws[-1][1] == last
    for (_, b), (a2, _) in pairwise(ws):
        assert a2 == b + T5
    assert all((b - a) / T5 + 1 <= 1900 for a, b in ws)
    assert len(ws) == 14  # ~25.9k bars / 1900


def test_windows_empty_when_up_to_date() -> None:
    t = datetime(2026, 10, 31, tzinfo=UTC)
    assert list(windows(t + T5, t, T5)) == []
