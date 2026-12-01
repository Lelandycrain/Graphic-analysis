"""真实同花顺指数：情绪分档叠加回测（992 分位定仓位 + 404 开关）。

输入：output/ths_hist.csv
输出：output/ths_overlay_summary.csv / .txt, output/ths_overlay_daily.csv
"""
import numpy as np
import pandas as pd

from src.research.overlay import (
    cap_from_bucket,
    deadband,
    overlay_backtest,
    rolling_bucket,
    smooth_cap,
)

df = pd.read_csv("output/ths_hist.csv", parse_dates=["date"]).set_index("date").sort_index()
s992 = pd.to_numeric(df["883992"], errors="coerce")
r = s992 / 100.0
x404 = pd.to_numeric(df["883404"], errors="coerce")

# 信号（t 日收盘确定，overlay 内部 shift(1)）
bucket = rolling_bucket(s992, window=250, min_periods=60, q=5)
cap_q = cap_from_bucket(bucket)
switch = pd.Series(np.where(x404 < 0, 0.6, 1.0), index=df.index)
cap_q404 = cap_q * switch
cap_404 = pd.Series(np.where(x404 < 0, 0.5, 1.0), index=df.index)

# 周频版：每周最后一个交易日更新一次，其余沿用
cap_q_weekly = cap_q.resample("W-FRI").last().reindex(df.index, method="ffill")

# 迟滞版：档位变化 < 2 档时不调仓（降低换手）
CAP_MAP = {1: 0.2, 2: 0.3, 3: 0.5, 4: 0.7, 5: 0.8}
hyst, last_b, last_cap = [], None, None
for b in bucket:
    if pd.isna(b):
        hyst.append(np.nan)
        continue
    b = int(b)
    if last_b is None:
        last_b, last_cap = b, CAP_MAP[b]
    elif abs(b - last_b) >= 2:
        last_b, last_cap = b, CAP_MAP[b]
    hyst.append(last_cap)
cap_hyst = pd.Series(hyst, index=df.index)

# 混合：一半分位仓位 + 一半 404 开关（避免叠加后过度降仓）
cap_blend = 0.5 * cap_hyst.fillna(0.5) + 0.5 * cap_404

# 404 连续映射：0.5 + 0.5·sigmoid(404/1.5)，再用死区/EWMA 控换手
x404f = x404.ffill().fillna(0.0)
cap_404_smooth = smooth_cap(x404f, lo=0.5, hi=1.0, scale=1.5)
cap_404_smooth_db = deadband(cap_404_smooth, band=0.05)
cap_404_smooth_db10 = deadband(cap_404_smooth, band=0.10)
cap_404_ewma = smooth_cap(x404f.ewm(span=5, min_periods=1).mean(), lo=0.5, hi=1.0, scale=1.5)
cap_blend_smooth = 0.5 * cap_hyst.fillna(0.5) + 0.5 * cap_404_smooth

variants = {
    "买入持有(1.0)": pd.Series(1.0, index=df.index),
    "固定半仓(0.5)": pd.Series(0.5, index=df.index),
    "992分位(每日)": cap_q,
    "992分位(迟滞2档)": cap_hyst,
    "992分位(每周)": cap_q_weekly,
    "992分位+404开关": cap_q404,
    "仅404开关(二元)": cap_404,
    "404连续(σ1.5)": cap_404_smooth,
    "404连续+死区0.05": cap_404_smooth_db,
    "404连续+死区0.10": cap_404_smooth_db10,
    "404连续+EWMA5": cap_404_ewma,
    "混合(0.5分位+0.5开关)": cap_blend,
    "混合(0.5迟滞+0.5连续)": cap_blend_smooth,
}

rows, dailies = [], {}
for name, cap in variants.items():
    d, m = overlay_backtest(r, cap, cost_bps=10.0, lag=1)
    rows.append({"variant": name, **m})
    dailies[name] = d

res = pd.DataFrame(rows)
res.to_csv("output/ths_overlay_summary.csv", index=False, encoding="utf-8-sig")
dailies["992分位+404开关"].to_csv("output/ths_overlay_daily.csv", encoding="utf-8-sig")

lines = [f"样本: {r.notna().sum()} 天 | {r.dropna().index[0].date()} ~ {r.dropna().index[-1].date()}",
         "成本: 每次仓位变化 10bp（不含标的自换手）", ""]
lines.append(res.to_string(index=False))
lines.append("")
lines.append("注：883992 是每日再平衡的累计指数，绝对收益被放大，重点看 Sharpe / 回撤 / Calmar 的相对差异。")
lines.append(f"信号覆盖: 992有值{int(s992.notna().sum())}天, 404有值{int(x404.notna().sum())}天; "
             f"cap_q非空{int(cap_q.notna().sum())}天")

# 分档 → 次日收益（真实数据的信号质量）
y = s992.shift(-1)
tab = pd.DataFrame({"b": bucket, "y": y}).dropna().groupby("b")["y"].agg(
    n="size", mean="mean", win=lambda v: (v > 0).mean())
lines.append("\n分档 → 次日 992（%）：")
lines.append(tab.round(3).to_string())

# 成本敏感性：二元 vs 连续，在 10/30/50bp 下的表现
sens = []
for c in (10, 30, 50):
    for name in ["仅404开关(二元)", "404连续+死区0.10",
                 "混合(0.5分位+0.5开关)", "混合(0.5迟滞+0.5连续)"]:
        _, mm = overlay_backtest(r, variants[name], cost_bps=c, lag=1)
        sens.append({"cost_bps": c, "variant": name,
                     "sharpe": mm["sharpe"], "calmar": mm["calmar"],
                     "max_dd": mm["max_drawdown"], "total": mm["total_return"],
                     "turnover": mm["turnover"]})
sens_df = pd.DataFrame(sens)
sens_df.to_csv("output/ths_overlay_costs.csv", index=False, encoding="utf-8-sig")
lines.append("\n=== 成本敏感性（换手成本 10/30/50bp）===")
lines.append(sens_df.to_string(index=False))

out = "\n".join(lines)
open("output/ths_overlay_summary.txt", "w", encoding="utf-8").write(out + "\n")
try:
    print(out)
except UnicodeEncodeError:
    pass
