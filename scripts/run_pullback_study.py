"""G4 / 13.2 验证：**缩量回踩**的期望 + **6 因子强势分**的方向体检。

问题：
  A) `vol_pullback`（缩量回踩不破）的 T+1 / T+3 / T+5 期望，与全样本基准比谁更好
  B) 13.2 的强势分（A1~A6 六因子版，A7~A11 无历史数据）在 1~5 日尺度上
     **是正向还是反向**——这是文档 13.2.1 反复提醒的坑（A1/A2/A5/A6 曾全部负 IC）

口径：
  * 标记/分数来自 `entry_signals.vol_pullback_flags` 与 `strong_score.score_series`
  * 收益从当日收盘起算：r_h = close[D+h]/close[D] − 1
  * **按日 cluster**：先算每日均值，再对日均值取均值/t 值（同日多股不独立）
  * 剔除 |r_h| > 100% 的除权/退市跳变行（X0 审计：0.053%），并报告剔除数
输出：output/pullback_study_report.txt

用法：py run_pullback_study.py [N]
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

from src.data.cleaner import standardize_daily  # noqa: E402
from src.factors.strong_score import score_series  # noqa: E402
from src.strategy.entry_signals import vol_pullback_flags  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 300
OUT = ROOT / "output" / "pullback_study_report.txt"
OUT.parent.mkdir(parents=True, exist_ok=True)
CACHE = ROOT / "data" / "cache" / "bulk_hist"
HS = (1, 3, 5)

man = ROOT / "data" / "cache" / "universe_manifest.txt"
codes = [c.strip() for c in man.read_text(encoding="utf-8").splitlines() if c.strip()]
if len(codes) > N:
    step = len(codes) / float(N)
    codes = [codes[int(i * step)] for i in range(N)]
listing = {}
for fn in os.listdir(CACHE):
    if fn.endswith(".pkl"):
        listing.setdefault(fn.split("_")[0].split(".")[0], []).append(fn)

t0 = time.time()
lines = ["=" * 92,
         f"G4 / 13.2 验证：缩量回踩 + 6 因子强势分（N={len(codes)}，样本期以缓存为准）",
         "=" * 92]

rows, n_ok, n_drop = [], 0, 0
for c in codes:
    fs = sorted(listing.get(c, []))
    if not fs:
        continue
    try:
        raw = pd.read_pickle(CACHE / fs[-1])
    except Exception:  # noqa: BLE001
        continue
    if raw is None or raw.empty:
        continue
    d = standardize_daily(raw)
    if d.empty or len(d) < 80:
        continue
    fl = vol_pullback_flags(raw)
    sc = score_series(raw, c, direction="raw")      # 统一用原分，反向分在报告里另算
    if fl.empty or sc.empty:
        continue
    idx = pd.DatetimeIndex(pd.to_datetime(d["date"]))
    close = pd.Series(pd.to_numeric(d["close"], errors="coerce").to_numpy(), index=idx)
    block = pd.DataFrame({
        "date": idx,
        "code": c,
        "vol_pullback": fl["vol_pullback"].to_numpy(),
        "score": sc.reindex(idx).to_numpy(),
    })
    for h in HS:
        block[f"r{h}"] = ((close.shift(-h) / close - 1) * 100).to_numpy()
    bad = np.zeros(len(block), dtype=bool)
    for h in HS:
        bad |= (block[f"r{h}"].abs() > 100).fillna(False).to_numpy()
    n_drop += int(bad.sum())
    block = block[~bad]
    rows.append(block)
    n_ok += 1

lines.append(f"可用股票 {n_ok} 只，样本 {sum(len(r) for r in rows)} 行"
             f"（剔除除权跳变 {n_drop} 行；读盘+计算 {time.time()-t0:.0f}s）")
if not rows:
    OUT.write_text("\n".join(lines + ["无样本"]), encoding="utf-8")
    sys.exit(0)
ev = pd.concat(rows, ignore_index=True)


def stats(s: pd.Series):
    s = pd.to_numeric(s, errors="coerce").dropna()
    if s.empty:
        return {}
    win, lose = s[s > 0], s[s < 0]
    aw = float(win.mean()) if len(win) else 0.0
    al = float(lose.mean()) if len(lose) else 0.0
    wr = float((s > 0).mean())
    return {"n": len(s), "mean": float(s.mean()), "wr": wr, "aw": aw, "al": al,
            "rr": (aw / abs(al)) if al else float("nan")}


def cluster(g: pd.DataFrame, col: str):
    """按日 cluster：先取每日均值，再对日均值做 t 检验。"""
    daily = g.groupby("date")[col].mean().dropna()
    if len(daily) < 3:
        return {}
    m = float(daily.mean())
    sd = float(daily.std(ddof=1))
    t = m / (sd / np.sqrt(len(daily))) if sd > 0 else float("nan")
    return {"days": len(daily), "cls_mean": m, "t": t}


PERIODS = [("全样本", None, None),
           ("2019-2023", "2019-01-01", "2023-12-31"),
           ("2024-2026", "2024-01-01", "2026-11-20")]

ev["date_ts"] = pd.to_datetime(ev["date"])
ev["score"] = pd.to_numeric(ev["score"], errors="coerce")
ev["score_inv"] = 100.0 - ev["score"]          # 反向分 = 100 − 原分（等价「负权重」）
summary = []


def _quintile_table(sub: pd.DataFrame, col: str, h: int):
    """同日横截面分位五分组 → {组: 均值}（每日至少 10 只）。"""
    cnt = sub.groupby("date")[col].transform("count")
    s = sub[cnt >= 10]
    if s.empty:
        return {}, 0
    q = s.groupby("date")[col].rank(pct=True)
    bucket = pd.cut(q, bins=[0, .2, .4, .6, .8, 1.0], labels=[1, 2, 3, 4, 5])
    means = {}
    for b in (1, 2, 3, 4, 5):
        st = stats(s[bucket == b][f"r{h}"])
        if st:
            means[int(b)] = st["mean"]
    return means, int(s["date"].nunique())


def _ic(sub: pd.DataFrame, col: str, h: int):
    cnt = sub.groupby("date")[col].transform("count")
    s = sub[cnt >= 10]
    ics = []
    for _, g in s.groupby("date"):
        if len(g) < 10:
            continue
        ic = g[col].corr(g[f"r{h}"], method="spearman")
        if pd.notna(ic):
            ics.append(ic)
    if len(ics) < 5:
        return {}
    arr = np.array(ics)
    sd = arr.std(ddof=1)
    return {"ic": float(arr.mean()),
            "t": float(arr.mean() / (sd / np.sqrt(len(arr)))) if sd > 0 else float("nan"),
            "days": len(arr)}


def section(sub: pd.DataFrame, tag: str) -> None:
    lines.append("\n" + "=" * 92)
    if sub.empty:
        lines.append(f"### 样本期：{tag} —— 无数据（该区间不在缓存里）")
        lines.append("=" * 92)
        return
    d = sub["date_ts"]
    lines.append(f"### 样本期：{tag} —— {len(sub)} 行 / {sub['code'].nunique()} 只 / "
                 f"{d.min().date()} ~ {d.max().date()}")
    lines.append("=" * 92)
    if len(sub) < 200:
        lines.append("  样本不足（<200 行），跳过")
        return

    # ---------------- A) 缩量回踩
    lines.append("  [A] 缩量回踩 vs 同区间基准")
    lines.append("      口径    h      n     均值     胜率    平均盈   平均亏   盈亏比   | cluster 均值/t")
    base = {h: stats(sub[f"r{h}"]) for h in HS}
    for h in HS:
        st = base[h]
        if st:
            lines.append(f"      基准    T+{h}  {st['n']:6d}  {st['mean']:+6.2f}%  {st['wr']:5.1%}  "
                         f"{st['aw']:+6.2f}%  {st['al']:+6.2f}%  {st['rr']:5.2f}")
    pb = sub[sub["vol_pullback"]]
    gap_pb = {}
    for h in HS:
        st = stats(pb[f"r{h}"])
        if not st:
            continue
        cl = cluster(pb, f"r{h}")
        if base.get(h):
            gap_pb[h] = st["mean"] - base[h]["mean"]
        lines.append(f"      回踩    T+{h}  {st['n']:6d}  {st['mean']:+6.2f}%  {st['wr']:5.1%}  "
                     f"{st['aw']:+6.2f}%  {st['al']:+6.2f}%  {st['rr']:5.2f}"
                     f"   | {cl.get('cls_mean', float('nan')):+.2f}% t={cl.get('t', float('nan')):+.2f}")
    if gap_pb:
        lines.append("      差值(回踩−基准): " + "  ".join(f"T+{h} {v:+.2f}pct" for h, v in gap_pb.items()))

    # ---------------- B) 强势分：原分 vs 反向分
    lines.append("\n  [B] 6 因子强势分五分组（Q5−Q1；同日横截面分位）")
    q_raw1 = q_raw3 = float("nan")
    for h in (1, 3):
        m_raw, days = _quintile_table(sub, "score", h)
        m_inv, _ = _quintile_table(sub, "score_inv", h)
        if not m_raw:
            lines.append(f"      T+{h}: 单日不足 10 只，跳过")
            continue
        gap_raw = m_raw.get(5, float("nan")) - m_raw.get(1, float("nan"))
        gap_inv = m_inv.get(5, float("nan")) - m_inv.get(1, float("nan"))
        if h == 1:
            q_raw1 = gap_raw
        else:
            q_raw3 = gap_raw
        lines.append(f"      T+{h}（{days} 天）：Q1 {m_raw.get(1, float('nan')):+.2f}% → "
                     f"Q5 {m_raw.get(5, float('nan')):+.2f}%  ⇒ **原分 Q5−Q1 = {gap_raw:+.2f}pct**")
        lines.append(f"               反向分 Q5(=原Q1) {m_inv.get(5, float('nan')):+.2f}% − "
                     f"Q1(=原Q5) {m_inv.get(1, float('nan')):+.2f}% ⇒ **反向 Q5−Q1 = {gap_inv:+.2f}pct**")

    lines.append("\n  [C] 时间序列 IC（每日 spearman）")
    ic1 = _ic(sub, "score", 1)
    ic3 = _ic(sub, "score", 3)
    for h, r in ((1, ic1), (3, ic3)):
        if r:
            lines.append(f"      T+{h}: 原分 IC {r['ic']:+.4f}（t={r['t']:+.2f}, {r['days']} 天）"
                         f"｜反向分 IC {-r['ic']:+.4f}")

    summary.append({"tag": tag, "rows": len(sub), "codes": int(sub["code"].nunique()),
                    "gap_pb1": gap_pb.get(1), "gap_pb3": gap_pb.get(3),
                    "ic1": ic1.get("ic"), "t1": ic1.get("t"), "ic3": ic3.get("ic"),
                    "q1_1": q_raw1, "q1_3": q_raw3})


# ------------------------------------------------------------------ 分期执行
for tag, a, b in PERIODS:
    if a is None:
        section(ev, tag)
    else:
        section(ev[(ev["date_ts"] >= pd.Timestamp(a)) & (ev["date_ts"] <= pd.Timestamp(b))], tag)

# ------------------------------------------------------------------ 汇总
lines.append("\n" + "=" * 92)
lines.append("### 汇总：方向是否稳定（决定 13.2 用正向还是反向）")
lines.append("=" * 92)
lines.append("  样本期       行数    只数   IC(T+1)     t     Q5−Q1(T+1)   回踩差(T+1)")


def _fmt(v, kind="f"):
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return "n/a"
    return f"{v:+.4f}" if kind == "ic" else (f"{v:+.2f}pct" if kind == "pct" else f"{v:+.2f}")


for r in summary:
    lines.append(f"  {r['tag']:<11} {r['rows']:6d}  {r['codes']:4d}  {_fmt(r['ic1'], 'ic'):>8}  "
                 f"{_fmt(r['t1']):>6}  {_fmt(r['q1_1'], 'pct'):>10}   {_fmt(r['gap_pb1'], 'pct'):>10}")

signs = [r["ic1"] for r in summary if r["ic1"] is not None and np.isfinite(r["ic1"])]
if signs:
    if all(x < 0 for x in signs):
        verdict = ("**各期 IC 均为负：反向稳定** → 13.2 正式启用时用「反向分」"
                   "（`strong_score.invert: true`，等价于 A1~A6 权重取负）；原分只作「禁追」否决。")
    elif all(x > 0 for x in signs):
        verdict = "**各期 IC 均为正：正向稳定** → 13.2 可按原权重使用（仍以样本外为准）。"
    else:
        verdict = ("**各期符号不一致：方向不稳定** → 不得据此定权重，只能当提示；"
                   "须按附录F 扩样/分区间重跑后再定。")
    lines.append("\n  → " + verdict)

lines.append("\n### 结论怎么读")
lines.append("  A) 回踩差值 >0 且 cluster |t|>2 → 可当买点；否则只当过滤/容错条件（看盈亏比）")
lines.append("  B) 原分 Q5−Q1 <0 → 强势分反向；「反向分」的 Q5−Q1 应转正（仍要过 cluster）")
lines.append("  C) 三期同号才可定权重；异号只能当提示")

OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
try:                       # 控制台可能是 GBK，写文件已成功，打印失败不影响结果
    print("\n".join(lines))
except Exception:          # noqa: BLE001
    print(f"[报告已写入] {OUT}")

