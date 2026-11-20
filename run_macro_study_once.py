"""一次性跑 M1 分档验证并输出报告（ASCII 源码，避免 PowerShell 编码问题）。

- 宏观面板缓存到 data/cache/macro_panel_<start>_<end>.pkl（第二次起秒开）
- 报告原子写入 output/macro_study_report.txt（写完才出现）
"""
from __future__ import annotations

import glob
import os
import pickle
import sys
import time
from pathlib import Path

ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from src.config import CONFIG  # noqa: E402
from src.data.bulk import BulkDownloader  # noqa: E402
from src.factors.macro import fetch_macro_panel  # noqa: E402
from src.research.macro_regime_study import run_study  # noqa: E402

START, END = os.environ.get("MS_START", "20240101"), os.environ.get("MS_END", "20261106")
LIMIT = int(os.environ.get("MS_LIMIT", "200"))
PERM = int(os.environ.get("MS_PERM", "300"))
HORIZONS = (1, 3, 5)

out_dir = ROOT / "output"
out_dir.mkdir(parents=True, exist_ok=True)
report_path = out_dir / "macro_study_report.txt"
tmp_path = out_dir / "macro_study_report.tmp"

t0 = time.time()
log = []


def say(msg):
    log.append(str(msg))
    print(msg, flush=True)


# ---------- 1) 日线（直读缓存，兼容 {code}.pkl 与带日期后缀） ----------
manifest = Path(os.environ.get("MS_MANIFEST", str(ROOT / "data" / "cache" / "universe_manifest.txt")))
codes = [c.strip() for c in manifest.read_text(encoding="utf-8").splitlines() if c.strip()]
if LIMIT > 0 and len(codes) > LIMIT:
    step = len(codes) / float(LIMIT)
    codes = [codes[int(i * step)] for i in range(LIMIT)]

bd = BulkDownloader(start_date=START, end_date=END, max_workers=1)
daily_map = {}
for c in codes:
    d = bd.load_cached(c)
    if d is not None and not d.empty:
        daily_map[c] = d
say(f"[1/3] 日线 {len(daily_map)} 只（清单 {len(codes)}）")

# ---------- 2) 宏观面板（本地缓存） ----------
cache_pkl = ROOT / "data" / "cache" / f"macro_panel_{START}_{END}.pkl"
panel = None
if cache_pkl.exists():
    try:
        panel = pd.read_pickle(cache_pkl)
    except Exception:  # noqa: BLE001
        panel = None
if panel is None or panel.empty:
    panel = fetch_macro_panel(start_date=START, end_date=END)
    if panel is not None and not panel.empty:
        pickle.dump(panel, open(cache_pkl, "wb"))
        say(f"[2/3] 宏观面板已抓取并缓存: {panel.shape}")
else:
    say(f"[2/3] 宏观面板来自缓存: {panel.shape}")
if panel is None or panel.empty:
    say("宏观面板为空，退出")
    tmp_path.write_text("\n".join(log), encoding="utf-8")
    os.replace(tmp_path, report_path)
    sys.exit(1)
say(f"      范围 {panel.index.min():%Y-%m-%d} ~ {panel.index.max():%Y-%m-%d} 列={list(panel.columns)}")

# ---------- 3) 研究 ----------
res = run_study(daily_map, panel, horizons=HORIZONS, shift_bars=1, n_perm=PERM)
say(f"[3/3] 涨停事件 {res['event_count']} 条 | regime 天数 {res['regime_counts']}")

lines = ["=" * 78, "M1 分档验证报告（涨停次日溢价，regime 滞后 1 日，point-in-time）", "=" * 78]
for h in HORIZONS:
    perf = res["performance"].get(h)
    if perf is None or perf.empty:
        lines.append(f"\n--- T+{h} 无样本 ---")
        continue
    lines.append(f"\n--- T+{h} 涨停次日（按 M1 档位） ---")
    lines.append(perf.to_string(index=False))
    lines.append("结论: " + res["verdicts"][h])
if not res["market_stats"].empty:
    lines.append("\n--- 全样本等权日收益（按 M1 档位） ---")
    lines.append(res["market_stats"].to_string(index=False))

frames = [res["performance"][h].assign(horizon=h) for h in HORIZONS
          if res["performance"].get(h) is not None and not res["performance"][h].empty]
if frames:
    pd.concat(frames, ignore_index=True).to_csv(out_dir / "macro_study.csv",
                                                index=False, encoding="utf-8-sig")
if not res["market_stats"].empty:
    res["market_stats"].to_csv(out_dir / "macro_study_market.csv",
                               index=False, encoding="utf-8-sig")

say(f"\n耗时 {time.time() - t0:.1f}s")
tmp_path.write_text("\n".join(log + ["", *lines]), encoding="utf-8")
os.replace(tmp_path, report_path)
print("REPORT_READY", flush=True)
