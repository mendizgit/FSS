import { TimeText } from "@/components/tss/time-text";
import type { MacdCopyStats, MacdShadow } from "@/types/api";

const usd = (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(2)}`;

const ROWS: { label: string; value: (s: MacdCopyStats) => string }[] = [
  { label: "Trades", value: (s) => String(s.trades) },
  {
    label: "Win rate",
    value: (s) => (s.trades ? `${Math.round((100 * s.wins) / s.trades)}%` : "—"),
  },
  { label: "Net USDT", value: (s) => usd(s.net_usdt) },
  { label: "Profit factor", value: (s) => s.profit_factor?.toFixed(2) ?? "—" },
  { label: "Net without best trade", value: (s) => usd(s.net_without_best_usdt) },
  { label: "Largest drop (closed)", value: (s) => s.max_drawdown_usdt.toFixed(2) },
];

/** Live paper copy vs the shadow copy that skips setups just after a session open. */
export function ShadowCompare({ data }: { data: MacdShadow }) {
  const { live, shadow, started_at } = data;
  return (
    <div className="rounded-md border border-border p-2 text-xs">
      <div className="font-medium">
        Shadow test: no new setups for {data.block_min} min after session opens
      </div>
      {!started_at || !live || !shadow ? (
        <p className="text-muted-foreground">Waiting for the live account to be flat.</p>
      ) : (
        <>
          <p className="text-muted-foreground">
            Since <TimeText iso={started_at} withDate /> · live trades {live.trades}/
            {data.review_min_live_trades} · full days {data.days}/{data.review_min_days} ·{" "}
            {data.review_ready ? "ready for review" : "collecting"}
          </p>
          <table className="mt-1 w-full tabular-nums">
            <thead className="text-muted-foreground">
              <tr>
                <th className="text-left font-normal">Since start</th>
                <th className="text-right font-normal">Live</th>
                <th className="text-right font-normal">Shadow</th>
              </tr>
            </thead>
            <tbody>
              {ROWS.map((r) => (
                <tr key={r.label} className="border-t border-border">
                  <td>{r.label}</td>
                  <td className="text-right">{r.value(live)}</td>
                  <td className="text-right">{r.value(shadow)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
