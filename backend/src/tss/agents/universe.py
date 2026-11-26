"""F1 Universe Builder: MEXC USDT perpetuals -> contracts (Arch §4)."""

from __future__ import annotations

import uuid
from datetime import datetime

from tss.agents.base import PARTIAL, SUCCESS, AgentResult, BaseAgent
from tss.core.errors import DataSourceError
from tss.db.repositories import contracts as repo
from tss.domain.universe import in_universe, spot_symbol_for, zero_fee


class UniverseAgent(BaseAgent):
    name = "universe"
    critical = True

    async def run(self, cycle_id: uuid.UUID, now: datetime) -> AgentResult:
        cfg = self.deps.config
        quote = cfg.thresholds.universe.quote_asset
        denylist = cfg.denylist
        pinned = set(cfg.thresholds.universe.pinned_symbols)

        details = await self.deps.futures.contract_detail()
        status = SUCCESS
        spot_symbols: set[str] | None = None
        try:
            spot_symbols = {t.symbol for t in await self.deps.spot.tickers_24h()}
        except DataSourceError as exc:  # spot is optional: keep existing mappings, report PARTIAL
            status = PARTIAL
            self.log.warning(
                "spot symbol list unavailable",
                component=exc.component,
                phase=exc.phase,
                op=exc.operation,
                error=exc.message,
            )

        async with self.deps.session_factory() as session:
            known = await repo.known_symbols(session)
        rows = []
        active = 0
        new_denied: list[str] = []  # newly listed contracts denied by the zone rule only
        for d in details:
            if d.quoteCoin != quote or d.settleCoin != quote:
                continue
            denied = denylist.is_denied(d.symbol, d.conceptPlate)
            if denied and d.symbol not in known and not denylist.is_denied(d.symbol):
                new_denied.append(d.symbol)
            row = {
                "symbol": d.symbol,
                "base_coin": d.baseCoin,
                "quote_coin": d.quoteCoin,
                "settle_coin": d.settleCoin,
                "contract_size": d.contractSize,
                "state": d.state,
                "maker_fee_rate": d.makerFeeRate,
                "taker_fee_rate": d.takerFeeRate,
                "zero_fee": zero_fee(d.makerFeeRate, d.takerFeeRate),
                "denylisted": denied,
                "pinned": d.symbol in pinned,
                "updated_at": now,
            }
            if spot_symbols is not None:
                row["spot_symbol"] = spot_symbol_for(d.baseCoin, quote, spot_symbols)
            rows.append(row)
            if in_universe(d.quoteCoin, d.settleCoin, d.state, quote, denied):
                active += 1
        if active == 0:
            raise DataSourceError(
                self.name,
                "P1",
                "build_universe",
                "universe is empty: no enabled USDT contracts in contract/detail",
                {"detail_count": len(details), "halt": "universe_empty"},
            )
        if new_denied and known:  # first ever run would list everything: skip the notice
            self.log.warning(
                "new stock/ETF/forex contracts auto-denylisted by zone",
                component=self.name,
                phase="P1",
                op="build_universe",
                symbols=sorted(new_denied),
            )
        missing_pinned = sorted(pinned - {r["symbol"] for r in rows})
        async with self.deps.session_factory() as session:
            await repo.upsert_contracts(session, rows)
            await session.commit()
        return AgentResult(
            status=status,
            rows_in=len(details),
            rows_out=len(rows),
            meta={
                "active": active,
                "missing_pinned": missing_pinned,
                "new_auto_denied": sorted(new_denied) if known else [],
            },
        )
