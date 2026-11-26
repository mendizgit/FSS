"use client";

import { PanelEmpty, PanelError, PanelLoading } from "@/components/layout/states";
import { Panel } from "@/components/layout/panel";
import { TimeText } from "@/components/tss/time-text";
import { ShadowCompare } from "@/features/macd-paper/shadow-compare";
import { useMacdPaper } from "@/hooks/use-queries";
import { formatPrice } from "@/lib/format";
import { cn } from "@/lib/utils";

const usd = (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(2)}`;
const tone = (v: number) => (v === 0 ? "text-muted-foreground" : v > 0 ? "text-up" : "text-down");

function Stat({ label, value, cls }: { label: string; value: string; cls?: string }) {
  return (
    <div className="rounded-md border border-border px-2 py-1">
      <div className="text-[11px] text-muted-foreground">{label}</div>
      <div className={cn("text-sm font-semibold tabular-nums", cls)}>{value}</div>
    </div>
  );
}

/** MACD triple-divergence paper account: dummy money, no orders are ever placed. */
export function MacdPaperPanel() {
  const q = useMacdPaper();
  const d = q.data;
  const badge = d ? (
    <span
      className={cn(
        "rounded-full border px-2 py-0.5 text-[11px]",
        !d.enabled ? "text-muted-foreground" : d.in_window ? "text-up" : "text-warn",
      )}
    >
      {!d.enabled ? "off" : d.in_window ? "trading window" : "outside window"}
    </span>
  ) : null;
  return (
    <Panel
      title="Test Trading"
      badge={badge}
      subtitle={`MACD triple divergence · dummy money, no orders${d ? ` · ${d.window_utc}` : ""}`}
      className="flex-1"
    >
      {q.isPending ? (
        <PanelLoading rows={4} />
      ) : q.isError ? (
        <PanelError error={q.error} />
      ) : !d ? (
        <PanelEmpty title="No data" />
      ) : (
        <div className="flex flex-col gap-3 p-2">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Stat label="Equity (USDT)" value={d.equity.toFixed(2)} cls={tone(d.equity - d.start_balance_usdt)} />
            <Stat label="Today" value={usd(d.day_pnl)} cls={tone(d.day_pnl)} />
            <Stat
              label="All trades"
              value={`${d.wins}/${d.trades} win · ${usd(d.net_pnl_usdt)}`}
              cls={tone(d.net_pnl_usdt)}
            />
            <Stat label="Day halt" value={d.halted ?? "none"} cls={d.halted ? "text-warn" : undefined} />
          </div>
          {d.orders.length > 0 ? (
            <div className="overflow-x-auto">
              <table className="w-full text-xs tabular-nums">
                <thead className="text-left text-muted-foreground">
                  <tr>
                    <th className="px-1">Status</th>
                    <th>Symbol</th>
                    <th>Side</th>
                    <th>Setup</th>
                    <th className="text-right">Entry</th>
                    <th className="text-right">Stop</th>
                    <th className="pr-1 text-right">TP1</th>
                  </tr>
                </thead>
                <tbody>
                  {d.orders.map((o) => (
                    <tr key={`${o.status}-${o.symbol}`} className="border-t border-border">
                      <td className="px-1">{o.status === "open" ? "open" : "pending"}</td>
                      <td className="font-medium">{o.symbol.replace("_USDT", "")}</td>
                      <td className={o.side === "LONG" ? "text-up" : "text-down"}>{o.side}</td>
                      <td>
                        {o.kind} ×{o.units}
                      </td>
                      <td className="text-right">{formatPrice(o.entry)}</td>
                      <td className="text-right">{formatPrice(o.stop)}</td>
                      <td className="pr-1 text-right">{formatPrice(o.tp1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="text-xs text-muted-foreground">No pending order or open position.</p>
          )}
          {d.recent.length > 0 ? (
            <div className="overflow-x-auto">
              <table className="w-full text-xs tabular-nums">
                <thead className="text-left text-muted-foreground">
                  <tr>
                    <th className="px-1">Closed</th>
                    <th>Symbol</th>
                    <th>Side</th>
                    <th>Setup</th>
                    <th>Exit</th>
                    <th className="text-right">PnL</th>
                    <th className="pr-1 text-right">R</th>
                  </tr>
                </thead>
                <tbody>
                  {d.recent.map((t) => (
                    <tr key={t.id} className="border-t border-border">
                      <td className="px-1">
                        <TimeText iso={t.exit_at} withDate />
                      </td>
                      <td className="font-medium">{t.symbol.replace("_USDT", "")}</td>
                      <td className={t.side === "LONG" ? "text-up" : "text-down"}>{t.side}</td>
                      <td>
                        {t.kind} ×{t.units}
                      </td>
                      <td>{t.exit_reason}</td>
                      <td className={cn("text-right", tone(t.pnl_usdt))}>{usd(t.pnl_usdt)}</td>
                      <td className={cn("pr-1 text-right", tone(t.r_multiple))}>
                        {t.r_multiple.toFixed(2)}R
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <PanelEmpty title="No closed trades yet" hint="Trades appear here after they close." />
          )}
          {d.shadow ? <ShadowCompare data={d.shadow} /> : null}
        </div>
      )}
    </Panel>
  );
}
