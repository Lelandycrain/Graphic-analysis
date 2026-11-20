"""一次性跑 E 层（事件冲击）验证，输出报告（ASCII 源码）。"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from src.data.bulk import BulkDownloader  # noqa: E402
from src.factors.events import shock_performance, shock_series  # noqa: E402
from src.research.macro_regime_study import limit_up_events, market_returns  # noqa: E402

START, END = os.environ.get("EV_START", "20240101"), os.environ.get("EV_END", "20261106")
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
say(f"[1/3] 日线 {len(daily_map)} 只")

panel_path = ROOT / "data" / "cache" / f"macro_panel_{START}_{END}.pkl"
panel = pd.read_pickle(panel_path) if panel_path.exists() else pd.DataFrame()
if panel.empty:
    say("缺宏观面板缓存，请先跑 run_macro_study_once.py")
    tmp.write_text("\n".join(log), encoding="utf-8")
    os.replace(tmp, report)
    sys.exit(1)
say(f"[2/3] 宏观面板 {panel.shape}")

mkt = market_returns(daily_map)
shock = shock_series(panel, index_ret=mkt)
events = limit_up_events(daily_map, horizons=(1, 3))
say(f"[3/3] 涨停事件 {len(events)} | 冲击分布 {shock['level'].value_counts().to_dict()}")

lines = ["=" * 78, f"E 层（事件/黑天鹅）验证报告  样本 {START}~{END}", "=" * 78]
lines.append(f"\n冲击等级判定（样本 {START}~{END}，用全样本等权日收益判方向）")
for lv in ("none", "euphoria", "minor", "major", "crisis"):
    sub = shock.loc[shock["level"] == lv]
    if sub.empty:
        lines.append(f"  {lv:9s} 0 天")
        continue
    lines.append(f"  {lv:9s} {len(sub):4d} 天 | 例: " +
                 ", ".join(d.strftime("%Y-%m-%d") for d in sub.index[:5]))

for h in (1, 3):
    perf = shock_performance(events, shock["level"], horizon=h, n_perm=PERM)
    if perf.empty:
        continue
    lines.append(f"\n--- T+{h} 涨停次日（按事件等级） ---")
    lines.append(perf.to_string(index=False))

# 已知黑天鹅日是否被识别（注意：2020-2022 日不在当前日线样本内，方向未知 -> 只会给 minor）
known = ["2020-02-03", "2020-03-09", "2020-03-16", "2020-03-23",
         "2022-02-24", "2022-04-25", "2022-08-02", "2023-03-10",
         "2024-10-09", "2025-04-07", "2026-02-02", "2026-03-23"]
lines.append("\n--- 已知事件日识别结果 ---")
for k in known:
    d = pd.Timestamp(k)
    idx = shock.index[shock.index <= d]
    if len(idx) == 0:
        continue
    day = idx[-1]
    lines.append(f"  {k} -> {day:%Y-%m-%d} level={shock.loc[day,'level']:8s} "
                 f"qvix_1d={shock.loc[day,'qvix_1d']:+.2f} qvix_5d={shock.loc[day,'qvix_5d']:+.2f} "
                 f"cny_1d={shock.loc[day,'cny_1d']:+.4%} us10y_1d={shock.loc[day,'us10y_1d_bp']:+.1f}bp")

say(f"耗时 {time.time() - t0:.1f}s")
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("EVENT_REPORT_READY", flush=True)
