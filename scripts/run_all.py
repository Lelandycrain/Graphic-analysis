"""一键流水线：全市场下载 -> 质检 -> 全市场回测（可后台/续传运行）。

用法：
    python run_all.py            # 下载缺失数据后自动回测
    python run_all.py --no-download  # 跳过下载，直接用已缓存数据回测
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.backtest.replay_full import run_full_market
from src.config import load_config
from src.data.bulk import BulkDownloader
from src.data.validate import quality_verdict, validate_sample
from src.output.visualize import plot_equity_curve

LOG = Path("output/run_all_log.txt")
LOG.parent.mkdir(parents=True, exist_ok=True)


def log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line)


def build_exclude_codes(codes):
    """排除北交所 + ST/退市股票。"""
    excl = set()
    for c in codes:
        if c[:2] in ("43", "83", "87", "88", "92") or c[:3] == "920":
            excl.add(c)
    cache = Path("data/cache/st_codes.txt")
    if cache.exists():
        excl |= {x.strip() for x in cache.read_text(encoding="utf-8").splitlines() if x.strip()}
        return excl
    try:
        import akshare as ak
        df = ak.stock_info_a_code_name()
        code_col = "code" if "code" in df.columns else df.columns[0]
        name_col = "name" if "name" in df.columns else df.columns[1]
        st = set()
        for c, n in zip(df[code_col], df[name_col]):
            ns = str(n).upper()
            if ("ST" in ns) or ("退" in str(n)):
                st.add(str(c).zfill(6))
        excl |= st
        cache.write_text("\n".join(sorted(st)), encoding="utf-8")
        log(f"ST/退市 codes fetched={len(st)}")
    except Exception as e:  # noqa: BLE001
        log(f"ST fetch failed: {e}")
    return excl


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-download", action="store_true")
    parser.add_argument("--codes", default="data/cache/all_a_codes.txt")
    parser.add_argument("--start", default="20240101")
    parser.add_argument("--end", default="20261106")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--min-board", type=int, default=2)
    parser.add_argument("--hold", type=int, default=3)
    parser.add_argument("--stop-loss", type=float, default=0.05)
    parser.add_argument("--take-profit", type=float, default=0.10)
    args = parser.parse_args(argv)

    LOG.write_text("", encoding="utf-8")
    codes = [c.strip() for c in Path(args.codes).read_text(encoding="utf-8").splitlines() if c.strip()]
    log(f"codes={len(codes)}")
    bd = BulkDownloader(cache_dir="data/cache/bulk", start_date=args.start,
                        end_date=args.end, max_workers=args.workers)

    if not args.no_download:
        todo = [c for c in codes if bd.load_cached(c) is None]
        log(f"download todo={len(todo)}")
        ok = 0
        t0 = time.time()
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(bd._fetch_one, c): c for c in todo}
            for i, f in enumerate(as_completed(futs), 1):
                try:
                    df = f.result()
                    if df is not None and not df.empty:
                        ok += 1
                except Exception:  # noqa: BLE001
                    pass
                if i % 100 == 0:
                    log(f"downloaded {i}/{len(todo)} ok={ok} elapsed={round(time.time()-t0)}s")
        log(f"download done ok={ok} / {len(todo)} elapsed={round(time.time()-t0)}s")

    cached = [c for c in codes if bd.load_cached(c) is not None]
    manifest = Path("data/cache/universe_manifest.txt")
    manifest.write_text("\n".join(sorted(cached)), encoding="utf-8")
    log(f"cached={len(cached)} -> {manifest}")

    # 质检
    try:
        vdf = validate_sample(cached, args.start, args.end, sample_n=10)
        v = quality_verdict(vdf)
        log(f"validate={v}")
    except Exception as e:  # noqa: BLE001
        log(f"validate error: {e}")

    # 流式回测（内存友好，只加载会交易的股票）
    cfg = load_config()
    exclude = build_exclude_codes(cached)
    log(f"exclude_codes={len(exclude)} (北交所+ST/退市)")
    log("streaming backtest start ...")
    res = run_full_market(
        cached, load_fn=bd.load_cached, config=cfg,
        top_k=args.top_k, min_board=args.min_board,
        max_hold_days=args.hold, stop_loss_pct=args.stop_loss,
        take_profit_pct=args.take_profit,
        exclude_codes=exclude, min_rows=120, block_limit_up_buy=True,
        progress=lambda i, n, ok: log(f"stream {i}/{n} ok={ok}"),
    )
    if res is None:
        log("run_full_market returned None")
        return 1
    r = res["result"]
    log(f"n_stocks={res.get('n_stocks')} n_traded={res.get('n_traded')} n_signals={len(res['signals'])}")
    log("metrics=" + json.dumps(r.metrics, ensure_ascii=False))

    # 基准（流式等权买入持有）
    try:
        bm = res.get("benchmark")
        if bm is not None and len(bm) > 1:
            bm = bm.dropna()
            bench_ret = float(bm.iloc[-1] / bm.iloc[0] - 1)
            bench_dd = float((bm / bm.cummax() - 1).min())
            log(f"benchmark ret={round(bench_ret,4)} dd={round(bench_dd,4)} "
                f"excess={round(r.metrics.get('total_return',0)-bench_ret,4)}")
    except Exception as e:  # noqa: BLE001
        log(f"benchmark error: {e}")

    plot_equity_curve(r.equity_curve, "output/full_market_equity.png")
    r.trades.to_csv("output/full_market_trades.csv", index=False, encoding="utf-8-sig")
    res["sentiment"].to_csv("output/full_market_sentiment.csv", index=False, encoding="utf-8-sig")
    log("ALL DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
