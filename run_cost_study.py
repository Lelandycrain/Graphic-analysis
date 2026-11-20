"""F7 成本/换手实测：毛收益 vs 净收益、成本敏感性、持有期、最低佣金、冲击成本。

用法: py run_cost_study.py 443 2024-01-01 2026-11-06
输出: output/cost_study.txt
"""
import copy
import os
import sys

import numpy as np
import pandas as pd

from src.backtest.engine import BacktestEngine
from src.config import CONFIG
from src.research.cost_model import (
    impact_bp,
    roundtrip_cost,
    roundtrip_cost_with_min,
)
from src.research.overlay import build_ths_cap
from src.strategy.entry_scan import scan_entries

N = int(sys.argv[1]) if len(sys.argv) > 1 else 443
START = sys.argv[2] if len(sys.argv) > 2 else "2024-01-01"
END = sys.argv[3] if len(sys.argv) > 3 else "2026-11-06"
YEARS = (pd.Timestamp(END) - pd.Timestamp(START)).days / 365.25

MANIFEST = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
STEP = len(MANIFEST) / N
CODES = [MANIFEST[int(i * STEP)] for i in range(N)]
NEW = "data/cache/bulk/{c}_20240101_20261106.pkl"
OLD = "data/cache/bulk_hist/{c}.pkl"

rows = []


def flush():
    text = "\n".join(rows)
    open("output/cost_study.txt", "w", encoding="utf-8").write(text + "\n")
    print(text, flush=True)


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

rows.append(f"样本 {len(daily)} 只 | {START}~{END} | 年数 {YEARS:.2f}")
rows.append(f"默认往返成本 {roundtrip_cost():.4%}")
flush()

sig = scan_entries(daily, top_k=3, gap_range=(0.03, 0.05), state_gate=False,
                   market_filter=False)
rows.append(f"信号 {len(sig)} 笔")
flush()

# ---------- A. 毛收益 vs 净收益（事件级，T+1/3/5） ----------
c = roundtrip_cost()
rows.append("")
rows.append("A. 事件级毛收益 vs 净收益（买信号日收盘）")
rows.append(f"{'持有':>4} | {'n':>5} | {'毛均值':>8} | {'毛中位':>8} | {'净均值':>8} | "
            f"{'成本/毛':>8} | {'胜率(毛)':>8} | {'胜率(净)':>8}")
for h in (1, 3, 5):
    rets = []
    for _, r in sig.iterrows():
        df = daily.get(r["code"])
        if df is None:
            continue
        idx = df.index[df["date"] == pd.Timestamp(r["date"])]
        if not len(idx):
            continue
        i = int(idx[0])
        if i + h >= len(df):
            continue
        rets.append(float(df["close"].iloc[i + h] / df["close"].iloc[i] - 1.0))
    if not rets:
        continue
    a = np.array(rets)
    gross, net = a.mean(), a.mean() - c
    rows.append(f"{h:>4} | {len(a):>5} | {gross:>8.2%} | {np.median(a):>8.2%} | {net:>8.2%} | "
                f"{(c / gross if gross > 0 else float('nan')):>8.1%} | "
                f"{(a > 0).mean():>8.2%} | {(a > c).mean():>8.2%}")
flush()

# ---------- B. 成本敏感性 ----------
CAP = build_ths_cap(pd.read_csv("output/ths_hist.csv"), mode="blend")
BASE = copy.deepcopy(CONFIG)
BASE["position"]["max_positions"] = 2
TRADED = {cc: daily[cc] for cc in set(sig["code"]) if cc in daily}

rows.append("")
rows.append("B. 成本敏感性（同信号，hold=5，成本倍率 ×0.5/1/2/3）")
rows.append(f"{'倍率':>4} | {'交易':>4} | {'收益':>8} | {'费用/初始':>9} | {'年摩擦':>7} | "
            f"{'换手倍数':>8} | {'单笔成本':>8}")
for mult in (0.5, 1.0, 2.0, 3.0):
    cfg = copy.deepcopy(BASE)
    cfg["backtest"]["commission_rate"] *= mult
    cfg["backtest"]["stamp_duty"] *= mult
    cfg["backtest"]["slippage"] *= mult
    res = BacktestEngine(cfg).run(
        price_data=TRADED, signals=sig, daily_cycle=None,
        max_hold_days=5, stop_loss_pct=0.08, take_profit_pct=0.50,
        block_limit_up_buy=True, cap_series=CAP,
    )
    t = res.trades
    fees = float(t["fee"].sum()) if not t.empty else 0.0
    traded = float(t["amount"].sum()) if not t.empty else 0.0
    init = float(cfg["position"]["total_capital"])
    rows.append(f"{mult:>4.1f} | {int(res.metrics['n_trades']):>4} | "
                f"{res.metrics['total_return']:>8.2%} | {fees / init:>9.2%} | "
                f"{fees / init / YEARS:>7.2%} | {traded / init:>8.1f} | "
                f"{roundtrip_cost() * mult:>8.2%}")
    flush()

# ---------- C. 持有期（换手频率） ----------
rows.append("")
rows.append("C. 持有期 2/5/10 天（成本 ×1，衡量换手频率的代价）")
rows.append(f"{'hold':>4} | {'交易':>4} | {'收益':>8} | {'年摩擦':>7} | {'换手':>6} | {'Sharpe':>6}")
for hold in (2, 5, 10):
    res = BacktestEngine(BASE).run(
        price_data=TRADED, signals=sig, daily_cycle=None,
        max_hold_days=hold, stop_loss_pct=0.08, take_profit_pct=0.50,
        block_limit_up_buy=True, cap_series=CAP,
    )
    t = res.trades
    fees = float(t["fee"].sum()) if not t.empty else 0.0
    rows.append(f"{hold:>4} | {int(res.metrics['n_trades']):>4} | "
                f"{res.metrics['total_return']:>8.2%} | {fees / 1_000_000 / YEARS:>7.2%} | "
                f"{float(t['amount'].sum()) / 1_000_000:>6.1f} | "
                f"{res.metrics['sharpe']:>6.2f}")
    flush()

# ---------- D. 最低佣金（小账户非线性） ----------
rows.append("")
rows.append("D. 最低佣金效应（单票仓位 25% 时，往返成本占下单金额）")
rows.append(f"{'账户资金':>10} | {'单票金额':>10} | {'往返成本':>8}")
for equity in (50_000, 100_000, 200_000, 500_000, 1_000_000, 5_000_000):
    order = equity * 0.25
    rows.append(f"{equity:>10,} | {order:>10,.0f} | {roundtrip_cost_with_min(order):>8.2%}")
flush()

# ---------- E. 冲击成本 ----------
amts = []
for cc in list(TRADED)[:200]:
    amts.extend(TRADED[cc]["amount"].tail(250).tolist())
median_amt = float(np.median(amts)) if amts else 0.0
rows.append("")
rows.append(f"E. 冲击成本（样本中位日成交额 {median_amt:,.0f} 元）")
rows.append(f"{'单笔下单额':>12} | {'占日成交额':>9} | {'冲击(bp)':>8}")
for order in (100_000, 250_000, 500_000, 1_000_000):
    rows.append(f"{order:>12,} | {order / median_amt:>9.3%} | "
                f"{impact_bp(order, median_amt):>8.2f}")
flush()


