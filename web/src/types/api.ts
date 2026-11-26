// Mirrors backend/src/tss/api/schemas/models.py. Timestamps are ISO-8601 UTC strings.

export type WindowId = "1h" | "4h";

export interface AgentRun {
  agent: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  rows_in: number | null;
  rows_out: number | null;
  selected_count: number | null;
  error_component: string | null;
  error_message: string | null;
  meta: Record<string, unknown> | null;
}

export interface UniverseCounts {
  total: number;
  active: number;
  liquid: number;
  denylisted: number;
  zero_fee: number;
}

export interface StatusResponse {
  state: string;
  reason: string | null;
  state_updated_at: string | null;
  runs: AgentRun[];
  next_runs: Record<string, string | null>;
  universe: UniverseCounts;
  db_size_bytes: number;
  telegram_configured: boolean;
  telegram_paused: boolean;
  flags: { news: boolean; telegram: boolean };
  pause: { paused: boolean; manual: boolean; reason: string | null; until: string | null };
  now: string;
}

export interface DiscoveryRow {
  symbol: string;
  zero_fee: boolean | null;
  pinned: boolean;
  last_price: number | null;
  price_change_15m_pct: number | null;
  rvol_15m: number | null;
  fut_amount24: number | null;
  oi_notional_usdt: number | null;
  funding_rate: number | null;
  utc_day_change_pct: number | null;
  day_open: number | null;
  pool_rank: number | null;
  passed_gate2: boolean;
  selection_rank: number | null;
}

export interface DiscoveryResponse {
  cycle_id: string | null;
  ts: string | null;
  pool: DiscoveryRow[];
  pinned: DiscoveryRow[];
}

export interface ClassificationRow {
  symbol: string;
  window: WindowId;
  ts: string;
  pinned: boolean;
  last_price: number | null;
  price_change_15m_pct: number | null;
  price_change_pct: number | null;
  oi_notional_usdt: number | null;
  oi_change_pct: number | null;
  fut_volume_change_pct: number | null;
  spot_volume_change_pct: number | null;
  funding_now: number | null;
  funding_delta: number | null;
  state: string;
  flags: string[];
  unreliable_reasons: string[];
}

export interface ClassificationResponse {
  window: WindowId;
  cycle_id: string | null;
  ts: string | null;
  rows: ClassificationRow[];
}

export interface HistoryPoint {
  ts: string;
  state: string;
  price_change_pct: number | null;
  oi_change_pct: number | null;
  fut_volume_change_pct: number | null;
  spot_volume_change_pct: number | null;
  funding_now: number | null;
  funding_delta: number | null;
  flags: string[];
}

export interface HistoryResponse {
  symbol: string;
  window: WindowId;
  hours: number;
  points: HistoryPoint[];
}

export interface MoverRow {
  rank: number;
  symbol: string;
  day_open: number | null;
  last_price: number | null;
  change_pct: number | null;
  fut_amount24: number | null;
  oi_notional_usdt: number | null;
  funding_rate: number | null;
}

export interface MoversResponse {
  status: "OK" | "WAITING_DAY_OPEN" | "NO_DATA";
  ts: string | null;
  gainers: MoverRow[];
  losers: MoverRow[];
}

export interface ApiErrorBody {
  error: { code: string; message: string; component: string };
}

export interface NewsItem {
  id: number;
  source: string;
  title: string;
  url: string;
  published_at: string | null;
  fetched_at: string;
  symbols: string[];
}

export interface NewsResponse {
  symbol: string | null;
  items: NewsItem[];
}

export type SignalTimeframe = "5m" | "15m" | "1h";

export interface RecentEvent {
  event: string;
  bars_ago: number;
  against_htf: boolean | null;
}

export interface SignalRow {
  timeframe: SignalTimeframe;
  bar_close_time: string;
  m_trend: string;
  last_event: string;
  bars_ago: number | null;
  against_htf: boolean | null;
  zone_position: string | null;
  price_vs_vwap: string | null;
  computed_at: string;
  recent_events: RecentEvent[];
}

export interface SignalSetupHit {
  timeframe: "15m" | "1h";
  event: string; // BUY | SELL | BULL_T | BEAR_T | TD_BULL | TD_BEAR
  bars_ago: number; // 0 = the timeframe's newest closed bar
  minutes_ago: number; // minutes since that bar closed
  bar_close_time: string; // UTC close of the bar the event printed on
  against_htf: boolean | null;
}

export interface SignalSetup {
  bias: "long" | "short";
  trigger_timeframe: "15m" | "1h"; // timeframe of the newest event
  trigger_event: string;
  hits: SignalSetupHit[]; // one per timeframe with an event of this bias (15m first)
  against_htf: boolean | null; // of the newest event vs the 4H SuperTrend, informational
  minutes_ago: number; // minutes since the newest event's bar closed
  bar_close_time: string; // UTC close of the newest event's bar
}

export interface SignalSymbol {
  symbol: string;
  group: "majors" | "momentum";
  pinned: boolean;
  selection_rank: number | null;
  setup: SignalSetup | null;
  rows: SignalRow[];
}

export interface SignalsResponse {
  updated_at: string | null;
  symbols: SignalSymbol[];
}


export interface MacdTrade {
  id: number;
  symbol: string;
  kind: string;
  side: "LONG" | "SHORT";
  units: number;
  entry_at: string;
  exit_at: string;
  entry_price: number;
  exit_price: number;
  exit_reason: string;
  pnl_usdt: number;
  fees_usdt: number;
  r_multiple: number;
  fee_free: boolean;
}

export interface MacdOrder {
  status: "open" | "armed";
  symbol: string;
  side: "LONG" | "SHORT";
  kind: string;
  units: number;
  entry: number;
  stop: number;
  tp1: number;
  risk_usd: number | null;
}

export interface MacdCopyStats {
  trades: number;
  wins: number;
  net_usdt: number;
  profit_factor: number | null;
  net_without_best_usdt: number;
  max_drawdown_usdt: number;
  fees_usdt: number;
}

export interface MacdShadow {
  block_min: number;
  started_at: string | null;
  start_equity: number | null;
  equity: number | null;
  live: MacdCopyStats | null;
  shadow: MacdCopyStats | null;
  days: number;
  review_min_days: number;
  review_min_live_trades: number;
  review_ready: boolean;
}

export interface MacdPaperResponse {
  enabled: boolean;
  in_window: boolean;
  window_utc: string;
  start_balance_usdt: number;
  equity: number;
  day_pnl: number;
  halted: string | null;
  updated_at: string | null;
  trades: number;
  wins: number;
  net_pnl_usdt: number;
  fees_usdt: number;
  orders: MacdOrder[];
  recent: MacdTrade[];
  skips: Record<string, number>;
  cancels: Record<string, number>;
  shadow: MacdShadow | null;
}
