"""F8 可成交性实测：成交价假设、被挡样本、隔夜跳空、流动性分层、容量。

用法: py run_exec_study.py 440 2024-01-01 2026-11-06
输出: output/exec_study.txt
"""
import copy
import os
import sys

import numpy as np
import pandas as pd

from src.backtest.engine import BacktestEngine
from src.config import CONFIG
from src.research.cost_model import roundtrip_cost
from src.research.liquidity import (
    capacity_days,
    is_limit_up_close,
    is_yizi,
    liquidity_bucket,
)
from src.research.overlay import build_ths_cap
from src.strategy.entry_scan import scan_entries
from src.utils import get_limit_pct

N = int(sys.argv[1]) if len(sys.argv) > 1 else 440
START = sys.argv[2] if len(sys.argv) > 2 else "2024-01-01"
END = sys.argv[3] if len(sys.argv) > 3 else "2026-11-06"

MANIFEST = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
STEP = len(MANIFEST) / N
CODES = [MANIFEST[int(i * STEP)] for i in range(N)]
NEW = "data/cache/bulk/{c}_20240101_20261106.pkl"
OLD = "data/cache/bulk_hist/{c}.pkl"

rows = []


def flush():
    open("output/exec_study.txt", "w", encoding="utf-8").write("\n".join(rows) + "\n")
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
CAL = sorted(set().union(*[set(d["date"]) for d in daily.values()]))
NEXT = {CAL[i]: CAL[i + 1] for i in range(len(CAL) - 1)}

rows.append(f"样本 {len(daily)} 只 | 信号 {len(sig)} | {START}~{END}")
flush()


def shift(s):
    out = s.copy()
    out["date"] = out["date"].map(NEXT)
    return out.dropna(subset=["date"])


def prev_close(df, i):
    return float(df["close"].iloc[i - 1]) if i > 0 else 0.0

# ---------- A. 三种成交假设 ----------
CAP = build_ths_cap(pd.read_csv("output/ths_hist.csv"), mode="blend")
BASE = copy.deepcopy(CONFIG)
BASE["position"]["max_positions"] = 2
TRADED = {c: daily[c] for c in set(sig["code"]) if c in daily}

rows.append("")
rows.append("A. 成交价假设（同信号，同出场：hold5 / stop8% / TP50%）")
rows.append(f"{'成交假设':<14} | {'交易':>4} | {'收益':>8} | {'回撤':>8} | {'胜率':>6} | "
            f"{'PF':>5} | {'均持':>5}")
VARIANTS = [
    ("t 收盘（乐观）", sig, "close", True),
    ("t+1 收盘", shift(sig), "close", True),
    ("t+1 开盘", shift(sig), "open", False),
]
res_store = {}
for name, s, mode, block in VARIANTS:
    res = BacktestEngine(BASE).run(
        price_data=TRADED, signals=s, daily_cycle=None,
        max_hold_days=5, stop_loss_pct=0.08, take_profit_pct=0.50,
        block_limit_up_buy=block, cap_series=CAP, entry_price_mode=mode,
    )
    m = res.metrics
    res_store[name] = res
    rows.append(f"{name:<14} | {int(m['n_trades']):>4} | {m['total_return']:>8.2%} | "
                f"{m['max_drawdown']:>8.2%} | {m['win_rate']:>6.2%} | "
                f"{m['profit_factor']:>5.2f} | {m['avg_hold_days']:>5.2f}")
    flush()

# ---------- B. 被挡掉的样本（一字 / 收盘封板） ----------
rows.append("")
rows.append("B. 被挡样本的事后收益（T+5，自信号日收盘计）：错过了什么")
rows.append(f"{'类别':<12} | {'n':>4} | {'T+5均值':>8} | {'T+5中位':>8} | {'胜率':>6}")
buckets = {"可成交": [], "收盘封板": [], "一字板": []}
for _, r in sig.iterrows():
    df = daily.get(r["code"])
    if df is None:
        continue
    idx = df.index[df["date"] == pd.Timestamp(r["date"])]
    if not len(idx):
        continue
    i = int(idx[0])
    if i + 5 >= len(df) or i == 0:
        continue
    row, pc = df.iloc[i], prev_close(df, i)
    fwd = float(df["close"].iloc[i + 5] / df["close"].iloc[i] - 1.0)
    if is_yizi(row, r["code"], get_limit_pct):
        buckets["一字板"].append(fwd)
    elif is_limit_up_close(row, pc, r["code"], get_limit_pct):
        buckets["收盘封板"].append(fwd)
    else:
        buckets["可成交"].append(fwd)
for k, arr in buckets.items():
    if not arr:
        rows.append(f"{k:<12} | {0:>4} | {'—':>8} | {'—':>8} | {'—':>6}")
        continue
    a = np.array(arr)
    rows.append(f"{k:<12} | {len(a):>4} | {a.mean():>8.2%} | {np.median(a):>8.2%} | "
                f"{(a > 0).mean():>6.2%}")
flush()

# ---------- C. 隔夜跳空（延迟一天的成本） ----------
rows.append("")
rows.append("C. 信号日 → 次日开盘的跳空（把「收盘价成交」改成「次日开盘」的真实代价）")
gaps, cc = [], []
for _, r in sig.iterrows():
    df = daily.get(r["code"])
    if df is None:
        continue
    idx = df.index[df["date"] == pd.Timestamp(r["date"])]
    if not len(idx):
        continue
    i = int(idx[0])
    if i + 1 >= len(df):
        continue
    gaps.append(float(df["open"].iloc[i + 1] / df["close"].iloc[i] - 1.0))
    cc.append(float(df["close"].iloc[i + 1] / df["close"].iloc[i] - 1.0))
g, cc_arr = np.array(gaps), np.array(cc)
rows.append(f"{'指标':<10} | {'均值':>8} | {'中位':>8} | {'P10':>8} | {'P90':>8} | {'>0占比':>7}")
for name, arr in (("次日开盘跳空", g), ("次日收盘涨跌", cc_arr)):
    rows.append(f"{name:<10} | {arr.mean():>8.2%} | {np.median(arr):>8.2%} | "
                f"{np.quantile(arr, 0.1):>8.2%} | {np.quantile(arr, 0.9):>8.2%} | "
                f"{(arr > 0).mean():>7.2%}")
flush()

# ---------- D. 流动性分层 ----------
rows.append("")
rows.append("D. 流动性分层（按信号日成交额；T+5 净收益，扣 0.30%）")
rows.append(f"{'档位':<9} | {'n':>4} | {'毛均值':>8} | {'净均值':>8} | {'胜率':>6} | {'中位成交额':>12}")
buck = {}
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
    amt = float(df["amount"].iloc[i])
    fwd = float(df["close"].iloc[i + 5] / df["close"].iloc[i] - 1.0)
    buck.setdefault(liquidity_bucket(amt), []).append((fwd, amt))
c = roundtrip_cost()
for k in ("S<0.5亿", "M<1亿", "L<3亿", "XL<10亿", "XXL≥10亿"):
    arr = buck.get(k, [])
    if not arr:
        continue
    rets = np.array([x[0] for x in arr])
    amts = np.array([x[1] for x in arr])
    rows.append(f"{k:<9} | {len(rets):>4} | {rets.mean():>8.2%} | {rets.mean() - c:>8.2%} | "
                f"{(rets > c).mean():>6.2%} | {np.median(amts) / 1e8:>10.2f}亿")
flush()

# ---------- E. 容量 ----------
rows.append("")
rows.append("E. 容量（单笔 ≤1% 日成交额时需要几天建/清仓）")
rows.append(f"{'账户':>10} | {'单票25%':>10} | {'S档0.2亿':>10} | {'M档0.7亿':>10} | {'L档2亿':>8} | {'XXL档5亿':>9}")
for eq in (1_000_000, 5_000_000, 20_000_000):
    pos = eq * 0.25
    d_s = capacity_days(pos, 0.2e8, 0.01)
    d_m = capacity_days(pos, 0.7e8, 0.01)
    d_l = capacity_days(pos, 2e8, 0.01)
    d_x = capacity_days(pos, 5e8, 0.01)
    rows.append(f"{eq:>10,} | {pos:>10,.0f} | {d_s:>10.2f} | {d_m:>10.2f} | "
                f"{d_l:>8.2f} | {d_x:>9.2f}")
flush()


