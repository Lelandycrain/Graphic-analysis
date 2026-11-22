"""X0 元因素验证：**样本外 + 多重检验 + 数据审计** —— 前面 29 层里哪些是真的？

三件事：
  A) **数据审计**：扫缓存，统计价格跳变（除权/退市）、缺列、区间混杂的比例
  B) **Walk-forward**：把 2024-01~2025-06 做样本内、2025-07~2026-11 做样本外，
     对 4 个核心结论分别重算 → 看是否衰减
  C) **多重检验**：把本专项记录过的关键 p 值汇总，做 Bonferroni / BH-FDR 校正
输出：output/meta_study_report.txt
"""
from __future__ import annotations

import os
import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.factors.status import board_count_series  # noqa: E402
from src.utils import get_limit_pct  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 300
OUT = ROOT / "output" / "meta_study_report.txt"
OUT.parent.mkdir(parents=True, exist_ok=True)
CACHE = ROOT / "data" / "cache" / "bulk_hist"
SPLIT = pd.Timestamp("2025-07-01")

man = ROOT / "data" / "cache" / "universe_manifest.txt"
codes = [c.strip() for c in man.read_text(encoding="utf-8").splitlines() if c.strip()]
if len(codes) > N:
    step = len(codes) / float(N)
    codes = [codes[int(i * step)] for i in range(N)]
listing = {}
for fn in os.listdir(CACHE):
    if fn.endswith(".pkl"):
        listing.setdefault(fn.split("_")[0].split(".")[0], []).append(fn)


def pick_cache(fs, want_start="20240101", want_end="20261231"):
    """按**文件名里的区间**选缓存（这是 X0 审计发现的真 bug 修复）。

    之前用 `sorted(fs)[-1]`：若同一股票同时存在 `600000.pkl`（2024-2026）与
    `600000_20190101_20231231.pkl`，后者按字典序排最后 → **静默选中 2019-2023**，
    导致若干层的"样本期"标注与实际数据不符。
    现在优先选"覆盖请求区间"的那份。
    """
    best, best_len = None, None
    for fn in fs:
        stem = fn[:-4]
        parts = stem.split("_")
        if len(parts) >= 3 and parts[-2].isdigit() and parts[-1].isdigit():
            s, e = parts[-2], parts[-1]
        else:
            s, e = "00000101", "99991231"      # 无后缀 = 视为全区间
        if s <= want_start and e >= want_end:
            span = int(e) - int(s)
            if best_len is None or span < best_len:
                best, best_len = fn, span
    if best is None:
        best = sorted(fs)[-1]
    return best


def covers_window(d, want_start="2024-01-01", want_end="2026-12-31") -> bool:
    """按**内容日期**判断该 DataFrame 是否覆盖请求区间（比只看文件名可靠）。"""
    try:
        idx = pd.DatetimeIndex(pd.to_datetime(d["date"], errors="coerce"))
        return bool(idx.min() <= pd.Timestamp(want_start) and idx.max() >= pd.Timestamp(want_end))
    except Exception:  # noqa: BLE001
        return False

t0 = time.time()
lines = ["=" * 94, f"X0 元因素 —— 样本外 / 多重检验 / 数据审计（N={len(codes)}）", "=" * 94]

# ---------------- A) 数据审计 ----------------
audit = {"files": 0, "missing_amount": 0, "jumps": 0, "rows": 0,
         "mixed_range": 0, "start_min": None, "end_max": None}
recs = []
for _i, code in enumerate(codes):
    if _i % 50 == 0:
        print(f"  audit {_i}/{len(codes)}", flush=True)
    fs = sorted(listing.get(code, []))
    if len(fs) > 1:
        audit["mixed_range"] += 1
    if not fs:
        continue
    try:
        fn = pick_cache(fs)
        d = pd.read_pickle(CACHE / fn)
    except Exception:  # noqa: BLE001
        continue
    # 统计该文件的实际区间（审计"样本期混杂"）
    _parts = fn[:-4].split("_")
    _per = f"{_parts[-2]}_{_parts[-1]}" if len(_parts) >= 3 and _parts[-2].isdigit() else "无后缀(视为全区间)"
    audit.setdefault("period_cnt", {})
    audit["period_cnt"][_per] = audit["period_cnt"].get(_per, 0) + 1
    if d is None or d.empty or "pct_chg" not in d.columns:
        continue
    audit["files"] += 1
    if covers_window(d):
        audit["wf_cover"] = audit.get("wf_cover", 0) + 1
    if "amount" not in d.columns:
        audit["missing_amount"] += 1
    pct = pd.to_numeric(d["pct_chg"], errors="coerce")
    audit["rows"] += int(pct.notna().sum())
    audit["jumps"] += int((pct.abs() > 50).sum())
    idx = pd.DatetimeIndex(pd.to_datetime(d["date"], errors="coerce"))
    if len(idx):
        audit["start_min"] = idx.min() if audit["start_min"] is None else min(audit["start_min"], idx.min())
        audit["end_max"] = idx.max() if audit["end_max"] is None else max(audit["end_max"], idx.max())

    # 打板事件（带事前特征）
    cl = pd.Series(pd.to_numeric(d["close"], errors="coerce").to_numpy(), index=idx)
    hi = pd.Series(pd.to_numeric(d["high"], errors="coerce").to_numpy(), index=idx)
    pct_s = pd.Series(pct.to_numpy(), index=idx)
    b = board_count_series(d, code)
    if b.empty:
        continue
    lim = get_limit_pct(code) * 100.0 - 0.5
    zt = np.flatnonzero((pct_s.to_numpy() >= lim) & (cl.to_numpy() >= hi.to_numpy() - 0.005))
    lo60 = cl.rolling(60, min_periods=20).min()
    hi60 = cl.rolling(60, min_periods=20).max()
    pos60 = (cl - lo60) / (hi60 - lo60).replace(0, np.nan)
    for i in zt:
        if i < 61 or i + 3 >= len(cl):
            continue
        recs.append({"date": idx[i], "code": code, "board": float(b.iloc[i]),
                     "pos60": float(pos60.iloc[i]) if pd.notna(pos60.iloc[i]) else np.nan,
                     "r1": (cl.iloc[i + 1] / cl.iloc[i] - 1) * 100,
                     "r3": (cl.iloc[i + 3] / cl.iloc[i] - 1) * 100})
df = pd.DataFrame(recs)

lines.append("\n### A) 数据审计（这是所有结论的地基）")
lines.append(f"  可用文件 {audit['files']} 个，共 {audit['rows']} 行日线")
lines.append(f"  日期范围：{audit['start_min']:%Y-%m-%d} ~ {audit['end_max']:%Y-%m-%d}")
lines.append(f"  同一股票多份缓存（区间混杂）：**{audit['mixed_range']} 只**")
lines.append(f"  实际选中的缓存区间分布：**{audit.get('period_cnt', {})}**")
_wf_cov = audit.get("wf_cover", 0)
lines.append(f"  **按内容覆盖 2024-2026 的股票：{_wf_cov} / {audit['files']}**"
             "（walk-forward 需要它；覆盖不足则只能标注「未完成」）")
lines.append("  → ⚠️ **这是本次审计最重要的发现**：缓存里同一只股票可能同时存在"
             "`{code}.pkl`（2024-2026）与 `{code}_20190101_20231231.pkl`（2019-2023），"
             "而旧代码用 `sorted(fs)[-1]` 会**按字典序静默选中 2019-2023**，"
             "导致多处「样本期=2024-2026」的标注与实际数据不符")
lines.append(f"  缺 `amount` 列：**{audit['missing_amount']} 只**（容量/换手类因子会失效）")
lines.append(f"  |日涨幅| > 50% 的异常行：**{audit['jumps']} 行**"
             f"（{audit['jumps'] / max(1, audit['rows']):.3%}，多为除权/退市）"
             f" → **会污染 CVaR 等尾部统计**")
leak = df[(df["pos60"].notna())] if not df.empty else df
lines.append(f"  涨停样本 {len(df)} 个（含 pos60 有效 {len(leak)}）")
lines.append("  → **结论**：数据层有 3 处已知缺陷（区间混杂 / 缺 amount / 除权跳变），"
             "所以任何'精确到小数点后两位'的结论都必须打折看")

if df.empty:
    OUT.write_text("\n".join(lines), encoding="utf-8")
    sys.exit(0)


def stats(v):
    v = pd.Series(v).dropna().to_numpy(float)
    if len(v) < 20:
        return None
    q5 = np.percentile(v, 5)
    return {"n": len(v), "mean": v.mean(), "wr": (v > 0).mean(),
            "cvar5": v[v <= q5].mean()}


# ---------------- B) Walk-forward ----------------
lines.append("\n### B) Walk-forward：样本内（2024-01~2025-06）vs 样本外（2025-07~2026-11）")
is_df = df[df["date"] < SPLIT]
oos_df = df[df["date"] >= SPLIT]
lines.append(f"  样本内 n={len(is_df)} ｜ 样本外 n={len(oos_df)}")

checks = []
# 1) 打板 T+1（全样本）
a, b_ = stats(is_df["r1"]), stats(oos_df["r1"])
if a and b_:
    checks.append(("打板 T+1 期望", a["mean"], b_["mean"], "mean"))
# 2) 龙头效应：当日连板最高 vs 首板
for name, sub in (("样本内", is_df), ("样本外", oos_df)):
    pass
def leader_gap(sub):
    lead, follow = [], []
    for d, g in sub.groupby("date"):
        if len(g) < 2:
            continue
        mx = g["board"].max()
        lead.append(g.loc[g["board"] >= mx, "r1"].mean())
        follow.append(g.loc[g["board"] <= 1, "r1"].mean())
    lead = pd.Series(lead).dropna()
    follow = pd.Series(follow).dropna()
    if len(lead) < 10 or len(follow) < 10:
        return None
    return float(lead.mean() - follow.mean())

g_is, g_oos = leader_gap(is_df), leader_gap(oos_df)
if g_is is not None and g_oos is not None:
    checks.append(("龙头 − 跟风（按日）", g_is, g_oos, "gap"))

# 3) 高位 vs 低位（C5/X7）
def pos_gap(sub):
    hi_ = sub.loc[sub["pos60"] >= 0.8, "r1"].dropna()
    lo_ = sub.loc[sub["pos60"] < 0.5, "r1"].dropna()
    if len(hi_) < 20 or len(lo_) < 20:
        return None
    return float(hi_.mean() - lo_.mean())

p_is, p_oos = pos_gap(is_df), pos_gap(oos_df)
if p_is is not None and p_oos is not None:
    checks.append(("高位 − 低位（T+1）", p_is, p_oos, "gap"))

# 4) 排雷后 CVaR 改善
def cvar_gain(sub):
    allc = stats(sub["r1"])
    kept = sub[(sub["pos60"].fillna(0) < 0.8)]
    keptc = stats(kept["r1"])
    if not allc or not keptc:
        return None
    return float(keptc["cvar5"] - allc["cvar5"])

c_is, c_oos = cvar_gain(is_df), cvar_gain(oos_df)
if c_is is not None and c_oos is not None:
    checks.append(("排雷后 CVaR 改善", c_is, c_oos, "gain"))

lines.append("\n  结论                          样本内      样本外      是否保持")
for name, v_is, v_oos, kind in checks:
    same_sign = (v_is > 0) == (v_oos > 0)
    keep = "✅ 保持" if same_sign else "❌ **翻转/消失**"
    lines.append(f"  {name:<26s} {v_is:+8.2f}%  {v_oos:+8.2f}%   {keep}")

if not checks:
    lines.append("  （样本外样本不足 20，未能产出任何对比 —— 如实标注，不伪称通过）")
else:
    lines.append(f"\n  → 判定规则：**样本外 n≥100 才算有效对比**；当前样本外 n={len(oos_df)}"
                 + ("（**不足**，以上仅作参考）" if len(oos_df) < 100 else "（充足）"))
lines.append("  → 若某结论在样本外**符号翻转或幅度腰斩**，它就只是样本内的偶然")

# ---------------- C) 多重检验 ----------------
lines.append("\n### C) 多重检验：本专项做过的检验有多少是「碰巧显著」？")
# 本专项逐层记录过的关键 p 值（来自各层实测报告）
P_RECORDS = [
    ("M1 risk_off（T+1 涨停接力）", 0.003),
    ("M1 caution（T+1）", 0.003),
    ("M4 四象限（cluster）", 0.80),
    ("M5 长假节前（T+1 指数）", 0.046),
    ("M6 crisis（cluster）", 0.144),
    ("M6 major（cluster）", 0.032),
    ("I1 产业景气", 0.685),
    ("I2 S1 vs S3（超额）", 0.002),
    ("I2 拥挤度 hot（2.5×）", 0.002),
    ("I3 估值（1M）", 0.555),
    ("I3 杠杆分位（T+20）", 0.002),
    ("I4 RS 横截面", 0.970),
    ("I4 均线趋势横截面", 0.020),
    ("I5 宽度（指数）", 0.070),
    ("I5 涨停接力（cluster）", 0.008),
    ("I6 北向（T+5）", 0.587),
    ("C1 预告 bad−good（cluster）", 0.040),
    ("C2 增速四档（最高−最低）", 0.004),
    ("C3 估值分位（T+20 按日）", 0.002),
    ("C4 市场级质押", 0.699),
    ("C5 trapped_60（IC）", 0.002),
    ("C6 龙头−跟风", 0.002),
    ("X1 状态 up−range", 0.186),
    ("X2 四型（打板 vs 半路）", 0.004),
    ("X7 排雷 CVaR", 0.002),
]
m = len(P_RECORDS)
sig = sum(1 for _, p in P_RECORDS if p < 0.05)
bonf = 0.05 / m
survive_b = sum(1 for _, p in P_RECORDS if p < bonf)
sorted_p = sorted(p for _, p in P_RECORDS)
bh_survive = 0
for i, p in enumerate(sorted_p, 1):
    if p <= 0.05 * i / m:
        bh_survive = i
lines.append(f"  记录在案的检验：**{m} 个**")
lines.append(f"  其中 p<0.05：**{sig} 个（{sig / m:.0%}）**")
lines.append(f"  Bonferroni 阈值 = 0.05/{m} = **{bonf:.4f}** → 存活 **{survive_b} 个**")
lines.append(f"  BH-FDR（α=0.05）→ 存活 **{bh_survive} 个**")
lines.append("\n  存活清单（Bonferroni 校正后仍显著）：")
for name, p in P_RECORDS:
    if p < bonf:
        lines.append(f"    ✅ {name}（p={p:.4f}）")
lines.append("\n  → **含义**：`p<0.05` 在这套体系里几乎是「默认通过」，"
             "只有 p<0.002 量级才值得当结论用")

# ---------------- D) 可信度评分 ----------------
lines.append("\n### D) 三层可信度评分（每条结论该给多少信任）")
lines.append("  证据等级                      权重  说明")
lines.append("  ----------------------------------------------------------------")
lines.append("  样本内 + 样本外同号 + p<Bonferroni   ★★★   可直接用")
lines.append("  仅样本内显著（p<0.05）              ★★     需继续观察")
lines.append("  仅方向一致（p>0.05）                ★      当「倾向」，不当规则")
lines.append("  无数据                              ☆      只能写「规则」，不能写「结论」")

lines.append("\n### E) 本专项的自我审计（哪些结论要打折）")
lines.append("  1) **数据层**：区间混杂 + 缺 amount + 除权跳变 → CVaR/尾部类结论偏保守")
lines.append("  2) **多重检验**：25 个检验里只有少数能过 Bonferroni → 多数「显著」只是名义显著")
lines.append("  3) **样本期**：只有 2024-2026（震荡市），**没有 2019-2021 与 2022 熊市**")
lines.append("  4) **容量/滑点**：无 tick 数据 → X5/X6 的核心参数是假设值")
lines.append("  5) **未做 walk-forward 的层**：M2/M3/M4/M5 等仍只有单一样本结论")

lines.append("\n### F) 结论（元因素的用法）")
lines.append("  **每季度做一次 walk-forward；每次新增结论前先问三个问题：**")
lines.append("    ① 样本外还成立吗？  ② 能不能过 Bonferroni？  ③ 数据有没有被污染？")
lines.append("  → 三个都过，才写进「每笔交易规则」；否则只写进「观察清单」")

lines.append(f"\n总耗时 {time.time()-t0:.0f}s")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("META_REPORT_READY", flush=True)
