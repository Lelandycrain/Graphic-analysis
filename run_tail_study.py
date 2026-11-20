"""F9 排雷实测：尾部集中度 + 各标记的事后收益 + 否决效果。

用法: py run_tail_study.py 400
输出: output/tail_study.txt
"""
import copy
import os
import sys

import numpy as np
import pandas as pd

from src.backtest.engine import BacktestEngine
from src.config import CONFIG
from src.research.overlay import build_ths_cap
from src.research.tail_risk import (
    compute_flags,
    loss_concentration,
    should_veto,
    tail_stats,
)
from src.research.universe import sample_codes
from src.strategy.entry_scan import scan_entries

N = int(sys.argv[1]) if len(sys.argv) > 1 else 400
START, END = "2024-01-01", "2026-11-06"
CODES = sample_codes(N)
NEW = "data/cache/bulk/{c}_20240101_20261106.pkl"
OLD = "data/cache/bulk_hist/{c}.pkl"

rows = []


def flush():
    open("output/tail_study.txt", "w", encoding="utf-8").write("\n".join(rows) + "\n")
    print("\n".join(rows), flush=True)


daily = {}
for code in CODES:
    for path in (NEW.format(c=code), OLD.format(c=code)):
        if not os.path.exists(path):
            continue
        try:
            d = pd.read_pickle(path)
        except Exception:  # noqa: BLE001
            continue
        if d is None or d.empty:
            continue
        d = d.copy()
        d["date"] = pd.to_datetime(d["date"])
        d = d[(d["date"] >= START) & (d["date"] <= END)]
        if len(d) >= 60:
            daily[code] = d.reset_index(drop=True)
            break

sig = scan_entries(daily, top_k=3, gap_range=(0.03, 0.05), state_gate=False,
                   market_filter=False)
rows.append(f"样本 {len(daily)} 只（universe_{N}）| 信号 {len(sig)} | {START}~{END}")
flush()

# 市场等权累计（偏离值基准代理）
mk = pd.concat([d[["date", "pct_chg"]] for d in daily.values()], ignore_index=True)
mk = mk.groupby("date")["pct_chg"].mean().sort_index() / 100.0
nav = (1 + mk).cumprod()
mkt10 = (nav / nav.shift(10) - 1.0).to_dict()
mkt30 = (nav / nav.shift(30) - 1.0).to_dict()

records = []
for _, r in sig.iterrows():
    df = daily.get(r["code"])
    if df is None:
        continue
    idx = df.index[df["date"] == pd.Timestamp(r["date"])]
    if not len(idx):
        continue
    i = int(idx[0])
    if i + 5 >= len(df):
        continue
    f = compute_flags(df, i, r["code"], mkt10.get(pd.Timestamp(r["date"])),
                      mkt30.get(pd.Timestamp(r["date"])))
    fwd = float(df["close"].iloc[i + 5] / df["close"].iloc[i] - 1.0)
    f.update({"code": r["code"], "date": r["date"], "fwd5": fwd,
              "veto": should_veto(f)})
    records.append(f)

rec = pd.DataFrame(records)
rows.append(f"可评估信号 {len(rec)} | 否决 {int(rec['veto'].sum())} "
            f"({rec['veto'].mean():.1%})")
flush()

# ---------- A. 每个标记的事后收益 ----------
rows.append("")
rows.append("A. 各排雷标记的事后收益（T+5，未扣成本）")
rows.append(f"{'标记':<16} | {'n':>4} | {'均值':>8} | {'中位':>8} | {'P5(最差5%)':>10} | {'胜率':>6}")
FLAGS = ["dev_severe", "dev_warning", "new_listing", "limit_down_recent",
         "suspended", "ma_break", "high_position", "turnover_hot", "vol_spike"]
for flag in FLAGS:
    sub = rec[rec[flag].astype(bool)]
    if sub.empty:
        rows.append(f"{flag:<16} | {0:>4} | {'—':>8} | {'—':>8} | {'—':>10} | {'—':>6}")
        continue
    t = tail_stats(sub["fwd5"].to_numpy())
    rows.append(f"{flag:<16} | {t['n']:>4.0f} | {t['mean']:>8.2%} | {t['median']:>8.2%} | "
                f"{t['p5']:>10.2%} | {t['win']:>6.2%}")
t_all = tail_stats(rec["fwd5"].to_numpy())
rows.append(f"{'全部信号':<16} | {t_all['n']:>4.0f} | {t_all['mean']:>8.2%} | "
            f"{t_all['median']:>8.2%} | {t_all['p5']:>10.2%} | {t_all['win']:>6.2%}")
flush()

# ---------- B. 否决效果 ----------
rows.append("")
rows.append("B. 一票否决的效果（否决 vs 通过）")
rows.append(f"{'组别':<8} | {'n':>4} | {'均值':>8} | {'中位':>8} | {'P5':>8} | {'胜率':>6} | {'亏损占比':>8}")
for name, sub in (("否决", rec[rec["veto"]]), ("通过", rec[~rec["veto"]])):
    if sub.empty:
        continue
    t = tail_stats(sub["fwd5"].to_numpy())
    neg = sub["fwd5"].clip(upper=0).sum()
    total_neg = rec["fwd5"].clip(upper=0).sum()
    rows.append(f"{name:<8} | {t['n']:>4.0f} | {t['mean']:>8.2%} | {t['median']:>8.2%} | "
                f"{t['p5']:>8.2%} | {t['win']:>6.2%} | {neg / total_neg:>8.1%}")
flush()

# ---------- C. 回测交易的尾部集中度 ----------
CAP = build_ths_cap(pd.read_csv("output/ths_hist.csv"), mode="blend")
CFG = copy.deepcopy(CONFIG)
CFG["position"]["max_positions"] = 2
TRADED = {c: daily[c] for c in set(sig["code"]) if c in daily}
res = BacktestEngine(CFG).run(
    price_data=TRADED, signals=sig, daily_cycle=None,
    max_hold_days=5, stop_loss_pct=0.08, take_profit_pct=0.50,
    block_limit_up_buy=True, cap_series=CAP,
)
tr = res.trades
sells = tr[tr["action"] == "sell"].copy() if not tr.empty else pd.DataFrame()
m = res.metrics
rows.append("")
rows.append(f"C. 交易层尾部集中度（交易 {int(m['n_trades'])} | 收益 {m['total_return']:+.2%} | "
            f"回撤 {m['max_drawdown']:.2%} | PF {m['profit_factor']:.2f}）")
if not sells.empty:
    pnl = sells["pnl"].to_numpy()
    c5 = loss_concentration(pnl, 0.05)
    c1 = loss_concentration(pnl, 0.01)
    rows.append(f"亏损笔数 {int(c5['n_loss'])} / {len(pnl)}（{c5['n_loss'] / len(pnl):.1%}）")
    rows.append(f"最差 5% 交易贡献毛亏损：{c5['share_top']:.1%}")
    rows.append(f"最差 1% 交易贡献毛亏损：{c1['share_top']:.1%}")
    rows.append(f"单笔最大亏损占毛亏损：{c5['share_top1']:.1%}")
    worst = sells.nsmallest(5, "pnl")[["date", "code", "pnl", "reason"]]
    rows.append("最差 5 笔：")
    for _, r in worst.iterrows():
        rows.append(f"  {pd.Timestamp(r['date']).date()} {r['code']} "
                    f"{float(r['pnl']):>10,.0f} 元 ({r.get('reason', '')})")
flush()

# ---------- D. 按板块的尾部（止损宽度 vs 涨跌幅） ----------
from src.utils import get_board, get_board_name  # noqa: E402

rows.append("")
rows.append("D. 按板块的亏损结构（止损 8% 是否与涨跌幅匹配）")
rows.append(f"{'板块':<8} | {'交易':>4} | {'均值':>9} | {'最差':>9} | {'亏损占比':>8} | {'止损占比':>8}")
if not sells.empty:
    sells = sells.copy()
    sells["board"] = sells["code"].astype(str).str.zfill(6).map(get_board)
    total_neg = float(-sells["pnl"].clip(upper=0).sum())
    for b, sub in sells.groupby("board"):
        neg = float(-sub["pnl"].clip(upper=0).sum())
        stop_share = float((sub.get("reason", pd.Series(dtype=str)) == "止损").mean())
        rows.append(f"{get_board_name(sub['code'].iloc[0]):<8} | {len(sub):>4} | "
                    f"{sub['pnl'].mean():>9,.0f} | {sub['pnl'].min():>9,.0f} | "
                    f"{neg / max(total_neg, 1):>8.1%} | {stop_share:>8.1%}")
flush()



