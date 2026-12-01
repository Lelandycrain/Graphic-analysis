"""玩法2 同题材版运行器。"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.backtest.replay_node2_theme import run_node2_theme
from src.config import load_config
from src.data.bulk import BulkDownloader
from src.output.visualize import plot_equity_curve

LOG = Path("output/run_node2_theme_log.txt")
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
    parser.add_argument("--industry", default="data/cache/code_industry.json")
    parser.add_argument("--start", default="20240101")
    parser.add_argument("--end", default="20261106")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--hold", type=int, default=3)
    parser.add_argument("--stop-loss", type=float, default=0.05)
    parser.add_argument("--take-profit", type=float, default=0.10)
    parser.add_argument("--min-theme-zt-20d", type=int, default=15)
    parser.add_argument("--min-theme-maxboard", type=int, default=3)
    parser.add_argument("--regime", action="store_true")
    parser.add_argument("--min-zt", type=int, default=30)
    parser.add_argument("--min-maxboard", type=int, default=4)
    parser.add_argument("--min-premium", type=float, default=0.0)
    parser.add_argument("--tag", default="")
    parser.add_argument("--block-limit-up-buy", action="store_true")
    args = parser.parse_args(argv)

    global LOG
    if args.tag:
        LOG = Path(f"output/run_node2_theme_{args.tag}.log")
        LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text("", encoding="utf-8")
    codes = [c.strip() for c in Path(args.codes).read_text(encoding="utf-8").splitlines() if c.strip()]
    code2ind = json.loads(Path(args.industry).read_text(encoding="utf-8"))
    log(f"codes={len(codes)} code2ind={len(code2ind)}")
    bd = BulkDownloader(cache_dir="data/cache/bulk", start_date=args.start,
                        end_date=args.end, max_workers=1)
    cached = [c for c in codes if bd.load_cached(c) is not None]
    exclude = build_exclude(cached)
    log(f"cached={len(cached)} exclude={len(exclude)}")
    log("node2-theme streaming start ...")

    cfg = load_config()
    res = run_node2_theme(
        cached, bd.load_cached, code2ind, cfg, top_k=args.top_k, max_hold_days=args.hold,
        stop_loss_pct=args.stop_loss, take_profit_pct=args.take_profit,
        exclude_codes=exclude, min_rows=120,
        min_theme_zt_20d=args.min_theme_zt_20d, min_theme_maxboard=args.min_theme_maxboard,
        regime_filter=args.regime, min_zt=args.min_zt,
        min_maxboard=args.min_maxboard, min_premium=args.min_premium,
        block_limit_up_buy=args.block_limit_up_buy,
        progress=lambda i, n, ok: log(f"stream {i}/{n} ok={ok}"),
    )
    if not res:
        log("no result")
        return 1

    bm = res["benchmark"].dropna()
    bench_ret = float(bm.iloc[-1] / bm.iloc[0] - 1) if len(bm) > 1 else float("nan")
    bench_dd = float((bm / bm.cummax() - 1).min()) if len(bm) > 1 else float("nan")
    r = res["result"]
    log(f"n_stocks={res['n_stocks']} n_traded={res['n_traded']} n_signals={len(res['signals'])} "
        f"n_big_theme={res['n_big_theme']} n_duanban={res['n_duanban']}")
    log(f"benchmark ret={round(bench_ret,4)} dd={round(bench_dd,4)}")
    log("metrics=" + json.dumps(r.metrics, ensure_ascii=False))
    log(f"excess={round(r.metrics.get('total_return',0)-bench_ret,4)}")
    suffix = f"_{args.tag}" if args.tag else ""
    plot_equity_curve(r.equity_curve, f"output/node2_theme{suffix}_equity.png")
    r.trades.to_csv(f"output/node2_theme{suffix}_trades.csv", index=False, encoding="utf-8-sig")
    log("ALL DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
