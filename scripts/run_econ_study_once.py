"""M4 分档验证：经济周期四象限是否解释「次日指数收益」与「涨停次日溢价」。

三个问题（每个都要有数）：
  A) 四象限 → 次日指数收益（2019–2023 / 2024–2026 两段）
  B) 四象限 → 涨停次日溢价（2024–2026，缓存日线）
  C) 数据公布日（PMI/CPI-PPI/工业增加值）当天的指数收益是否异于平日

口径纪律：
  * label 一律 T+1（绝不用当日：当日与"是否收缩"同义反复）
  * regime 滞后 1 个交易日
  * panel 本身已按"公布日"索引（cycle_econ._to_index），不会用到未公布数据
输出：output/econ_study_report.txt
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

from src.data.bulk import BulkDownloader  # noqa: E402
from src.factors.cycle_econ import (  # noqa: E402
    econ_regime_series,
    fetch_econ_panel,
    release_calendar,
)
from src.factors.macro import regime_stats  # noqa: E402
from src.research.macro_regime_study import (  # noqa: E402
    limit_up_events,
    permutation_p,
    regime_performance,
    welch_t,
)

IDX = os.environ.get("ES_INDEX", "sh000001")
LIMIT = int(os.environ.get("ES_LIMIT", "600"))
PERM = int(os.environ.get("ES_PERM", "500"))
WINDOWS = [("2019-01-01", "2023-12-31"), ("2024-01-01", "2026-11-06")]
ORDER = ["recovery", "expansion", "slowdown", "contraction"]

t0 = time.time()
out_dir = ROOT / "output"
report = out_dir / "econ_study_report.txt"
tmp = out_dir / "econ_study_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


# 1) M4 面板
cache_pkl = ROOT / "data" / "cache" / "econ_panel_20150101.pkl"
panel = None
if os.environ.get("ES_REFRESH", "0") != "1" and cache_pkl.exists():
    try:
        panel = pd.read_pickle(cache_pkl)
    except Exception:  # noqa: BLE001
        panel = None
if panel is None or panel.empty:
    panel = fetch_econ_panel(start_date="20150101")
    if panel is not None and not panel.empty:
        panel.to_pickle(cache_pkl)
        say(f"[1/4] M4 面板已抓取并缓存: {panel.shape}")
else:
    say(f"[1/4] M4 面板来自缓存: {panel.shape}")
if panel is None or panel.empty:
    say("M4 面板为空，退出")
    sys.exit(1)
say(f"      范围 {panel.index.min():%Y-%m-%d} ~ {panel.index.max():%Y-%m-%d} 列={list(panel.columns)}")

regimes = econ_regime_series(panel, shift_bars=1)
say(f"[2/4] regime 天数 {regimes.value_counts().to_dict()}")

# 2) 指数
import akshare as ak  # noqa: E402

d = ak.stock_zh_index_daily(symbol=IDX)
d["date"] = pd.to_datetime(d["date"])
d = d.set_index("date").sort_index()
ret = d["close"].pct_change()

lines = ["=" * 78, f"M4 分档验证（{IDX}）", "=" * 78]
lines.append("口径：label=T+1；regime 滞后 1 日；panel 已按公布日索引（无未来函数）")

for start, end in WINDOWS:
    mask = (ret.index >= pd.Timestamp(start)) & (ret.index <= pd.Timestamp(end))
    r = ret[mask]
    lines.append(f"\n### A) 指数级 {start} ~ {end}（{len(r)} 日）")
    st = regime_stats(r, regimes.reindex(r.index), order=ORDER)
    if st.empty:
        lines.append("（样本不足）")
    else:
        lines.append(st.to_string(index=False))
        lines.append(f"regime 天数: {r.index.to_series().map(regimes).value_counts().to_dict()}")
        # 显著性：recovery 与 slowdown/contraction 比较
        sub = pd.DataFrame({"ret": r, "regime": regimes.reindex(r.index)}).dropna()
        for a_reg, b_reg in (("recovery", "contraction"), ("recovery", "slowdown")):
            a = sub.loc[sub["regime"] == a_reg, "ret"].to_numpy(dtype=float)
            b = sub.loc[sub["regime"] == b_reg, "ret"].to_numpy(dtype=float)
            if len(a) > 1 and len(b) > 1:
                try:
                    tt = welch_t(a, b)
                    pp = permutation_p(a, b, n_perm=PERM)
                except NameError:      # 兜底：理论上不会触发
                    tt, pp = float("nan"), float("nan")
                lines.append(f"  {a_reg} vs {b_reg}: 差 {a.mean()-b.mean():+.4%} "
                             f"t={tt:.2f} p={pp:.4f}")

# 3) 事件级
man = Path(os.environ.get("ES_MANIFEST", str(ROOT / "data" / "cache" / "universe_manifest.txt")))
codes = [c.strip() for c in man.read_text(encoding="utf-8").splitlines() if c.strip()]
if len(codes) > LIMIT:
    step = len(codes) / float(LIMIT)
    codes = [codes[int(i * step)] for i in range(LIMIT)]
bd = BulkDownloader(start_date="20240101", end_date="20261106")
dm = {}
for c in codes:
    df = bd.load_cached(c)
    if df is not None and not df.empty:
        dm[c] = df
events = limit_up_events(dm, horizons=(1, 3, 5))
lines.append(f"\n### B) 事件级（涨停次日溢价，{len(dm)} 只 / {len(events)} 事件，2024-2026）")
for h in (1, 3, 5):
    perf = regime_performance(events, regimes, horizon=h, n_perm=PERM,
                              labels=tuple(ORDER), baseline="expansion")
    if perf.empty:
        continue
    lines.append(f"\nT+{h} 涨停次日（按 M4 regime，baseline=expansion）")
    lines.append(perf.to_string(index=False))

# 4) 数据公布日效应
lines.append("\n### C) 数据公布日效应（指数 T+1，2024-2026）")

cal_days = set()
for y in (2024, 2025, 2026):
    for row in release_calendar(y):
        cal_days.add(pd.Timestamp(row["date"]))
idx = ret.loc[(ret.index >= pd.Timestamp("2024-01-01")) & (ret.index <= pd.Timestamp("2026-11-06"))]
is_rel = pd.Series([x in cal_days for x in idx.index], index=idx.index)
a = idx[is_rel].dropna()
b = idx[~is_rel].dropna()
lines.append(f"公布日 n={len(a)} 均值={a.mean():+.4%} 胜率={(a > 0).mean():.1%}")
lines.append(f"非公布 n={len(b)} 均值={b.mean():+.4%} 胜率={(b > 0).mean():.1%}")
try:
    from src.research.macro_regime_study import permutation_p, welch_t
    lines.append(f"差={a.mean()-b.mean():+.4%} t={welch_t(a.to_numpy(), b.to_numpy()):.2f} "
                 f"p={permutation_p(a.to_numpy(), b.to_numpy(), n_perm=PERM):.4f}")
except Exception as e:  # noqa: BLE001
    lines.append(f"显著性计算失败: {e}")

# 5) 按天聚合（cluster）：涨停事件在时间上高度聚集，逐事件检验会高估显著性
lines.append("\n### D) 按天聚合的 cluster 检验（同日多个涨停只算 1 个观测）")
ev_day = events.copy()
ev_day["date"] = pd.to_datetime(ev_day["date"])
ev_day["regime"] = ev_day["date"].map(regimes)
ev_day = ev_day.dropna(subset=["regime"])
for h in (1, 3, 5):
    col = f"ret_{h}d"
    if col not in ev_day.columns:
        continue
    g = (ev_day.dropna(subset=[col]).groupby(["date", "regime"])[col]
         .mean().reset_index())
    base = g.loc[g["regime"] == "expansion", col].to_numpy(dtype=float)
    lines.append(f"\nT+{h} 日度均值（cluster，天数）：")
    lines.append(f"  {'regime':<12}{'days':>6}{'mean':>10}{'win':>8}{'gap':>10}{'t':>7}{'p':>8}")
    for reg in ORDER:
        arr = g.loc[g["regime"] == reg, col].to_numpy(dtype=float)
        if len(arr) < 2:
            continue
        gap = arr.mean() - base.mean() if len(base) > 1 else float("nan")
        t = welch_t(arr, base) if (reg != "expansion" and len(base) > 1) else float("nan")
        p = permutation_p(arr, base, n_perm=PERM) if (reg != "expansion" and len(base) > 1) else float("nan")
        lines.append(f"  {reg:<12}{len(arr):>6}{arr.mean():>10.2%}"
                     f"{(arr > 0).mean():>8.1%}{gap:>10.2%}{t:>7.2f}{p:>8.4f}")

say(f"[5/5] 耗时 {time.time()-t0:.1f}s")
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("ECON_REPORT_READY", flush=True)
