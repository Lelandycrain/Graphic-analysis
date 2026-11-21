"""I2 验证：真渗透率（仅当前）+ 拥挤度代理（可回测）。

Q1 新能源车渗透率现在处于什么阶段？（真数据，但只有 12 个月窗口）
Q2 用"成交额/250 日均值"作为**资金关注度阶段代理**，能否预测行业指数未来收益？
Q3 拥挤（≥2×）是否该回避？无人问津（≤0.5×）是否机会？

口径：attention 只用 T 日及以前；标签 = T+1 起的 5/20 日收益。
输出：output/trend_study_report.txt
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.factors.trend_stage import (  # noqa: E402
    attention_level,
    attention_ratio,
    fetch_nev_penetration,
    nev_stage,
)
from src.research.macro_regime_study import permutation_p, welch_t  # noqa: E402

START = os.environ.get("TS_START", "20240101")
END = os.environ.get("TS_END", "20261120")
PERM = int(os.environ.get("TS_PERM", "500"))
INDUSTRIES = ("钢铁", "工业金属", "化学制品", "建筑材料", "电池", "光伏设备",
              "半导体", "汽车整车")

t0 = time.time()
out_dir = ROOT / "output"
out_dir.mkdir(exist_ok=True)
report = out_dir / "trend_study_report.txt"
tmp = out_dir / "trend_study_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


def rank_ic(x: pd.Series, y: pd.Series) -> float:
    df = pd.concat([x, y], axis=1).dropna()
    if len(df) < 30:
        return float("nan")
    return float(df.iloc[:, 0].corr(df.iloc[:, 1], method="spearman"))


lines = ["=" * 84, f"I2 产业趋势阶段验证  样本 {START}~{END}", "=" * 84]

# A) 真渗透率
lines.append("\n### A) 新能源车渗透率（乘联会，真数据；**仅 12 个月窗口，不可回测**）")
pen = fetch_nev_penetration()
if pen is not None and not pen.empty:
    lines.append(pen.to_string(index=False))
    st = nev_stage()
    lines.append(f"\n  最新 {st.get('as_of')}：渗透率 {st.get('level'):.1%} "
                 f"斜率 {st.get('slope'):+.2%}/月 -> 阶段 **{st.get('stage')}**")
    lines.append(f"  {st.get('text')}")
    lines.append(f"  约束：最多持 {st.get('max_hold_days')} 日，"
                 f"隔夜 {'允许' if st.get('overnight') else '禁止'}")
else:
    lines.append("（渗透率数据缺失）")

# B) 拥挤度代理（可回测）
lines.append("\n### B) 拥挤度代理 = 成交额 / 250 日均值（**不是产业渗透率**）")
import akshare as ak  # noqa: E402

rows, pooled = [], []
for name in INDUSTRIES:
    try:
        raw = ak.stock_board_industry_index_ths(symbol=name, start_date=START, end_date=END)
    except Exception as e:  # noqa: BLE001
        say(f"!! {name} 指数获取失败: {type(e).__name__}")
        continue
    if raw is None or raw.empty:
        continue
    d = pd.DataFrame({
        "date": pd.to_datetime(raw["日期"], errors="coerce"),
        "close": pd.to_numeric(raw["收盘价"], errors="coerce"),
        "amount": pd.to_numeric(raw.get("成交额"), errors="coerce"),
    }).dropna(subset=["date", "close"]).set_index("date").sort_index()
    att = attention_ratio(amount=d["amount"])
    fwd5 = d["close"].shift(-6) / d["close"].shift(-1) - 1
    fwd20 = d["close"].shift(-21) / d["close"].shift(-1) - 1
    df = pd.DataFrame({"att": att, "fwd5": fwd5, "fwd20": fwd20}).dropna(subset=["att"])
    if df.empty:
        continue
    df["bucket"] = np.where(df["att"] >= 2.0, "hot",
                            np.where(df["att"] <= 0.5, "cold", "normal"))
    row = {"industry": name, "n": len(df),
           "IC_att_fwd5": round(rank_ic(df["att"], df["fwd5"]), 3),
           "IC_att_fwd20": round(rank_ic(df["att"], df["fwd20"]), 3),
           "att_last": round(float(df["att"].iloc[-1]), 2)}
    for b in ("cold", "normal", "hot"):
        sub = df.loc[df["bucket"] == b, "fwd5"]
        row[f"{b}_fwd5"] = round(float(sub.mean()), 4) if len(sub) else None
        row[f"n_{b}"] = int(len(sub))
    rows.append(row)
    pooled.append(df.assign(industry=name))
    say(f"{name}: {len(df)} 日，最新拥挤度 {df['att'].iloc[-1]:.2f}×")

lines.append(pd.DataFrame(rows).to_string(index=False))

# C) 汇总
if pooled:
    all_df = pd.concat(pooled)
    lines.append(f"\n### C) 汇总（{all_df['industry'].nunique()} 个行业混合）")
    lines.append(f"  IC(拥挤度 → 5 日)  = {rank_ic(all_df['att'], all_df['fwd5']):+.3f}")
    lines.append(f"  IC(拥挤度 → 20 日) = {rank_ic(all_df['att'], all_df['fwd20']):+.3f}")
    g = all_df.groupby("bucket")[["fwd5", "fwd20"]].agg(["mean", "count"])
    lines.append("\n  分档均值：\n" + g.round(4).to_string())
    hot = all_df.loc[all_df["bucket"] == "hot", "fwd5"].dropna().to_numpy()
    cold = all_df.loc[all_df["bucket"] == "cold", "fwd5"].dropna().to_numpy()
    norm = all_df.loc[all_df["bucket"] == "normal", "fwd5"].dropna().to_numpy()
    if len(hot) > 2 and len(norm) > 2:
        lines.append(f"\n  hot  fwd5 = {hot.mean():+.2%}（n={len(hot)}，胜率 {(hot > 0).mean():.1%}）"
                     f" vs normal {norm.mean():+.2%}（n={len(norm)}）| "
                     f"差 {hot.mean() - norm.mean():+.2%} t={welch_t(hot, norm):.2f} "
                     f"p={permutation_p(hot, norm, n_perm=PERM):.4f}")
    if len(cold) > 2 and len(norm) > 2:
        lines.append(f"  cold fwd5 = {cold.mean():+.2%}（n={len(cold)}，胜率 {(cold > 0).mean():.1%}）"
                     f" vs normal {norm.mean():+.2%} | "
                     f"差 {cold.mean() - norm.mean():+.2%} t={welch_t(cold, norm):.2f} "
                     f"p={permutation_p(cold, norm, n_perm=PERM):.4f}")
    try:
        q_df = all_df.dropna(subset=["att", "fwd5"]).copy()
        q_df["q"] = pd.qcut(q_df["att"], 5, labels=False, duplicates="drop")
        q = q_df.groupby("q")["fwd5"].agg(["mean", "count"])
        lines.append("\n  拥挤度五分组（fwd5 均值）：\n" + q.round(4).to_string())
    except Exception as e:  # noqa: BLE001
        lines.append(f"  五分组失败: {e}")

    # D) 当前各行业提示
    lines.append("\n### D) 最新拥挤度与提示")
    for name in all_df["industry"].unique():
        sub = all_df[all_df["industry"] == name]
        a = float(sub["att"].iloc[-1])
        lv = attention_level(a)
        lines.append(f"  {name:8s} {str(sub.index[-1])[:10]} 拥挤度 {a:.2f}× -> "
                     f"{lv['level']:7s} {lv['hint']}")

say(f"耗时 {time.time() - t0:.1f}s")
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("TREND_REPORT_READY", flush=True)


