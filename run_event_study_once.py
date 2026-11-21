"""M6（E 层：事件与黑天鹅）验证：冲击定级 → 涨停接力 / 指数 的 T+1·T+3·T+5。

口径纪律（前几轮踩过的坑全部固化在这里）：
  * 面板**裁剪到样本区间**，否则区间外的"波动升"因方向未知会被降级为 minor（掩盖真信号）
  * 标签一律 T+1 起（T+0 与"是否下跌"同义反复）
  * 涨停事件同时给出**逐事件**与**按天 cluster** 两套结果（事件在时间上聚集，逐事件会高估显著性）
  * 指数用 600 只等权日收益（A 股 β 代理），与"涨停接力"分开报告
输出：output/event_study_report.txt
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
from src.factors.events import LEVELS, shock_performance, shock_series  # noqa: E402
from src.factors.macro import fetch_macro_panel  # noqa: E402
from src.research.macro_regime_study import (  # noqa: E402
    limit_up_events,
    market_returns,
    permutation_p,
    welch_t,
)

START = os.environ.get("EV_START", "20240101")
END = os.environ.get("EV_END", "20261106")
LIMIT = int(os.environ.get("EV_LIMIT", "600"))
PERM = int(os.environ.get("EV_PERM", "500"))

t0 = time.time()
out_dir = ROOT / "output"
report = out_dir / "event_study_report.txt"
tmp = out_dir / "event_study_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


# 1) 日线
manifest = Path(os.environ.get("EV_MANIFEST", str(ROOT / "data" / "cache" / "universe_manifest.txt")))
codes = [c.strip() for c in manifest.read_text(encoding="utf-8").splitlines() if c.strip()]
if len(codes) > LIMIT:
    step = len(codes) / float(LIMIT)
    codes = [codes[int(i * step)] for i in range(LIMIT)]
bd = BulkDownloader(start_date=START, end_date=END, max_workers=1)
daily_map = {}
for c in codes:
    d = bd.load_cached(c)
    if d is not None and not d.empty:
        daily_map[c] = d
say(f"[1/4] 日线 {len(daily_map)} 只（{START}~{END}）")
if not daily_map:
    say("无日线数据，退出")
    out_dir.mkdir(exist_ok=True)
    tmp.write_text("\n".join(log), encoding="utf-8")
    os.replace(tmp, report)
    sys.exit(1)

# 2) 市场收益（先行计算，用于裁剪交易日 + 定方向）
mkt = market_returns(daily_map)
# 注意：mkt.index 可能是 datetime64[s]，panel 是 [ns] -> isin 会静默不匹配，必须统一精度
mkt_dates = pd.DatetimeIndex(pd.to_datetime(mkt.index)).as_unit("ns").normalize()

# 3) 宏观面板（自取 + 缓存；裁剪到样本区间与**交易日**）
panel_cache = ROOT / "data" / "cache" / f"event_panel_{START}_{END}.pkl"
panel = None
if os.environ.get("EV_REFRESH", "0") != "1" and panel_cache.exists():
    try:
        panel = pd.read_pickle(panel_cache)
    except Exception:  # noqa: BLE001
        panel = None
if panel is None or panel.empty:
    panel = fetch_macro_panel()
    panel = panel[(panel.index >= pd.Timestamp(START)) & (panel.index <= pd.Timestamp(END))]
    # 宏观数据源（QVIX/汇率）是自然日频，必须裁到交易日，否则休市日会被算成"事件日"
    pidx = pd.DatetimeIndex(pd.to_datetime(panel.index)).as_unit("ns").normalize()
    panel = panel[pidx.isin(mkt_dates)]
    if panel is not None and not panel.empty:
        panel.to_pickle(panel_cache)
say(f"[2/4] 宏观面板 {panel.shape} 范围 {panel.index.min():%Y-%m-%d}~{panel.index.max():%Y-%m-%d}")

# 4) 定级
shock = shock_series(panel, index_ret=mkt)
events = limit_up_events(daily_map, horizons=(1, 3, 5))
say(f"[3/4] 涨停事件 {len(events)} | 冲击分布 {shock['level'].value_counts().to_dict()}")

lines = ["=" * 78, f"M6（E 层）事件与黑天鹅 验证报告  样本 {START}~{END}", "=" * 78]

# A) 定级分布 + 已知事件识别
lines.append("\n### A) 冲击等级分布（每日一个等级）")
for lv in LEVELS:
    sub = shock.loc[shock["level"] == lv]
    if sub.empty:
        lines.append(f"  {lv:9s} 0 天")
        continue
    lines.append(f"  {lv:9s} {len(sub):4d} 天 | 例: " +
                 ", ".join(d.strftime("%Y-%m-%d") for d in sub.index[:6]))

lines.append("\n### B) 已知黑天鹅日的识别结果（是否被正确降级）")
known = {
    "2020-02-03": "疫情后首个交易日",
    "2020-03-16": "美联储降至零+美股熔断",
    "2020-03-23": "美联储无限 QE",
    "2022-02-24": "俄乌冲突",
    "2022-04-25": "上海封控+人民币急贬",
    "2023-03-10": "硅谷银行",
    "2024-08-05": "日元套息平仓",
    "2024-09-30": "924 行情（亢奋）",
    "2025-04-07": "对等关税冲击",
}
for k, note in known.items():
    d = pd.Timestamp(k)
    idx = shock.index[shock.index <= d]
    if len(idx) == 0:
        lines.append(f"  {k} {note}: 不在样本区间")
        continue
    day = idx[-1]
    r = shock.loc[day]
    lines.append(f"  {k} {note} -> {day:%Y-%m-%d} level={r['level']:8s} "
                 f"qvix={r['qvix_level']:.1f} 1d={r['qvix_1d']:+.2f} 5d={r['qvix_5d']:+.2f} "
                 f"cny1d={(r['cny_1d'] if pd.notna(r['cny_1d']) else float('nan')):+.2%} "
                 f"us10y={r['us10y_1d_bp']:+.1f}bp")

# D) 指数（等权）分档 → **T+1** 收益（当日收益与"crisis=下跌"同义反复，必须用次日）
lines.append("\n### C) 指数（600 只等权）分档 → **T+1** 收益")
fwd1 = mkt.shift(-1)          # T 日的事件，看 T+1 的收益
lv_al = shock["level"].reindex(mkt.index)
base = fwd1[lv_al == "none"].dropna()
for lv in LEVELS:
    if lv == "none":
        arr = base.to_numpy()
        lines.append(f"  {lv:9s} n_days={len(arr):4d} 均值={arr.mean():+.3%} "
                     f"胜率={(arr > 0).mean():.1%}")
        continue
    arr = fwd1[lv_al == lv].dropna().to_numpy()
    if len(arr) < 2:
        lines.append(f"  {lv:9s} n_days={len(arr):4d}（样本不足）")
        continue
    lines.append(f"  {lv:9s} n_days={len(arr):4d} 均值={arr.mean():+.3%} "
                 f"胜率={(arr > 0).mean():.1%} | 差={arr.mean() - base.mean():+.3%} "
                 f"t={welch_t(arr, base.to_numpy()):.2f} "
                 f"p={permutation_p(arr, base.to_numpy(), n_perm=PERM):.4f}")

# D) 涨停事件：逐事件
for h in (1, 3, 5):
    perf = shock_performance(events, shock["level"], horizon=h, n_perm=PERM)
    if perf.empty:
        continue
    lines.append(f"\n### D) 涨停接力 T+{h}（逐事件，baseline=none）")
    lines.append(perf.to_string(index=False))

# E) 涨停事件：按天 cluster（M5 的教训：同日多个涨停只算 1 个观测）
lines.append("\n### E) 涨停接力 按天 cluster（同日多个涨停只算 1 个观测）")
ev = events.copy()
ev["date"] = pd.to_datetime(ev["date"])
ev["level"] = ev["date"].map(shock["level"])
ev = ev.dropna(subset=["level"])
for h in (1, 3, 5):
    col = f"ret_{h}d"
    if col not in ev.columns:
        continue
    g = ev.dropna(subset=[col]).groupby(["date", "level"])[col].mean().reset_index()
    b = g.loc[g["level"] == "none", col].to_numpy(dtype=float)
    lines.append(f"\nT+{h}（日度均值）:")
    lines.append(f"  {'level':<10}{'days':>6}{'mean':>10}{'win':>8}{'gap':>10}{'t':>7}{'p':>8}")
    for lv in LEVELS:
        arr = g.loc[g["level"] == lv, col].to_numpy(dtype=float)
        if len(arr) == 0:
            continue
        gap = arr.mean() - b.mean() if len(b) else float("nan")
        t = welch_t(arr, b) if (lv != "none" and len(b) > 1 and len(arr) > 1) else float("nan")
        p = permutation_p(arr, b, n_perm=PERM) if (lv != "none" and len(b) > 1 and len(arr) > 1) else float("nan")
        lines.append(f"  {lv:<10}{len(arr):>6}{arr.mean():>10.2%}"
                     f"{(arr > 0).mean():>8.1%}{gap:>10.2%}{t:>7.2f}{p:>8.4f}")

say(f"[4/4] 耗时 {time.time() - t0:.1f}s")
out_dir.mkdir(exist_ok=True)
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("EVENT_REPORT_READY", flush=True)

