"""F3 实测：MFE/MAE 分布 + 离场策略对比。

信号：F2 唯一候选（弱转强 + 高开3-5%）
期间：IS 2024-2026（300 只） / OOS 2022-2023（267 只）
输出：output/exit_study.txt
"""
import os

import numpy as np
import pandas as pd

from src.data.cleaner import standardize_daily
from src.factors.technical import add_indicators
from src.strategy.entry_scan import scan_entries
from src.strategy.exit_rules import adaptive_stop_pct, forward_mfe_mae, simulate_exit

COST = 0.003
manifest = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
step = len(manifest) / 300
CODES = [manifest[int(i * step)] for i in range(300)]

POLICIES = {
    "fixed5/TP10/h5": dict(stop_pct=0.05, take_profit_pct=0.10, max_hold=5),
    "fixed8/TP50/h5": dict(stop_pct=0.08, take_profit_pct=0.50, max_hold=5),
    "fixed8/无TP/h5": dict(stop_pct=0.08, take_profit_pct=0.99, max_hold=5),
    "fixed8/TP50/h5+时间3": dict(stop_pct=0.08, take_profit_pct=0.50, max_hold=5, time_stop_days=3),
    "fixed12/无TP/h5": dict(stop_pct=0.12, take_profit_pct=0.99, max_hold=5),
}


def load(start, end):
    out = {}
    for code in CODES:
        for p in (f"data/cache/bulk/{code}_20240101_20261106.pkl",
                  f"data/cache/bulk_hist/{code}.pkl"):
            if not os.path.exists(p):
                continue
            try:
                d = standardize_daily(pd.read_pickle(p))
            except Exception:  # noqa: BLE001
                continue
            d = d[(d["date"] >= start) & (d["date"] <= end)]
            if len(d) >= 40:
                out[code] = d.reset_index(drop=True)
                break
    return out


def study(daily, label):
    sig = scan_entries(daily, top_k=10, gap_range=(0.03, 0.05),
                       state_gate=False, market_filter=False)
    sig["date"] = pd.to_datetime(sig["date"])
    prepared, mfe_all = {}, {}
    for code, d in daily.items():
        dd = add_indicators(standardize_daily(d))
        prepared[code] = dd
        mfe_all[code] = forward_mfe_mae(dd, horizon=5)

    recs, fm_rows = [], []
    for _, s in sig.iterrows():
        d = prepared.get(s["code"])
        if d is None:
            continue
        hit = d.index[d["date"] == s["date"]]
        if len(hit) == 0:
            continue
        i = int(hit[0])
        fm = mfe_all[s["code"]].iloc[i]
        fm_rows.append({"mfe": fm["mfe"], "mae": fm["mae"], "t_peak": fm["t_peak"]})
        for name, kw in POLICIES.items():
            r = simulate_exit(d, i, cost=COST, **kw)
            if r:
                recs.append({"policy": name, **r})
        stop_atr = adaptive_stop_pct(d.iloc[: i + 1], s["code"], k=2.0)
        r = simulate_exit(d, i, stop_pct=stop_atr, take_profit_pct=3 * stop_atr,
                          max_hold=5, cost=COST)
        if r:
            recs.append({"policy": "ATR(k2)/TP3R/h5", "stop": round(stop_atr, 4), **r})

    fm_df = pd.DataFrame(fm_rows).dropna()
    rec_df = pd.DataFrame(recs)
    pol = (rec_df.groupby("policy")
           .apply(lambda g: pd.Series({
               "n": len(g),
               "mean": g["ret"].mean(),
               "win": (g["ret"] > 0).mean(),
               "avg_win": g.loc[g["ret"] > 0, "ret"].mean() if (g["ret"] > 0).any() else np.nan,
               "avg_loss": g.loc[g["ret"] <= 0, "ret"].mean() if (g["ret"] <= 0).any() else np.nan,
               "pf": (g.loc[g["ret"] > 0, "ret"].sum() /
                      abs(g.loc[g["ret"] <= 0, "ret"].sum())) if (g["ret"] <= 0).any() else np.inf,
               "stop%": (g["reason"] == "stop").mean(),
               "tp%": (g["reason"] == "tp").mean(),
               "avg_days": g["days"].mean(),
           }), include_groups=False)
           .reset_index())
    q = fm_df.quantile([0.5, 0.7, 0.8, 0.9]).round(4)
    q.index = ["P50", "P70", "P80", "P90"]
    peak = fm_df["t_peak"].value_counts(normalize=True).sort_index().round(3)
    return {
        "label": label, "n_sig": len(sig), "fm": fm_df, "q": q, "peak": peak, "pol": pol,
    }


lines = []
for label, s, e in (("IS 2024-2026", "2024-01-01", "2026-11-06"),
                    ("OOS 2022-2023", "2022-01-01", "2023-12-31")):
    daily = load(s, e)
    res = study(daily, label)
    lines += [f"\n########## {label} | 股票 {len(daily)} | 信号 {res['n_sig']} ##########",
              "\n=== MFE / MAE 分位（入场后 5 日内）===", res["q"].to_string(),
              "\n=== MFE 峰值日分布 ===", res["peak"].to_string(),
              "\n=== 离场策略对比（已扣 0.30%）===", res["pol"].round(4).to_string(index=False)]

out = "\n".join(lines)
open("output/exit_study.txt", "w", encoding="utf-8").write(out + "\n")
try:
    print(out)
except UnicodeEncodeError:
    pass
