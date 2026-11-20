"""同花顺 7 个情绪指数的同构复刻与预测力检验（研究脚本）。

用法: py run_ths_proxy.py
输出: output/ths_proxy_series.csv（逐日序列）, output/ths_proxy_summary.txt（汇总）

映射（可复刻部分）：
  883986 昨日非ST涨停表现  -> prev_is_lu（含一字）
  883992 昨日非ST打板      -> prev_touched_lu & ~prev_is_yizi（非一字、可交易）
  883987 昨日非ST炸板      -> prev_touched_lu & ~prev_is_lu
  883988 昨日非ST连板      -> prev_is_lu & prev_board>=2
  883410 最近多板          -> 近5日涨停数 >= 2
  883404 同花顺情绪指数    -> 近5日曾涨停/曾跌停（混合池）
  883418 微盘股            -> 无法复刻（缺市值），跳过
"""
import numpy as np
import pandas as pd

from src.backtest.replay import build_stock_panel
from src.data.bulk import BulkDownloader

START, END, N = "20240101", "20261106", 300
manifest = open("data/cache/universe_manifest.txt", encoding="utf-8").read().split()
step = len(manifest) / N
codes = [manifest[int(i * step)] for i in range(N)]
bd = BulkDownloader(start_date=START, end_date=END, max_workers=1)
daily = {c: bd.load_cached(c) for c in codes}
daily = {c: d for c, d in daily.items() if d is not None and not d.empty}
panel = build_stock_panel(daily)

frames = []
for code, df in panel.items():
    d = df[["date", "pct_chg", "is_lu", "is_dt", "touched_lu", "board_count", "high", "low"]].copy()
    d["is_yizi"] = (d["is_lu"]) & ((d["high"] - d["low"]).abs() < 1e-9)
    d["touched_ld"] = d["is_dt"]
    d["ext_flag"] = (d["touched_lu"] | d["touched_ld"]).astype(int)
    d["code"] = code
    frames.append(d)

long = pd.concat(frames, ignore_index=True).sort_values(["code", "date"])

for col in ["is_lu", "touched_lu", "is_yizi", "board_count"]:
    long["prev_" + col] = long.groupby("code")[col].shift(1)
long["lu5"] = long.groupby("code")["is_lu"].transform(lambda s: s.rolling(5, min_periods=1).sum())
long["prev_lu5"] = long.groupby("code")["lu5"].shift(1)
long["ext5"] = long.groupby("code")["ext_flag"].transform(lambda s: s.rolling(5, min_periods=1).max())
long["prev_ext5"] = long.groupby("code")["ext5"].shift(1)

def _mean(mask: pd.Series) -> pd.Series:
    return long[mask].groupby("date")["pct_chg"].mean()

proxy = pd.DataFrame({
    "S986_all": _mean(long["prev_is_lu"] == 1),
    "S986n_sealed_non_yizi": _mean((long["prev_is_lu"] == 1) & (long["prev_is_yizi"] == 0)),
    "S992_non_yizi": _mean((long["prev_touched_lu"] == 1) & (long["prev_is_yizi"] == 0)),
    "S987_zhaban": _mean((long["prev_touched_lu"] == 1) & (long["prev_is_lu"] == 0)),
    "S988_lianban": _mean((long["prev_is_lu"] == 1) & (long["prev_board_count"] >= 2)),
    "S410_multi5": _mean(long["prev_lu5"] >= 2),
    "S404_extreme5": _mean(long["prev_ext5"] == 1),
}).sort_index()

proxy["一字溢价"] = proxy["S986_all"] - proxy["S992_non_yizi"]
proxy["打板赔率"] = proxy["S992_non_yizi"] - proxy["S987_zhaban"]
proxy["高度有效性"] = proxy["S988_lianban"] - proxy["S992_non_yizi"]
proxy.to_csv("output/ths_proxy_series.csv", encoding="utf-8-sig")

Y = proxy["S992_non_yizi"].shift(-1)  # 次日"可交易打板"收益
res = []
res.append("=== 水平（%）===")
res.append(proxy.mean().round(3).to_string())
res.append("\n=== 相关系数矩阵 ===")
res.append(proxy.corr().round(2).to_string())

res.append("\n=== 预测力：X(t) vs 次日可交易打板收益 Y(t+1) ===")
res.append(f"{'X':<16}{'spearman':>10}{'Q1':>9}{'Q2':>9}{'Q3':>9}{'Q4':>9}{'Q5':>9}{'Q5-Q1':>9}")
for col in ["S986_all", "S986n_sealed_non_yizi", "S992_non_yizi", "S987_zhaban",
            "S988_lianban", "S410_multi5", "S404_extreme5",
            "一字溢价", "打板赔率", "高度有效性"]:
    x = proxy[col]
    pair = pd.DataFrame({"x": x, "y": Y}).dropna()
    if len(pair) < 60:
        continue
    ic = pair["x"].corr(pair["y"], method="spearman")
    q = pd.qcut(pair["x"], 5, labels=False, duplicates="drop")
    means = pair.groupby(q)["y"].mean().reindex(range(5))
    res.append(f"{col:<16}{ic:>10.3f}" + "".join(f"{v:>9.3f}" for v in means.values)
               + f"{means.iloc[-1]-means.iloc[0]:>9.3f}")

res.append("\n=== 事前集合 vs 幸存者（%）===")
res.append(f"封住且非一字 S986n : {proxy['S986n_sealed_non_yizi'].mean():.3f}")
res.append(f"炸板 S987          : {proxy['S987_zhaban'].mean():.3f}")
res.append(f"事前集合 S992      : {proxy['S992_non_yizi'].mean():.3f}")
res.append(f"含一字 S986        : {proxy['S986_all'].mean():.3f}")
res.append(f"幸存者(986) − 事前集合(992) = "
           f"{proxy['S986_all'].mean() - proxy['S992_non_yizi'].mean():.3f}pp")

res.append("\n=== 883404 作为分界线（极端资金净方向）===")
for label, mask in [("404 > 0 (净流入)", proxy["S404_extreme5"] > 0),
                    ("404 < 0 (净流出)", proxy["S404_extreme5"] < 0)]:
    y = Y[mask]
    if y.notna().sum() >= 20:
        res.append(f"{label}: n={int(mask.sum())}, 次日可交易打板 {y.mean():.3f}%, "
                   f"胜率 {float((y > 0).mean()):.3f}")

open("output/ths_proxy_summary.txt", "w", encoding="utf-8").write("\n".join(res) + "\n")
