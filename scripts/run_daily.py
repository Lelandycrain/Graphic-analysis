"""日线策略快速验证：趋势动量 + 超跌反转（全市场缓存，无需下载）。

用法: python run_daily.py
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.backtest.replay_daily import run_multi_strategy, signal_momentum, signal_reversal
from src.config import load_config
from src.data.bulk import BulkDownloader
from src.output.visualize import plot_equity_curve

LOG = Path("output/run_daily_log.txt")
LOG.parent.mkdir(parents=True, exist_ok=True)


def log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line)


def build_exclude(codes) -> set:
    excl = {c for c in codes if c[:2] in ("43", "83", "87", "88", "92") or c[:3] == "920"}
    cache = Path("data/cache/st_codes.txt")
    if cache.exists():
        excl |= {x.strip() for x in cache.read_text(encoding="utf-8").splitlines() if x.strip()}
    return excl


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--codes", default="data/cache/all_a_codes.txt")
    parser.add_argument("--start", default="20240101")
    parser.add_argument("--end", default="20261106")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--hold", type=int, default=5)
    parser.add_argument("--stop-loss", type=float, default=0.05)
    parser.add_argument("--take-profit", type=float, default=0.10)
    args = parser.parse_args(argv)

    LOG.write_text("", encoding="utf-8")
    codes = [c.strip() for c in Path(args.codes).read_text(encoding="utf-8").splitlines() if c.strip()]
    bd = BulkDownloader(cache_dir="data/cache/bulk", start_date=args.start,
                        end_date=args.end, max_workers=1)
    cached = [c for c in codes if bd.load_cached(c) is not None]
    log(f"cached={len(cached)}")
    exclude = build_exclude(cached)
    log(f"exclude={len(exclude)} (北交所+ST/退市)")

    cfg = load_config()
    strategies = {"momentum": signal_momentum, "reversal": signal_reversal}
    log("multi-strategy streaming start ...")
    res = run_multi_strategy(
        cached, bd.load_cached, strategies, cfg,
        top_k=args.top_k, max_hold_days=args.hold,
        stop_loss_pct=args.stop_loss, take_profit_pct=args.take_profit,
        exclude_codes=exclude, min_rows=120, block_limit_up_buy=True,
        progress=lambda i, n, ok: log(f"stream {i}/{n} ok={ok}"),
    )
    if not res:
        log("no result")
        return 1

    bm = res["benchmark"].dropna()
    bench_ret = float(bm.iloc[-1] / bm.iloc[0] - 1) if len(bm) > 1 else float("nan")
    bench_dd = float((bm / bm.cummax() - 1).min()) if len(bm) > 1 else float("nan")
    log(f"n_stocks={res['n_stocks']} n_traded={res['n_traded']}")
    log(f"benchmark ret={round(bench_ret,4)} dd={round(bench_dd,4)}")

    for name, item in res["strategies"].items():
        r = item["result"]
        log(f"--- {name} ---")
        log(f"n_signals={item['n_signals']}")
        log("metrics=" + json.dumps(r.metrics, ensure_ascii=False))
        log(f"excess={round(r.metrics.get('total_return',0)-bench_ret,4)}")
        plot_equity_curve(r.equity_curve, f"output/{name}_equity.png")
        r.trades.to_csv(f"output/{name}_trades.csv", index=False, encoding="utf-8-sig")

    log("ALL DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
