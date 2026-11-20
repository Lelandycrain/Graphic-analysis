"""真实同花顺 883xxx 指数：周期与门槛检验。

输入：output/ths_hist.csv（main.py ths-download 产出）
输出：output/ths_hist_summary.txt
"""
import numpy as np
import pandas as pd

from src.factors.ths_proxy import ths_stage
from src.research.cycle_model import acf, sine_fit_r2, walkforward_ar

df = pd.read_csv("output/ths_hist.csv", parse_dates=["date"]).sort_values("date")
lines = [f"面板: {len(df)} 行 | {df['date'].min().date()} ~ {df['date'].max().date()}"]

for c in [c for c in df.columns if c != "date"]:
    sub = df.dropna(subset=[c])
    lines.append(f"  {c}: n={len(sub)}, {sub['date'].min().date()} ~ {sub['date'].max().date()}")

s = df["883992"].dropna()
lines.append(f"\n=== 883992 可交易打板溢价 ===")
lines.append(f"n={len(s)}, 均值={s.mean():.3f}%, 标准差={s.std():.3f}%")
lines.append("分位: " + ", ".join(f"P{int(q*100)}={s.quantile(q):.2f}" for q in (0.2, 0.4, 0.6, 0.8)))

# 五分位 -> 次日
y = df["883992"].shift(-1)
bins = pd.qcut(s.rank(method="first"), 5, labels=False)
tab = pd.DataFrame({"y": y.reindex(s.index), "g": bins}).dropna()
g = tab.groupby("g")["y"].agg(n="size", mean="mean", win=lambda v: (v > 0).mean())
lines.append("\n=== 五分位 → 次日 992（均值/胜率）===")
lines.append(g.round(3).to_string())

# 404 分界
d = df[["date", "883404", "883992"]].copy()
d["y"] = d["883992"].shift(-1)
d = d.dropna()
lines.append("\n=== 883404 分界线（真实数据）===")
for label, mask in [("404>0", d["883404"] > 0), ("404<0", d["883404"] < 0)]:
    sub = d[mask]
    lines.append(f"  {label}: n={len(sub)}, 次日992={sub['y'].mean():+.3f}%, "
                 f"胜率={(sub['y'] > 0).mean():.3f}")

# 门槛口径的阶段表（阈值来自复刻，检查是否适用）
lines.append("\n=== 固定阈值阶段（ths_stage）→ 次日 992 ===")
st = s.map(ths_stage)
tmp = pd.DataFrame({"stage": st, "y": y.reindex(s.index)}).dropna()
lines.append(tmp.groupby("stage")["y"].agg(n="size", mean="mean",
                                           win=lambda v: (v > 0).mean()).round(3).to_string())

# 周期与可预测性（真实 992）
lines.append("\n=== 周期/可预测性（真实 992）===")
lines.append("ACF(1..5): " + ", ".join(
    f"{np.corrcoef((s - s.mean())[:-k], (s - s.mean())[k:])[0,1]:+.3f}" for k in range(1, 6)))
sine = sine_fit_r2(s)
lines.append(f"最佳单正弦: 周期={sine['period_days']} 天, R2={sine['r2']:.2%}")
ar = walkforward_ar(s, p=1, min_train=120)
lines.append(f"AR(1) OOS: R2={ar['r2_ar']:+.4f} vs 均值基线 {ar['r2_mean']:+.4f}, φ={ar['phi']}")

# 派生口径 + 真实阈值
def _diff(a: str, b: str) -> pd.Series:
    if a not in df.columns or b not in df.columns:
        return pd.Series(dtype=float)
    v = pd.to_numeric(df[a], errors="coerce") - pd.to_numeric(df[b], errors="coerce")
    v = v.replace([np.inf, -np.inf], np.nan).dropna()
    v = v[v.abs() < 30]
    return v

lines.append("\n=== 派生口径（真实数据）===")
d_odds = _diff("883992", "883987")
d_yizi = _diff("883986", "883992")
d_height = _diff("883988", "883992")
for name, v in (("打板赔率 992−987", d_odds), ("一字/幸存偏差 986−992", d_yizi),
                ("高度有效性 988−992", d_height)):
    if len(v):
        lines.append(f"{name}: 均值={v.mean():+.3f}pp, "
                     + ", ".join(f"P{int(q*100)}={v.quantile(q):+.2f}" for q in (0.2, 0.6, 0.8)))

lines.append("\n=== 建议阈值（真实分位，替换复刻口径）===")
lines.append("883992 阶段: " + ", ".join(f"P{int(q*100)}={s.quantile(q):+.2f}" for q in (0.2, 0.4, 0.6, 0.8)))
for name, v in (("赔率", d_odds), ("一字", d_yizi)):
    if len(v):
        lines.append(f"{name}: P20={v.quantile(0.2):+.2f}, P80={v.quantile(0.8):+.2f}")
x404 = pd.to_numeric(df.get("883404"), errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
if len(x404):
    lines.append("883404: " + ", ".join(f"P{int(q*100)}={x404.quantile(q):+.2f}" for q in (0.2, 0.8)))

# 与复刻序列的一致性
try:
    rep = pd.read_csv("output/ths_proxy_series.csv", parse_dates=["date"])
    m = df[["date", "883992"]].merge(rep[["date", "S992_non_yizi"]], on="date").dropna()
    lines.append(f"\n与复刻序列一致性: n={len(m)}, "
                 f"spearman={m['883992'].corr(m['S992_non_yizi'], method='spearman'):+.3f}, "
                 f"pearson={m['883992'].corr(m['S992_non_yizi']):+.3f}")
except Exception as e:  # noqa: BLE001
    lines.append(f"复刻对比失败: {e}")

open("output/ths_hist_summary.txt", "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("\n".join(lines))
