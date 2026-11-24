"""Long / Short candidate rule (domain/setups.py): pure, no database."""

from datetime import UTC, datetime, timedelta

from tss.domain.setups import EventRef, TfView, classify, recent_events

T15 = datetime(2026, 10, 7, 10, 0, tzinfo=UTC)  # close of the newest 15m bar
T1H = datetime(2026, 10, 7, 10, 0, tzinfo=UTC)  # close of the newest 1h bar
T5 = T15 + timedelta(minutes=5)


def v15(*events: tuple[str, int], at: datetime = T15) -> TfView:
    return TfView("15m", at, "UP", tuple(EventRef(e, a, False) for e, a in events))


def v1h(*events: tuple[str, int], at: datetime = T1H) -> TfView:
    return TfView("1h", at, "UP", tuple(EventRef(e, a, False) for e, a in events))


def v5(at: datetime = T5) -> TfView:
    return TfView("5m", at, "UP", ())


def test_recent_bull_t_on_15m_is_a_long_candidate() -> None:
    s = classify([v5(), v15(("BULL_T", 1)), v1h()])
    assert s is not None and s.bias == "long"
    assert (s.trigger.timeframe, s.trigger.event, s.trigger.bars_ago) == ("15m", "BULL_T", 1)
    assert s.trigger_bar_close_time == T15 - timedelta(minutes=15)
    assert s.minutes_ago == 20  # bar closed 10:45, freshest row (5m) closed 10:05
    assert (s.score, s.factors) == (1, "15m bullT 1")


def test_all_six_events_count_with_their_side() -> None:
    for event, bias in (
        ("BUY", "long"),
        ("BULL_T", "long"),
        ("TD_BULL", "long"),
        ("SELL", "short"),
        ("BEAR_T", "short"),
        ("TD_BEAR", "short"),
    ):
        s = classify([v15((event, 0))])
        assert s is not None and s.bias == bias, event


def test_window_is_three_bars_on_15m_and_two_on_1h() -> None:
    assert classify([v15(("BUY", 2))]) is not None  # 3rd bar back is still in
    assert classify([v15(("BUY", 3))]) is None
    assert classify([v1h(("SELL", 1))]) is not None
    assert classify([v1h(("SELL", 2))]) is None
    assert classify([v15(("BUY", 1))], {"15m": 1, "1h": 1}) is None  # configurable


def test_both_timeframes_are_shown_side_by_side() -> None:
    s = classify([v5(), v15(("BEAR_T", 2)), v1h(("TD_BEAR", 0))])
    assert s is not None and s.bias == "short" and s.score == 2
    assert [(h.timeframe, h.event) for h in s.hits] == [("15m", "BEAR_T"), ("1h", "TD_BEAR")]
    assert s.factors == "15m bearT 2 · 1h TD 0"
    assert s.trigger.timeframe == "1h" and s.trigger.bars_ago == 0  # 10:00 beats 09:30


def test_newest_event_decides_the_side_and_the_other_side_is_not_listed() -> None:
    s = classify([v15(("BULL_T", 0)), v1h(("SELL", 0))])  # same close time: the 15m wins
    assert s is not None and s.bias == "long" and [h.timeframe for h in s.hits] == ["15m"]
    s = classify([v15(("BEAR_T", 2)), v1h(("BUY", 0))])  # 1h event closed 10:00, 15m one 09:30
    assert s is not None and s.bias == "long" and s.trigger.timeframe == "1h"


def test_newest_event_of_the_timeframe_is_the_one_shown() -> None:
    s = classify([v15(("BUY", 0), ("BUY", 2))])
    assert s is not None and s.hits[0].bars_ago == 0


def test_4h_trend_is_reported_never_a_filter() -> None:
    against = TfView("15m", T15, "UP", (EventRef("BUY", 0, True),))
    assert classify([against]).against_htf is True  # type: ignore[union-attr]
    td = TfView("15m", T15, "UP", (EventRef("TD_BULL", 0, None),))
    assert classify([td]).against_htf is None  # type: ignore[union-attr]


def test_stale_or_missing_rows_give_no_candidate() -> None:
    assert classify([]) is None
    assert classify([v5()]) is None  # only 5m, never a source
    assert classify([v15()]) is None  # no events
    old_15m = v15(("BUY", 0), at=T5 - timedelta(minutes=40))  # 15m row stopped updating
    assert classify([v5(), old_15m]) is None
    assert classify([v5(), v15(("BUY", 0), at=T5 - timedelta(minutes=30))]) is not None
    stale_1h = v1h(("SELL", 0), at=T5 - timedelta(minutes=80))
    assert classify([v5(), stale_1h]) is None


def test_recent_events_merges_the_newest_event() -> None:
    stored = [("BUY", T15 - timedelta(minutes=30), False)]
    refs = recent_events(T15, "15m", stored, "BULL_T", 0, True)
    assert refs == (EventRef("BULL_T", 0, True), EventRef("BUY", 2, False))
