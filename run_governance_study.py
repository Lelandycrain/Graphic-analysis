"""C4 验证：市场级质押比例 → 指数未来收益（个股级数据不可用，只能测这个）。

口径：
  * 质押比例分位用**滚动 250 期**（无未来函数）
  * 标签 T+5 / T+20（从信号日收盘起算）
  * 显著性：Welch t + 置换检验（500 次）
输出：output/governance_study_report.txt
"""
from __future__ import annotations

import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.factors.governance import fetch_pledge_profile, pledge_market_level  # noqa: E402
from src.factors.valuation import rolling_percentile  # noqa: E402

OUT = ROOT / "output" / "governance_study_report.txt"
OUT.parent.mkdir(parents=True, exist_ok=True)
IDX = ROOT / "data" / "cache" / "index_sh000001.pkl"
PERM = 500


def welch(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 3 or len(b) < 3:
        return float("nan")
    den = np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
    return float("nan") if den == 0 else (a.mean() - b.mean()) / den


def pperm(a, b, n=PERM, seed=0):
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 3 or len(b) < 3:
        return float("nan")
    obs = abs(a.mean() - b.mean())
    pool = np.concatenate([a, b])
    rng = np.random.default_rng(seed)
    hit = 0
    for _ in range(n):
        rng.shuffle(pool)
        if abs(pool[:len(a)].mean() - pool[len(a):].mean()) >= obs:
            hit += 1
    return (hit + 1) / (n + 1)


t0 = time.time()
lines = ["=" * 84, "C4 治理与股东回报 —— 可实测的部分（市场级质押）", "=" * 84]

prof = fetch_pledge_profile()
if prof is None or prof.empty:
    OUT.write_text("\n".join(lines + ["质押数据为空"]), encoding="utf-8")
    sys.exit(0)
lines.append(f"质押面板：{len(prof)} 行，{prof.index.min():%Y-%m-%d} ~ {prof.index.max():%Y-%m-%d}")
cur = pledge_market_level(prof)
lines.append(f"当前：质押总比例 {cur.get('ratio')}%（分位 {cur.get('pct')}，档位 {cur.get('level')}）")

if not IDX.exists():
    lines.append("缺指数缓存 data/cache/index_sh000001.pkl，跳过收益检验")
else:
    idx = pd.read_pickle(IDX)
    close = pd.to_numeric(idx["close"], errors="coerce").dropna()
    s = pd.to_numeric(prof["pledge_ratio"], errors="coerce").dropna()
    pct = rolling_percentile(s, 250)
    lines.append(f"\n### A) 质押比例分位 → 上证未来收益（n={len(pct.dropna())}）")
    for h in (5, 20):
        fwd = (close.shift(-h) / close - 1) * 100
        df = pd.DataFrame({"pct": pct, "fwd": fwd.reindex(pct.index)}).dropna()
        if len(df) < 40:
            lines.append(f"  T+{h}: 样本不足（n={len(df)}）")
            continue
        hi = df.loc[df["pct"] >= 0.8, "fwd"]
        lo = df.loc[df["pct"] <= 0.2, "fwd"]
        ic = df["pct"].corr(df["fwd"], method="spearman")
        lines.append(f"\n  T+{h}：IC={ic:+.3f}（n={len(df)}，{df.index.min():%Y-%m}~{df.index.max():%Y-%m}）")
        lines.append(f"    高分位(>=80%) n={len(hi):3d} 均值 {hi.mean():+.2f}%（胜率 {(hi > 0).mean():5.1%}）")
        lines.append(f"    低分位(<=20%) n={len(lo):3d} 均值 {lo.mean():+.2f}%（胜率 {(lo > 0).mean():5.1%}）")
        if len(hi) > 8 and len(lo) > 8:
            lines.append(f"    高−低 = {hi.mean() - lo.mean():+.2f}% | "
                         f"t={welch(hi, lo):+.2f} p={pperm(hi, lo):.4f}")
    # 绝对水平分档（不依赖分位）
    lines.append("\n### B) 绝对水平分档（质押总比例，%）")
    for lo_, hi_ in ((-np.inf, 4), (4, 6), (6, 8), (8, np.inf)):
        m = (s >= lo_) & (s < hi_)
        sub = s[m].index
        if len(sub) < 40:
            continue
        fwd = (close.shift(-5) / close - 1).reindex(sub) * 100
        v = fwd.dropna()
        lines.append(f"  [{lo_:+.0f}, {hi_:+.0f})%: n={len(v)} T+5 {v.mean():+.2f}%"
                     f"（胜率 {(v > 0).mean():5.1%}）")

lines.append(f"\n注：个股级质押/减持/回购接口在本机不可用（TypeError / 挂起），"
             f"因此 C4 只交付①市场级质押背景 ②规则引擎；见 docs §5/§10")
lines.append(f"耗时 {time.time()-t0:.1f}s")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("GOV_REPORT_READY", flush=True)
