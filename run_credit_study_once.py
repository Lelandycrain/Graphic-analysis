"""M2 分档验证：credit regime 是否解释「次日指数收益」与「涨停次日溢价」。

两套口径：
  A) 指数级：Sina 上证指数（1990–2026）→ 分 2019–2023 / 2024–2026 两段
  B) 事件级：缓存日线（2024–2026）的涨停事件 → 按 regime 统计次日溢价

口径纪律：标签一律用 T+1 收益；regime 滞后 1 个交易日（T 日只用 T−1 的宏观数据）。
输出：output/credit_study_report.txt（原子写入）
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from src.data.bulk import BulkDownloader  # noqa: E402
from src.factors.credit import credit_regime_series, fetch_credit_panel  # noqa: E402
from src.factors.macro import regime_stats  # noqa: E402
from src.research.macro_regime_study import limit_up_events, regime_performance  # noqa: E402

IDX = os.environ.get("CS_INDEX", "sh000001")
LIMIT = int(os.environ.get("CS_LIMIT", "600"))
PERM = int(os.environ.get("CS_PERM", "500"))
WINDOWS = [("2019-01-01", "2023-12-31"), ("2024-01-01", "2026-11-06")]

t0 = time.time()
out_dir = ROOT / "output"
report = out_dir / "credit_study_report.txt"
tmp = out_dir / "credit_study_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


# 1) M2 面板（本地缓存优先）
cache_pkl = ROOT / "data" / "cache" / "credit_panel_20150101.pkl"
panel = None
if os.environ.get("CS_REFRESH", "0") != "1" and cache_pkl.exists():
    try:
        panel = pd.read_pickle(cache_pkl)
    except Exception:  # noqa: BLE001
        panel = None
if panel is None or panel.empty:
    panel = fetch_credit_panel(start_date="20150101")
    if panel is not None and not panel.empty:
        panel.to_pickle(cache_pkl)
        say(f"[1/3] M2 面板已抓取并缓存: {panel.shape}")
else:
    say(f"[1/3] M2 面板来自缓存: {panel.shape}")
if panel is None or panel.empty:
    say("M2 面板为空，退出")
    sys.exit(1)
say(f"      范围 {panel.index.min():%Y-%m-%d} ~ {panel.index.max():%Y-%m-%d} 列={list(panel.columns)}")

regimes = credit_regime_series(panel, shift_bars=1)
say(f"[2/3] regime 天数 {regimes.value_counts().to_dict()}")

# 2) 指数
import akshare as ak  # noqa: E402

d = ak.stock_zh_index_daily(symbol=IDX)
d["date"] = pd.to_datetime(d["date"])
d = d.set_index("date").sort_index()
ret = d["close"].pct_change()

lines = ["=" * 78, f"M2 分档验证（{IDX}）", "=" * 78]
lines.append("口径：label=T+1 收益；regime 滞后 1 日；指数收益用于 A 口径")

for start, end in WINDOWS:
    mask = (ret.index >= pd.Timestamp(start)) & (ret.index <= pd.Timestamp(end))
    r = ret[mask]
    lines.append(f"\n### A) 指数级 {start} ~ {end}（{len(r)} 日）")
    st = regime_stats(r, regimes.reindex(r.index))
    if st.empty:
        lines.append("（样本不足）")
    else:
        lines.append(st.to_string(index=False))

# 3) 事件级（缓存日线，2024-2026）
man = Path(os.environ.get("CS_MANIFEST", str(ROOT / "data" / "cache" / "universe_manifest.txt")))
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
events = limit_up_events(dm, horizons=(1, 3))
lines.append(f"\n### B) 事件级（涨停次日溢价，{len(dm)} 只 / {len(events)} 事件，2024-2026）")
for h in (1, 3):
    perf = regime_performance(
        events, regimes, horizon=h, n_perm=PERM,
        labels=("easy", "neutral", "tight", "credit_crunch"), baseline="neutral",
    )
    if perf.empty:
        continue
    lines.append(f"\nT+{h} 涨停次日（按 M2 regime，baseline=neutral）")
    lines.append(perf.to_string(index=False))

say(f"[3/3] 耗时 {time.time()-t0:.1f}s")
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("CREDIT_REPORT_READY", flush=True)
