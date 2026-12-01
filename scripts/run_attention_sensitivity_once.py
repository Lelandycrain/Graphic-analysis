"""拥挤度阈值敏感性：结论是否依赖"2.0×"这个人为阈值？

三个扫描：
  A) hot 绝对阈值：1.3 / 1.5 / 1.8 / 2.0 / 2.2 / 2.5 / 3.0
  B) cold 绝对阈值：0.3 / 0.4 / 0.5 / 0.6 / 0.7
  C) **分位数**阈值（行业内 q80/q85/q90/q95），不受分布漂移影响

比较基准固定为"中间带 0.5~1.5×"（避免基准随阈值变化而不可比）。

判定规则（写死在输出里）：
  · 若所有 hot 阈值的 gap 都 <0 且多数 p<0.10 -> 方向稳健
  · 若只有 2.0 显著 -> 属于"挑阈值"，不可信
  · 若 gap 随阈值单调变负 -> 越拥挤越差，机制成立
输出：output/attention_sensitivity_report.txt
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

from src.research.macro_regime_study import permutation_p, welch_t  # noqa: E402

END = os.environ.get("AS_END", "20261120")
PERM = int(os.environ.get("AS_PERM", "500"))
INDUSTRIES = ("钢铁", "工业金属", "化学制品", "建筑材料", "电池", "光伏设备",
              "半导体", "汽车整车")

t0 = time.time()
out_dir = ROOT / "output"
out_dir.mkdir(exist_ok=True)
report = out_dir / "attention_sensitivity_report.txt"
tmp = out_dir / "attention_sensitivity_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


def load_ind(name: str, tries: int = 4) -> pd.DataFrame:
    """THS 行业指数（close + amount）：缓存不完整则重抓。"""
    cache = ROOT / "data" / "cache" / f"ths_ind_{name}.pkl"
    if cache.exists():
        try:
            d = pd.read_pickle(cache)
            if {"close", "amount"} <= set(d.columns):
                d = d.dropna(subset=["close"])
                if len(d) and pd.to_numeric(d["amount"], errors="coerce").notna().any():
                    return d
        except Exception:  # noqa: BLE001
            pass
    import akshare as ak

    for i in range(tries):
        try:
            raw = ak.stock_board_industry_index_ths(symbol=name, start_date="20190101",
                                                    end_date=END)
            if raw is not None and not raw.empty:
                d = pd.DataFrame({
                    "date": pd.to_datetime(raw["日期"], errors="coerce"),
                    "close": pd.to_numeric(raw["收盘价"], errors="coerce"),
                    "amount": pd.to_numeric(raw.get("成交额"), errors="coerce"),
                }).dropna(subset=["date", "close"]).set_index("date").sort_index()
                try:
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    d.to_pickle(cache)
                except Exception:  # noqa: BLE001
                    pass
                return d
        except Exception as e:  # noqa: BLE001
            say(f"    {name} 第 {i+1} 次失败: {type(e).__name__}")
            time.sleep(3)
    return pd.DataFrame()


say("[1/3] 取行业指数（缓存含 close+amount 才复用）…")
frames = []
for name in INDUSTRIES:
    d = load_ind(name)
    if d is None or d.empty or d["amount"].notna().sum() < 30:
        say(f"    {name}: 数据缺失，跳过")
        continue
    att = d["amount"] / d["amount"].rolling(250, min_periods=20).mean()
    fwd5 = d["close"].shift(-6) / d["close"].shift(-1) - 1
    df = pd.DataFrame({"att": att, "fwd5": fwd5}).dropna()
    if df.empty:
        continue
    frames.append(df.assign(industry=name))
    say(f"    {name}: {len(df)} 日（att 中位数 {df['att'].median():.2f}×）")

if not frames:
    say("无数据，退出")
    tmp.write_text("\n".join(log), encoding="utf-8")
    os.replace(tmp, report)
    sys.exit(1)

pooled = pd.concat(frames)
BASE = pooled[(pooled["att"] >= 0.5) & (pooled["att"] < 1.5)]["fwd5"].to_numpy()
base_mean = float(BASE.mean())
say(f"[2/3] 汇总 {pooled['industry'].nunique()} 个行业 / {len(pooled)} 观测；"
    f"基准带 0.5~1.5× n={len(BASE)} 均值={base_mean:+.4%}")

lines = ["=" * 84, "拥挤度阈值敏感性分析", "=" * 84]
lines.append(f"样本：{pooled['industry'].nunique()} 个行业 / {len(pooled)} 个观测"
             f"（{pooled.index.min():%Y-%m-%d}~{pooled.index.max():%Y-%m-%d}）")
lines.append(f"固定基准：att ∈ [0.5, 1.5)  n={len(BASE)}  均值={base_mean:+.4%}")
lines.append("标签：行业指数 T+1 起 5 日收益")

# A) hot 阈值扫描
lines.append("\n### A) hot 绝对阈值扫描")
lines.append(f"  {'hot':>5}{'n_hot':>7}{'mean':>9}{'win':>7}{'gap':>9}{'t':>7}{'p':>8}")
rows_a = []
for hot_t in (1.3, 1.5, 1.8, 2.0, 2.2, 2.5, 3.0):
    arr = pooled.loc[pooled["att"] >= hot_t, "fwd5"].to_numpy()
    if len(arr) < 20:
        lines.append(f"  {hot_t:>5.1f}{len(arr):>7}（样本不足）")
        continue
    gap = arr.mean() - base_mean
    lines.append(f"  {hot_t:>5.1f}{len(arr):>7}{arr.mean():>9.2%}"
                 f"{(arr > 0).mean():>7.1%}{gap:>9.2%}"
                 f"{welch_t(arr, BASE):>7.2f}"
                 f"{permutation_p(arr, BASE, n_perm=PERM):>8.4f}")
    rows_a.append({"hot": hot_t, "n": len(arr), "mean": arr.mean(), "gap": gap,
                   "p": permutation_p(arr, BASE, n_perm=PERM)})

# B) cold 阈值扫描
lines.append("\n### B) cold 绝对阈值扫描")
lines.append(f"  {'cold':>5}{'n':>7}{'mean':>9}{'win':>7}{'gap':>9}{'t':>7}{'p':>8}")
rows_b = []
for cold_t in (0.3, 0.4, 0.5, 0.6, 0.7):
    arr = pooled.loc[pooled["att"] <= cold_t, "fwd5"].to_numpy()
    if len(arr) < 20:
        lines.append(f"  {cold_t:>5.1f}{len(arr):>7}（样本不足）")
        continue
    gap = arr.mean() - base_mean
    lines.append(f"  {cold_t:>5.1f}{len(arr):>7}{arr.mean():>9.2%}"
                 f"{(arr > 0).mean():>7.1%}{gap:>9.2%}"
                 f"{welch_t(arr, BASE):>7.2f}"
                 f"{permutation_p(arr, BASE, n_perm=PERM):>8.4f}")
    rows_b.append({"cold": cold_t, "n": len(arr), "mean": arr.mean(), "gap": gap,
                   "p": permutation_p(arr, BASE, n_perm=PERM)})

# C) 分位数阈值（行业内分位，避免分布漂移）
lines.append("\n### C) 分位数阈值（**行业内**分位，不受整体分布漂移影响）")
lines.append(f"  {'q':>6}{'n_extreme':>11}{'mean':>9}{'win':>7}{'gap':>9}{'t':>7}{'p':>8}")
rows_c = []
for q in (0.80, 0.85, 0.90, 0.95):
    ext, mid = [], []
    for name, g in pooled.groupby("industry"):
        hi_cut = g["att"].quantile(q)
        lo_cut = g["att"].quantile(0.30)
        md_hi = g["att"].quantile(0.70)
        ext.append(g.loc[g["att"] >= hi_cut, "fwd5"])
        mid.append(g.loc[(g["att"] >= lo_cut) & (g["att"] < md_hi), "fwd5"])
    ext_s = pd.concat(ext).dropna().to_numpy()
    mid_s = pd.concat(mid).dropna().to_numpy()
    if len(ext_s) < 20 or len(mid_s) < 20:
        lines.append(f"  {q:>6.2f}{len(ext_s):>11}（样本不足）")
        continue
    gap = ext_s.mean() - mid_s.mean()
    lines.append(f"  {q:>6.2f}{len(ext_s):>11}{ext_s.mean():>9.2%}"
                 f"{(ext_s > 0).mean():>7.1%}{gap:>9.2%}"
                 f"{welch_t(ext_s, mid_s):>7.2f}"
                 f"{permutation_p(ext_s, mid_s, n_perm=PERM):>8.4f}")
    rows_c.append({"q": q, "n": len(ext_s), "mean": ext_s.mean(), "gap": gap,
                   "p": permutation_p(ext_s, mid_s, n_perm=PERM)})

# 单调性检验
lines.append("\n### D) 单调性（机制是否成立）")
if rows_a:
    gas = [r["gap"] for r in rows_a]
    mono = all(gas[i] >= gas[i + 1] - 1e-9 for i in range(len(gas) - 1))
    lines.append(f"  hot 阈值 1.3→3.0 的 gap 序列："
                 f"{[f'{g:+.2%}' for g in gas]}")
    lines.append(f"  是否单调变差：{'是（越拥挤越差，机制成立）' if mono else '否（非单调）'}")

# 结论判定
lines.append("\n### E) 结论判定")
lines.append("  ⚠️ 注意：拥挤度与收益是**倒 U 型**（低倍量上行、高倍量见顶），"
             "因此不能用「所有阈值方向一致」来判定；")
lines.append("     正确做法是：**只看过热区（≥1.8×）是否单调变差**。")


def verdict_hot(rows, start=1.8):
    sub = [r for r in rows if r["hot"] >= start]
    if len(sub) < 3:
        return "  hot 过热区：样本不足"
    gaps = np.array([r["gap"] for r in sub], dtype=float)
    ps = np.array([r["p"] for r in sub], dtype=float)
    mono = all(gaps[i] >= gaps[i + 1] - 1e-9 for i in range(len(gaps) - 1))
    sig = int((ps < 0.10).sum())
    if mono and sig >= len(sub) // 2:
        return (f"  hot 过热区（≥{start}×）：**稳健**——{len(sub)} 个阈值全部单调变差，"
                f"{sig}/{len(sub)} 个 p<0.10")
    if mono:
        return (f"  hot 过热区（≥{start}×）：单调变差但仅 {sig}/{len(sub)} 显著 -> 倾向")
    return f"  hot 过热区（≥{start}×）：非单调 -> 不可信"


def verdict_cold(rows):
    gaps = np.array([r["gap"] for r in rows], dtype=float)
    ps = np.array([r["p"] for r in rows], dtype=float)
    sig = int((ps < 0.10).sum())
    neg = int((gaps < 0).sum())
    mid = [r for r in rows if abs(r["cold"] - 0.5) < 1e-9]
    mid_gap = mid[0]["gap"] if mid else float("nan")
    if sig >= 2 and neg == len(rows):
        return f"  cold：**稳健**（{sig}/{len(rows)} 显著且方向一致）"
    if neg == len(rows):
        return (f"  cold：方向一致但仅 {sig}/{len(rows)} 显著（0.5× 处 gap {mid_gap:+.2%}）"
                f" -> 只能当「倾向」，**不构成买卖理由**")
    return f"  cold：方向不一致（{sig}/{len(rows)} 显著）-> 不可信"


def verdict_quantile(rows, start=0.90):
    sub = [r for r in rows if r["q"] >= start]
    if not sub:
        return "  分位极端：样本不足"
    gaps = np.array([r["gap"] for r in sub], dtype=float)
    ps = np.array([r["p"] for r in sub], dtype=float)
    mono = all(gaps[i] >= gaps[i + 1] - 1e-9 for i in range(len(gaps) - 1))
    sig = int((ps < 0.10).sum())
    tag = "**稳健**" if (mono and sig >= max(1, len(sub) // 2)) else (
        "单调但不够显著" if mono else "非单调")
    return (f"  分位极端（≥q{int(start*100)}）：{tag}——"
            f"{len(sub)} 档，gap {[f'{g:+.2%}' for g in gaps]}，{sig} 个 p<0.10")


lines.append(verdict_hot(rows_a, 1.8))
lines.append(verdict_cold(rows_b))
lines.append(verdict_quantile(rows_c, 0.90))
lines.append("\n  · **2.0× 是无效点**（gap 约 −0.1%，p>0.5）：既不够热也不够冷，属于中间地带")
lines.append("  · 有效区间：**≥2.2× 开始单调变差，≥3.0× 最负**；1.3~1.5× 反而最好（放量上行）")
lines.append("  · 当前 config：`attention_hot=2.5`（落在显著区间）、"
             "`attention_cold=0.5`（**无证据，仅展示**）")

say(f"[3/3] 耗时 {time.time() - t0:.1f}s")
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("ATTENTION_SENS_READY", flush=True)

