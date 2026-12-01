"""I1 验证：商品价格动量 / 库存分位 / 景气分 → 行业指数未来收益。

核心问题（必须回答，否则 I1 只是讲故事）：
    Q1 行业指数的涨跌，能不能被"该行业产品的期货价格动量"解释/预测？
    Q2 "库存分位"是否有增量信息（低库存 → 未来强）？
    Q3 组合成四象限后，tight 组是否真的优于 glut 组？

口径纪律：
  * 特征用 T 日及以前（期货/库存都只有已发生数据）
  * 标签 = 行业指数 **T+1 起** 的 5 日 / 20 日收益（不用 T+0）
  * 报告 rank IC（Spearman）+ 分档均值 + Welch t / 置换检验
  * 行业指数用**同花顺**源（东财 push2 限流）
输出：output/industry_study_report.txt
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

from src.factors.industry_cycle import (  # noqa: E402
    CHAINS,
    chain_indicators,
    chain_score,
    fetch_futures_daily,
    fetch_industry_index,
    fetch_inventory_99,
)
from src.research.macro_regime_study import permutation_p, welch_t  # noqa: E402

START = os.environ.get("IS_START", "20240101")
END = os.environ.get("IS_END", "20261120")
PERM = int(os.environ.get("IS_PERM", "500"))

t0 = time.time()
out_dir = ROOT / "output"
out_dir.mkdir(exist_ok=True)
report = out_dir / "industry_study_report.txt"
tmp = out_dir / "industry_study_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


def rank_ic(x: pd.Series, y: pd.Series) -> float:
    df = pd.concat([x, y], axis=1).dropna()
    if len(df) < 30:
        return float("nan")
    return float(df.iloc[:, 0].corr(df.iloc[:, 1], method="spearman"))


rows, pooled = [], []
for name, meta in CHAINS.items():
    fut = fetch_futures_daily(meta["futures"], start=START, end=END)
    inv = fetch_inventory_99(meta["inv99"])
    ind = chain_indicators(fut, inv)
    idx_close = fetch_industry_index(meta["ths"], start=START, end=END)
    if ind.empty or idx_close.empty:
        say(f"!! {name} 数据不足（期货 {len(fut)} / 库存 {len(inv)} / 指数 {len(idx_close)}）")
        continue
    ret = idx_close.pct_change()
    # 前向收益：T+1 起 5 / 20 日
    fwd5 = idx_close.shift(-6) / idx_close.shift(-1) - 1
    fwd20 = idx_close.shift(-21) / idx_close.shift(-1) - 1
    df = ind.join(pd.DataFrame({"fwd5": fwd5, "fwd20": fwd20}), how="inner")
    if df.empty:
        say(f"!! {name} 对齐后为空")
        continue
    # 逐日打分（向量化：直接用列）
    levels = []
    for _, r in df.iterrows():
        levels.append(chain_score(r, sign=int(meta["sign"]))["level"])
    df["level"] = levels
    ic_mom5 = rank_ic(df["mom_20"], df["fwd5"])
    ic_mom20 = rank_ic(df["mom_20"], df["fwd20"])
    ic_inv5 = rank_ic(df["inv_pct"], df["fwd5"])
    ic_inv20 = rank_ic(df["inv_pct"], df["fwd20"])
    tight = df.loc[df["level"] == "tight", "fwd5"].dropna().to_numpy()
    glut = df.loc[df["level"] == "glut", "fwd5"].dropna().to_numpy()
    rows.append({
        "industry": name, "product": meta["product"], "n": len(df),
        "IC_mom20_fwd5": round(ic_mom5, 3), "IC_mom20_fwd20": round(ic_mom20, 3),
        "IC_invpct_fwd5": round(ic_inv5, 3), "IC_invpct_fwd20": round(ic_inv20, 3),
        "tight_mean_fwd5": round(float(tight.mean()), 4) if len(tight) else None,
        "glut_mean_fwd5": round(float(glut.mean()), 4) if len(glut) else None,
        "n_tight": len(tight), "n_glut": len(glut),
    })
    pooled.append(df.assign(industry=name))

lines = ["=" * 84,
         f"I1 产业景气验证  样本 {START}~{END}",
         "=" * 84]
lines.append("\n### A) 各链条：rank IC（特征 T 日 → 指数 T+1 起的前向收益）")
lines.append(pd.DataFrame(rows).to_string(index=False))

if pooled:
    all_df = pd.concat(pooled)
    lines.append("\n### B) 汇总（5 个链条混合）")
    for f in ("mom_20", "inv_pct"):
        for lab in ("fwd5", "fwd20"):
            ic = rank_ic(all_df[f], all_df[lab])
            lines.append(f"  IC({f} → {lab}) = {ic:+.3f}  (n={int(all_df[[f, lab]].dropna().shape[0])})")
    t_a = all_df.loc[all_df["level"] == "tight", "fwd5"].dropna().to_numpy()
    t_b = all_df.loc[all_df["level"] == "glut", "fwd5"].dropna().to_numpy()
    if len(t_a) > 2 and len(t_b) > 2:
        lines.append(
            f"\n  tight(紧俏) fwd5 = {t_a.mean():+.2%}（n={len(t_a)}，胜率 {(t_a > 0).mean():.1%}）")
        lines.append(
            f"  glut(过剩)  fwd5 = {t_b.mean():+.2%}（n={len(t_b)}，胜率 {(t_b > 0).mean():.1%}）")
        lines.append(
            f"  差 {t_a.mean() - t_b.mean():+.2%} | t={welch_t(t_a, t_b):.2f} "
            f"p={permutation_p(t_a, t_b, n_perm=PERM):.4f}")
    # 分档明细
    lines.append("\n  各档 fwd5 均值：")
    g = all_df.groupby("level")["fwd5"].agg(["mean", "count"])
    lines.append(g.round(4).to_string())

    # C) 每链的当前值（最新一日）
    lines.append("\n### C) 最新一日各链条读数（用于日报核对）")
    for name in all_df["industry"].unique():
        sub = all_df[all_df["industry"] == name]
        last = sub.iloc[-1]
        lines.append(f"  {name:8s} {str(sub.index[-1])[:10]} level={last['level']:8s} "
                     f"mom20={last['mom_20']:+.1%} inv_pct={last['inv_pct']:.0%}")

say(f"耗时 {time.time() - t0:.1f}s")
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("INDUSTRY_REPORT_READY", flush=True)
