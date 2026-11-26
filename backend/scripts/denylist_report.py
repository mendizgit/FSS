"""List stock / ETF / forex / commodity contracts that MEXC tags with a denied zone.

Public endpoint only. Prints every USDT contract denied by the `zones` rule that is NOT yet in the
manual `symbols` list or `suffixes` (the automatic additions).
Usage: uv run python scripts/denylist_report.py
"""

from __future__ import annotations

import asyncio

from tss.clients.http import HttpClient
from tss.clients.mexc_futures import MexcFuturesClient
from tss.core.settings import load_config_or_exit


async def main() -> None:
    cfg = load_config_or_exit()
    deny = cfg.denylist
    http = HttpClient({"contract.mexc.com": cfg.thresholds.mexc.max_requests_per_second})
    try:
        details = await MexcFuturesClient(http).contract_detail()
    finally:
        await http.aclose()
    auto = sorted(
        d.symbol
        for d in details
        if d.quoteCoin == "USDT"
        and d.settleCoin == "USDT"
        and deny.is_denied(d.symbol, d.conceptPlate)
        and not deny.is_denied(d.symbol)
    )
    print(f"auto-denied by zone only (not in manual list): {len(auto)}")
    for s in auto:
        print(" ", s)


if __name__ == "__main__":
    asyncio.run(main())
