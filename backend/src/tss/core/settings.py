"""Settings: env via pydantic-settings (secrets as SecretStr) + validated YAML config."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from pydantic import ValidationError as PydanticValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from tss.core.errors import ConfigError

COMPONENT = "settings"
PHASE = "startup"
EXIT_CONFIG = 78  # EX_CONFIG

_BACKEND_DIR = Path(__file__).resolve().parents[3]
_REPO_ROOT = _BACKEND_DIR.parent


class Settings(BaseSettings):
    """Environment settings. Never print this object (it holds secrets)."""

    model_config = SettingsConfigDict(
        env_file=(_REPO_ROOT / ".env", _BACKEND_DIR / ".env"),
        extra="ignore",
        case_sensitive=False,
    )

    database_url: SecretStr
    display_tz: str = "Asia/Kolkata"
    retention_days: int = Field(default=5, ge=1)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    cryptopanic_api_key: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None  # Phase 5
    telegram_chat_id: str | None = None  # Phase 5
    telegram_alerts: str = "on"  # "off" pauses alerts without removing the credentials

    @property
    def telegram_configured(self) -> bool:
        """Credentials present (an empty value in .env counts as unset)."""
        token = (
            self.telegram_bot_token.get_secret_value().strip() if self.telegram_bot_token else ""
        )
        return bool(token and (self.telegram_chat_id or "").strip())

    @property
    def telegram_paused(self) -> bool:
        """TELEGRAM_ALERTS=off (also false / 0 / no / paused) pauses the notifier."""
        return self.telegram_alerts.strip().lower() in {"off", "false", "0", "no", "paused"}

    @property
    def telegram_enabled(self) -> bool:
        """Alerts are sent only with credentials and while not paused."""
        return self.telegram_configured and not self.telegram_paused


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class UniverseCfg(_Strict):
    quote_asset: str
    refresh_hours: int = Field(gt=0)
    pinned_symbols: list[str]


class SignalsCfg(_Strict):
    majors: list[str]
    min_other_factors: int = Field(default=2, ge=0, le=4)  # stored v4 entry flags only (paper)
    alert_cooldown_minutes: int = Field(default=30, ge=0)  # per symbol and side
    # candidate list: closed bars (newest included) in which a BUY/SELL/bullT/bearT/TD counts
    window_bars_15m: int = Field(default=3, ge=1, le=9)
    window_bars_1h: int = Field(default=2, ge=1, le=9)

    @property
    def windows(self) -> dict[str, int]:
        return {"15m": self.window_bars_15m, "1h": self.window_bars_1h}


class ArchiveCfg(_Strict):
    """Market-data archive: closed bars kept in a separate database for backtests."""

    enabled: bool = False
    database: str = "tss_archive"
    pool_size: int = Field(default=150, gt=0)  # top USDT perpetuals by 24h turnover
    intervals: list[str] = Field(default_factory=lambda: ["5m", "15m", "1h", "4h"])
    backfill_days: int = Field(default=90, gt=0)
    concurrency: int = Field(default=4, gt=0, le=10)
    keep_known: bool = True  # also keep syncing every symbol already archived (False = pool only)


class MacdShadowCfg(_Strict):
    """Second paper copy with the session-open filter, compared against the live paper copy.
    It never changes what the live copy does."""

    enabled: bool = False
    session_open_block_min: int = Field(default=60, gt=0, le=240)
    review_min_live_trades: int = Field(default=100, gt=0)  # live trades since the shadow start
    review_min_days: int = Field(default=7, gt=0)  # trading days since the shadow start


class MacdPaperCfg(_Strict):
    """MACD triple-divergence paper test (dummy money, simulation only). Strategy rules are the
    spec defaults in domain/macd_triple_div.py; only the run settings live here."""

    enabled: bool = False
    pool_size: int = Field(default=50, gt=0)  # top USDT perpetuals by 24h turnover
    window_start_ist: str = Field(default="05:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    window_end_ist: str = Field(default="00:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    daily_profit_usdt: float = Field(default=100.0, gt=0)  # halt rest of the day at this net gain
    daily_loss_pct: float = Field(
        default=0.03, ge=0
    )  # halt at this loss of start-of-day equity; 0 = no loss cap
    start_balance_usdt: float = Field(default=300.0, gt=0)
    max_leverage: float = Field(default=10.0, gt=0)
    slippage_ticks: int = Field(default=1, ge=0)
    require_level: bool = True
    runner_mode: bool = False
    stop_cooldown: int = Field(default=0, ge=0)  # SL exits per symbol per day before it is skipped
    min_stop_pct: float = Field(default=0.0, ge=0)  # skip setups with entry-to-SL below this share
    max_catchup_minutes: int = Field(default=120, gt=0)  # bars replayed after a restart/gap
    concurrency: int = Field(default=5, gt=0, le=10)
    shadow: MacdShadowCfg = Field(default_factory=MacdShadowCfg)

    def window_utc_minutes(self) -> tuple[int, int]:
        """Trading window as (start, end) minutes of the UTC day; end <= start means it wraps
        past UTC midnight. IST is UTC+05:30 all year (no DST)."""

        def conv(hhmm: str) -> int:
            h, mi = hhmm.split(":")
            return (int(h) * 60 + int(mi) - 330) % 1440

        return conv(self.window_start_ist), conv(self.window_end_ist)

    def in_window(self, minute_of_day_utc: int) -> bool:
        a, b = self.window_utc_minutes()
        t = minute_of_day_utc
        return a <= t < b if a < b else (t >= a or t < b)


class LiquidityCfg(_Strict):
    min_turnover_24h_usdt: float = Field(ge=0)
    min_oi_notional_usdt: float = Field(ge=0)


class KlineCfg(_Strict):
    interval: str
    backfill_bars: int = Field(gt=0)


class MomentumCfg(_Strict):
    pool_size: int = Field(gt=0)
    rvol_lookback_bars: int = Field(gt=0)
    min_rvol: float = Field(gt=0)
    min_abs_price_change_15m_pct: float = Field(ge=0)
    top_n: int = Field(gt=0)
    rank_by: Literal["rvol_15m"]


class MoversCfg(_Strict):
    top_n: int = Field(gt=0)
    period: Literal["utc_day"]


class DeadbandCfg(_Strict):
    price_pct: float = Field(ge=0)
    oi_pct: float = Field(ge=0)
    volume_pct: float = Field(ge=0)
    funding_delta: float = Field(ge=0)


class ClassificationCfg(_Strict):
    windows: list[Literal["1h", "4h"]]
    deadband: DeadbandCfg
    crowded_long_funding: float
    crowded_short_funding: float
    stale_after_s: int = Field(gt=0)
    snapshot_match_tolerance_s: int = Field(gt=0)


class ControlCfg(_Strict):
    cycle_budget_s: int = Field(gt=0)
    breaker_failures: int = Field(gt=0)
    breaker_cooldown_s: int = Field(gt=0)


class QuietHoursCfg(_Strict):
    """Daily window (IST wall clock) in which the data/signal jobs do not run."""

    pause_hour_ist: int = Field(ge=0, le=23)
    resume_hour_ist: int = Field(ge=0, le=23)


class MexcCfg(_Strict):
    max_requests_per_second: float = Field(gt=0)


class Thresholds(_Strict):
    universe: UniverseCfg
    signals: SignalsCfg
    archive: ArchiveCfg = Field(default_factory=ArchiveCfg)
    macd_paper: MacdPaperCfg = Field(default_factory=MacdPaperCfg)
    liquidity: LiquidityCfg
    kline: KlineCfg
    momentum: MomentumCfg
    movers: MoversCfg
    classification: ClassificationCfg
    control: ControlCfg
    quiet_hours: QuietHoursCfg
    mexc: MexcCfg


ZONE_PREFIX = "mc-trade-zone-"


class Denylist(_Strict):
    symbols: list[str] = Field(default_factory=list)
    suffixes: list[str] = Field(default_factory=list)  # e.g. tokenized stocks: STOCK_USDT
    # MEXC `conceptPlate` zones (without the `mc-trade-zone-` prefix) marking stock / ETF / index /
    # forex / commodity contracts. A contract in any of these zones is denied automatically.
    zones: list[str] = Field(default_factory=list)

    def is_denied(self, symbol: str, zones: Iterable[str] = ()) -> bool:
        if symbol in self.symbols or any(symbol.endswith(s) for s in self.suffixes):
            return True
        return self.zone_denied(zones)

    def zone_denied(self, zones: Iterable[str]) -> bool:
        wanted = {z.lower() for z in self.zones}
        return any(z.removeprefix(ZONE_PREFIX).lower() in wanted for z in zones)


class RssSource(_Strict):
    name: str
    url: str
    enabled: bool = True


class CryptoPanicCfg(_Strict):
    enabled: bool = True


class NewsSources(_Strict):
    rss: list[RssSource]
    cryptopanic: CryptoPanicCfg
    symbol_stoplist: list[str] = Field(default_factory=list)


class AppConfig(BaseModel):
    """Validated application config. `settings` holds secrets: never log or print it."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    settings: Settings
    thresholds: Thresholds
    denylist: Denylist
    news_sources: NewsSources

    def __repr__(self) -> str:  # defensive: never expose secrets via repr
        return "AppConfig(<redacted>)"


def config_dir() -> Path:
    override = os.environ.get("TSS_CONFIG_DIR")
    return Path(override) if override else _BACKEND_DIR / "config"


def _safe_errors(exc: PydanticValidationError) -> str:
    """Field paths and reasons only. Never include input values (may be secrets)."""
    return "; ".join(
        f"{'.'.join(str(p) for p in err['loc'])}: {err['type']}" for err in exc.errors()
    )


def _load_yaml[T: BaseModel](directory: Path, name: str, model: type[T]) -> T:
    path = directory / name
    operation = f"load {name}"
    try:
        raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(COMPONENT, PHASE, operation, f"file not found: {path}") from exc
    except (yaml.YAMLError, OSError) as exc:
        raise ConfigError(COMPONENT, PHASE, operation, f"cannot parse {name}: {exc}") from exc
    try:
        return model.model_validate(raw)
    except PydanticValidationError as exc:
        raise ConfigError(
            COMPONENT, PHASE, operation, f"invalid {name}: {_safe_errors(exc)}"
        ) from exc


def load_config(directory: Path | None = None) -> AppConfig:
    """Load env settings and validate all YAML config. Raises ConfigError (component-named)."""
    cfg_dir = directory or config_dir()
    try:
        # database_url is required; pydantic-settings reads it from the environment/.env.
        settings = Settings()
    except PydanticValidationError as exc:
        names = ", ".join(str(e["loc"][0]).upper() for e in exc.errors() if e["loc"])
        raise ConfigError(
            COMPONENT,
            PHASE,
            "load env settings",
            f"missing or invalid variables: {names}",
        ) from exc
    return AppConfig(
        settings=settings,
        thresholds=_load_yaml(cfg_dir, "thresholds.yaml", Thresholds),
        denylist=_load_yaml(cfg_dir, "denylist.yaml", Denylist),
        news_sources=_load_yaml(cfg_dir, "news_sources.yaml", NewsSources),
    )


def load_config_or_exit(directory: Path | None = None) -> AppConfig:
    """Entrypoint helper: on invalid config print the component-named error and exit 78."""
    try:
        return load_config(directory)
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(EXIT_CONFIG) from exc


@lru_cache(maxsize=1)
def get_config() -> AppConfig:
    return load_config()
