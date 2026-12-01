"""链式：等 2019-2023 历史下载完成后，跑 regime 版玩法2（两种成交口径）+ 分年。"""
from __future__ import annotations

import glob
import json
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.backtest.replay_node2_theme import run_node2_theme
from src.config import load_config
from src.output.visualize import plot_equity_curve

LOG = Path("output/run_2019_2023_log.txt")
LOG.parent.mkdir(parents=True, exist_ok=True)


def log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line)


def wait_download(timeout: int = 2400) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            txt = Path("data/_dl_hist_tx.txt").read_text(encoding="utf-8")
            if "DONE" in txt:
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(20)
    return False


def build_exclude(codes) -> set:
    excl = {c for c in codes if c[:2] in ("43", "83", "87", "88", "92") or c[:3] == "920"}
    cache = Path("data/cache/st_codes.txt")
    if cache.exists():
        excl |= {x.strip() for x in cache.read_text(encoding="utf-8").splitlines() if x.strip()}
    return excl


def per_year(name, trades):
    if trades is None or trades.empty:
        return
    s = trades[trades["action"] == "sell"].copy()
    if s.empty:
        return
    s["date"] = pd.to_datetime(s["date"])
    s["year"] = s["date"].dt.year
    g = s.groupby("year").agg(n=("pnl", "size"), pnl_sum=("pnl", "sum"),
                              win=("pnl", lambda x: float((x > 0).mean())), avg=("pnl", "mean"))
    g["pnl_sum"] = g["pnl_sum"].round(0)
    g["win"] = g["win"].round(3)
    g["avg"] = g["avg"].round(0)
    log(f"--- {name} 分年 ---")
    log(g.to_string())


def main():
    LOG.write_text("", encoding="utf-8")
    log("waiting for hist download ...")
    ok = wait_download()
    log(f"download_done={ok}")

    files = glob.glob("data/cache/bulk_hist/*.pkl")
    codes = [Path(f).stem for f in files]
    log(f"hist_cached={len(codes)}")
    code2ind = json.loads(Path("data/cache/code_industry.json").read_text(encoding="utf-8"))
    exclude = build_exclude(codes)
    cfg = load_config()

    def load_hist(code):
        p = Path(f"data/cache/bulk_hist/{code}.pkl")
        if p.exists():
            try:
                return pd.read_pickle(p)
            except Exception:  # noqa: BLE001
                return None
        return None

    for tag, block in [("reg", False), ("regnobuy", True)]:
        log(f"run {tag} (block={block}) ...")
        res = run_node2_theme(
            codes, load_hist, code2ind, cfg, top_k=3, max_hold_days=3,
            stop_loss_pct=0.05, take_profit_pct=0.10, exclude_codes=exclude,
            min_rows=120, regime_filter=True, block_limit_up_buy=block,
            progress=lambda i, n, o, t=tag: log(f"{t} stream {i}/{n} ok={o}"),
        )
        if not res:
            log(f"{tag}: no result")
            continue
        bm = res["benchmark"].dropna()
        bench_ret = float(bm.iloc[-1] / bm.iloc[0] - 1) if len(bm) > 1 else float("nan")
        r = res["result"]
        log(f"=== {tag} ===")
        log("metrics=" + json.dumps(r.metrics, ensure_ascii=False))
        log(f"benchmark ret={round(bench_ret,4)} excess={round(r.metrics.get('total_return',0)-bench_ret,4)}")
        plot_equity_curve(r.equity_curve, f"output/seven_{tag}_equity.png")
        r.trades.to_csv(f"output/seven_{tag}_trades.csv", index=False, encoding="utf-8-sig")
        per_year(f"2019-2023 {tag}", r.trades)

    log("ALL DONE")


if __name__ == "__main__":
    main()
