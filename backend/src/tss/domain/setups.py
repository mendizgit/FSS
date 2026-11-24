"""Long / Short candidate list (pure, no database). One definition shared by the API and alerts.

FGI Replica V3 events only: a coin is listed when its newest closed bars printed a trend-change
event on the 15m or the 1H chart:
  long  = BUY, bullT (M turned up: price broke out of the held R band) or TD bull
  short = SELL, bearT (M turned down: price broke out of the held S band) or TD bear
"Recent" is a window of closed bars per timeframe (default 15m: 3 bars, 1H: 2 bars). No SAR,
StochRSI, score or 1H gate: those are checked by the user on TradingView. The 4H SuperTrend is
reported (against_htf) and never filters. Each bar stores one event (priority BUY > SELL >
bullT > bearT > TD), so a TD on the same bar as a bullT / bearT shows as the bullT / bearT.
Timeframes are shown side by side: the bias comes from the newest event; a timeframe's cell only
holds events of that bias.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

EVENTS = ("BUY", "SELL", "BULL_T", "BEAR_T", "TD_BULL", "TD_BEAR")
BULL_EVENTS = frozenset({"BUY", "BULL_T", "TD_BULL"})
BEAR_EVENTS = frozenset({"SELL", "BEAR_T", "TD_BEAR"})
EVENT_LABEL = {
    "BUY": "BUY",
    "SELL": "SELL",
    "BULL_T": "bullT",
    "BEAR_T": "bearT",
    "TD_BULL": "TD",
    "TD_BEAR": "TD",
}
BAR_MINUTES = {"5m": 5, "15m": 15, "1h": 60}
SETUP_TIMEFRAMES = ("15m", "1h")  # display and tie-break order
DEFAULT_WINDOWS = {"15m": 3, "1h": 2}  # closed bars, the newest included
ROW_LAG_SLACK = timedelta(minutes=15)  # a timeframe's newest bar may trail the freshest row by
# its bar length plus this; older means that timeframe stopped updating
EVENT_MAX_BARS = 20  # events further back are not reported
EVENT_LOOKBACK = timedelta(hours=11)  # stored events read per run (covers 10 hourly bars)


@dataclass(frozen=True)
class EventRef:
    event: str
    bars_ago: int  # bars before the timeframe's newest closed bar
    against_htf: bool | None


@dataclass(frozen=True)
class TfView:
    timeframe: str
    bar_close_time: datetime  # newest closed bar of this timeframe
    m_trend: str  # UP | DOWN | NONE
    events: tuple[EventRef, ...]  # newest first
    entry_long: bool | None = None  # stored v4 entry flags, no longer used by the list
    entry_short: bool | None = None
    long_score: int | None = None
    short_score: int | None = None
    long_factors: str | None = None
    short_factors: str | None = None
    htf_dir: int | None = None  # 4H SuperTrend: -1 bull, 1 bear, 0 unknown
    stoch_dir: int | None = None


@dataclass(frozen=True)
class Hit:
    timeframe: str
    event: str  # BUY | SELL | BULL_T | BEAR_T | TD_BULL | TD_BEAR
    bars_ago: int  # 0 = the timeframe's newest closed bar
    bar_close_time: datetime  # close of the bar the event printed on
    minutes_ago: int  # minutes since that bar closed (at the freshest row)
    against_htf: bool | None


@dataclass(frozen=True)
class Setup:
    bias: str  # long | short
    hits: tuple[Hit, ...]  # one per timeframe that has an event of this bias, 15m first
    trigger: Hit  # the newest hit (alert reference)
    against_htf: bool | None  # of the trigger event; informational only

    @property
    def trigger_timeframe(self) -> str:
        return self.trigger.timeframe

    @property
    def trigger_bar_close_time(self) -> datetime:
        return self.trigger.bar_close_time

    @property
    def minutes_ago(self) -> int:
        return self.trigger.minutes_ago

    @property
    def score(self) -> int:
        return len(self.hits)  # timeframes that agree (1 or 2)

    @property
    def factors(self) -> str:
        """Compact text (fits the 24-char column): '15m bullT 1 · 1h TD 0' (bars ago)."""
        return " · ".join(
            f"{h.timeframe} {EVENT_LABEL.get(h.event, h.event)} {h.bars_ago}" for h in self.hits
        )


def recent_events(
    bar_close_time: datetime,
    timeframe: str,
    stored: list[tuple[str, datetime, bool | None]],
    last_event: str,
    bars_ago: int | None,
    last_against_htf: bool | None,
) -> tuple[EventRef, ...]:
    """Stored events (event, bar_close_time, against_htf) plus the row's own newest event.

    Events are stored only from the 3 newest bars of each run, so the newest event is merged in
    from the full-history computation when it was never stored.
    """
    secs = BAR_MINUTES.get(timeframe, 5) * 60
    refs: list[EventRef] = []
    for event, closed_at, against in stored:
        ago = round((bar_close_time - closed_at).total_seconds() / secs)
        if 0 <= ago <= EVENT_MAX_BARS:
            refs.append(EventRef(event, ago, against))
    if (
        last_event in EVENTS
        and bars_ago is not None
        and bars_ago <= EVENT_MAX_BARS
        and not any(r.event == last_event and r.bars_ago == bars_ago for r in refs)
    ):
        refs.append(EventRef(last_event, bars_ago, last_against_htf))
    refs.sort(key=lambda r: r.bars_ago)
    return tuple(refs)


def _hits(view: TfView, window: int, reference: datetime, bias_events: frozenset[str]) -> list[Hit]:
    step = timedelta(minutes=BAR_MINUTES[view.timeframe])
    out: list[Hit] = []
    for ref in view.events:
        if ref.event not in bias_events or ref.bars_ago >= window:
            continue
        closed = view.bar_close_time - step * ref.bars_ago
        out.append(
            Hit(
                timeframe=view.timeframe,
                event=ref.event,
                bars_ago=ref.bars_ago,
                bar_close_time=closed,
                minutes_ago=max(0, round((reference - closed).total_seconds() / 60)),
                against_htf=ref.against_htf,
            )
        )
    return out  # views list events newest first


def classify(views: list[TfView], windows: dict[str, int] | None = None) -> Setup | None:
    """The coin's Long / Short candidate, or None when no event of the window is in sight."""
    win = DEFAULT_WINDOWS if windows is None else windows
    if not views:
        return None
    reference = max(v.bar_close_time for v in views)
    usable = [
        v
        for v in views
        if v.timeframe in win
        and v.timeframe in SETUP_TIMEFRAMES
        and reference - v.bar_close_time
        <= timedelta(minutes=BAR_MINUTES[v.timeframe]) + ROW_LAG_SLACK
    ]
    # the bias is the side of the newest event over both timeframes (tie: the 15m)
    best: tuple[int, int, str] | None = None
    for v in usable:
        for bias, events in (("long", BULL_EVENTS), ("short", BEAR_EVENTS)):
            for h in _hits(v, win[v.timeframe], reference, events)[:1]:
                key = (h.minutes_ago, SETUP_TIMEFRAMES.index(v.timeframe), bias)
                if best is None or key < best:
                    best = key
    if best is None:
        return None
    bias = best[2]
    events = BULL_EVENTS if bias == "long" else BEAR_EVENTS
    hits: list[Hit] = []
    for tf in SETUP_TIMEFRAMES:
        view = next((v for v in usable if v.timeframe == tf), None)
        if view is not None:
            found = _hits(view, win[tf], reference, events)
            if found:
                hits.append(found[0])
    trigger = min(hits, key=lambda h: (h.minutes_ago, SETUP_TIMEFRAMES.index(h.timeframe)))
    return Setup(bias=bias, hits=tuple(hits), trigger=trigger, against_htf=trigger.against_htf)
