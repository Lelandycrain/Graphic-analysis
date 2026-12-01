"""C5 验证：筹码结构（价格位置/成本偏离/换手）→ 短线收益（横截面 + 按日 cluster）。

三个特征（全部向量化，见 chips.py）：
  pos_60   = (close − min60) / (max60 − min60)   位置越低 = 上方套牢盘越重
  gap_60   = close / VWAP60 − 1                  正 = 高于平均成本（获利盘多）
  turn_r   = mean(vol,5) / mean(vol,60)          换手相对水平

方法：
  * **每日横截面 IC**（Spearman）→ 均值 + t（n=交易日，避免重叠夸大）
  * **每日分五档**再跨日平均（按日 cluster），比较最高档 vs 最低档
输出：output/chip_study_report.txt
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

from src.data.bulk import BulkDownloader  # noqa: E402
from src.factors.chips import (  # noqa: E402
    range_position_series, turnover_ratio_series, vwap_gap_series)
from src.data.cleaner import standardize_daily  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 200
OUT = ROOT / "output" / "chip_study_report.txt"
OUT.parent.mkdir(parents=True, exist_ok=True)

man = ROOT / "data" / "cache" / "universe_manifest.txt"
codes = [c.strip() for c in man.read_text(encoding="utf-8").splitlines() if c.strip()]
if len(codes) > N:
    step = len(codes) / float(N)
    codes = [codes[int(i * step)] for i in range(N)]

t0 = time.time()
lines = ["=" * 86, f"C5 筹码结构 → 短线收益（N={len(codes)}）", "=" * 86]

bd = BulkDownloader(start_date="20240101", end_date="20261120", max_workers=1)
recs = []
n_ok = 0
W = 60
# 直接读 pkl：`BulkDownloader.load_cached` 每次调用都会在 5000 个文件里找一遍，
# 60 只就要几十秒；先建一次 code->文件 映射，读文件本身只要几毫秒。
CACHE = ROOT / "data" / "cache" / "bulk_hist"
listing = {}
for fn in __import__("os").listdir(CACHE):
    if fn.endswith(".pkl"):
        listing.setdefault(fn.split("_")[0].split(".")[0], []).append(fn)

for c in codes:
    fs = sorted(listing.get(c, []))
    if not fs:
        continue
    try:
        d = pd.read_pickle(CACHE / fs[-1])
    except Exception:  # noqa: BLE001
        continue
    if d is None or d.empty or "close" not in d.columns:
        continue
    if not ({"close", "volume"} <= set(d.columns)):
        d = standardize_daily(d)
    if "volume" not in d.columns:
        continue
    if "date" not in d.columns:
        d = d.reset_index()
    idx = pd.DatetimeIndex(pd.to_datetime(d["date"]))
    cser = pd.Series(pd.to_numeric(d["close"], errors="coerce").to_numpy(), index=idx)
    vser = pd.Series(pd.to_numeric(d["volume"], errors="coerce").to_numpy(), index=idx).fillna(0.0)
    if {"high", "low"}.issubset(d.columns):
        tp = (pd.to_numeric(d["high"], errors="coerce")
              + pd.to_numeric(d["low"], errors="coerce")
              + pd.to_numeric(d["close"], errors="coerce")) / 3.0
    else:
        tp = pd.to_numeric(d["close"], errors="coerce")
    tp = pd.Series(tp.to_numpy(), index=idx)
    mp = max(10, W // 3)
    hi = cser.rolling(W, min_periods=mp).max()
    lo = cser.rolling(W, min_periods=mp).min()
    pos = (cser - lo) / (hi - lo).replace(0, pd.NA)
    vwap = (tp * vser).rolling(W, min_periods=mp).sum() / vser.rolling(W, min_periods=mp).sum().replace(0, pd.NA)
    gap = cser / vwap - 1.0
    turn = (vser.rolling(5, min_periods=2).mean()
            / vser.rolling(W, min_periods=mp).mean().replace(0, pd.NA))
    frame = pd.DataFrame({"code": c, "pos60": pos.astype(float).to_numpy(),
                          "gap60": gap.astype(float).to_numpy(),
                          "turnr": turn.astype(float).to_numpy()}, index=idx)
    for h in (5, 20):
        frame[f"r{h}"] = ((cser.shift(-h) / cser - 1) * 100).to_numpy()
    recs.append(frame.reset_index(names="date"))
    n_ok += 1
lines.append(f"可用股票 {n_ok} 只，耗时 {time.time()-t0:.0f}s（读日线）")
if n_ok < 20:
    OUT.write_text("\n".join(lines + ["样本不足"]), encoding="utf-8")
    print("CHIP_DONE", flush=True)
    sys.exit(0)

long = pd.concat(recs, ignore_index=True)
lines.append(f"长表 {len(long)} 行，{long['date'].min():%Y-%m-%d} ~ {long['date'].max():%Y-%m-%d}")


def xs_ic(df: pd.DataFrame, feat: str, target: str, min_n: int = 8):
    ics = []
    for d, g in df.groupby("date"):
        s = g[[feat, target]].dropna()
        if len(s) < min_n:
            continue
        ics.append(s[feat].corr(s[target], method="spearman"))
    v = pd.Series(ics).dropna()
    if len(v) < 20:
        return None
    t = v.mean() / (v.std(ddof=1) / np.sqrt(len(v)))
    return v.mean(), t, len(v)


lines.append("\n### A) 每日横截面 IC（Spearman，n=交易日）")
for feat in ("pos60", "gap60", "turnr"):
    for h in ("r5", "r20"):
        r = xs_ic(long, feat, h)
        if r is None:
            lines.append(f"  {feat} → {h}: 样本不足")
        else:
            lines.append(f"  {feat:6s} → T+{h[1:]:>2s}: IC={r[0]:+.3f}  t={r[1]:+.2f}（{r[2]} 天）")

lines.append("\n### B) 每日分五档 → 跨日平均（按日 cluster）")
for feat in ("pos60", "gap60", "turnr"):
    sub = long[["date", feat]].dropna().copy()
    # 每日横截面按分位切 5 档（用 rank(pct) 而非 qcut：qcut 在每个日期上跑一次，
    # 687 天 × 3 特征 = 2000+ 次 qcut，实测会把整条流程拖到 >60s）
    sub["rk"] = sub.groupby("date")[feat].rank(pct=True, method="average")
    sub["bucket"] = np.minimum((sub["rk"] * 5).astype("Int64"), 4)
    m = long.merge(sub[["date", feat, "bucket"]], on=["date", feat], how="inner")
    m = m.dropna(subset=["bucket"])
    for h in ("r5", "r20"):
        g = m.dropna(subset=[h]).groupby(["date", "bucket"])[h].mean().unstack()
        if g.shape[1] < 5 or len(g) < 50:
            continue
        lines.append(f"\n  {feat} → T+{h[1:]}（{len(g)} 天）：")
        for b in sorted(g.columns):
            lines.append(f"    第{int(b)+1}档 按日均值 {g[b].mean():+6.2f}%")
        lo, hi = g[0].dropna(), g[4].dropna()
        diff = hi.mean() - lo.mean()
        tt = diff / np.sqrt(lo.var(ddof=1) / len(lo) + hi.var(ddof=1) / len(hi))
        lines.append(f"    最高档−最低档 = {diff:+.2f}%（t={tt:+.2f}）")

lines.append("\n### C) 当前读数（前 5 只）")
for c in long["code"].unique()[:5]:
    g = long[long["code"] == c].dropna(subset=["pos60"]).tail(1)
    if len(g):
        r = g.iloc[0]
        lines.append(f"  {c}: 位置 {r['pos60']:.2f} / 成本偏离 {r['gap60']:+.1%} / "
                     f"量比 {r['turnr']:.2f}（{r['date']:%Y-%m-%d}）")
lines.append(f"\n总耗时 {time.time()-t0:.0f}s")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("CHIP_DONE", flush=True)
