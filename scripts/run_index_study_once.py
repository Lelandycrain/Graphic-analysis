"""指数级重测：把 2019-2023（含 2020 疫情、2022 俄乌）放进样本，检验 M1 与 E 层。

为什么先做指数级：本机 Sina/东财个股接口被限流或挂起，而 Sina 指数接口正常（1990-2026）。
指数级能回答两个关键问题：
  1) M1 的 risk_off 是否预示次日指数更差？（M1 对 β 到底有没有用）
  2) crisis 档（2020-02-03 / 2020-03-16 / 2022-04-25 ...）次日指数是否显著更差？

输出：output/index_study_report.txt（分 2019-2023 与 2024-2026 两段）
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from src.factors.events import shock_performance, shock_series  # noqa: E402
from src.factors.macro import regime_stats  # noqa: E402
from src.research.macro_regime_study import regime_series  # noqa: E402

IDX = os.environ.get("IS_INDEX", "sh000001")
WINDOWS = [("2019-01-01", "2023-12-31"), ("2024-01-01", "2026-11-06")]

t0 = time.time()
out_dir = ROOT / "output"
report = out_dir / "index_study_report.txt"
tmp = out_dir / "index_study_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


# 1) 指数日线（Sina，含 2019-2023）
import akshare as ak  # noqa: E402

df = ak.stock_zh_index_daily(symbol=IDX)
df["date"] = pd.to_datetime(df["date"])
df = df.set_index("date").sort_index()
ret = df["close"].pct_change()
say(f"[1/3] 指数 {IDX}: {df.index.min():%Y-%m-%d} ~ {df.index.max():%Y-%m-%d} ({len(df)} 行)")

# 2) 宏观面板 + M1 regime + 冲击等级
panel_path = ROOT / "data" / "cache" / "macro_panel_20190101_20231231.pkl"
panel = pd.read_pickle(panel_path) if panel_path.exists() else pd.DataFrame()
if panel.empty:
    say("缺宏观面板缓存，先跑 run_macro_study_once.py")
    sys.exit(1)
regimes = regime_series(panel, shift_bars=1)
shock = shock_series(panel, index_ret=ret)
say(f"[2/3] regime 天数 {regimes.value_counts().to_dict()}")

lines = ["=" * 78, f"指数级重测（{IDX}）—— 含 2019-2023 危机段", "=" * 78]

for start, end in WINDOWS:
    mask = (ret.index >= pd.Timestamp(start)) & (ret.index <= pd.Timestamp(end))
    r = ret[mask]
    lines.append(f"\n### 区间 {start} ~ {end}（{len(r)} 个交易日）")

    st = regime_stats(r, regimes.reindex(r.index))
    if not st.empty:
        lines.append("\n[M1 分档] 次日指数收益")
        lines.append(st.to_string(index=False))

    # 关键：用【次日】收益做检验（当日收益与"是否下跌"同义反复，会得出假结论）
    ev = pd.DataFrame({"code": IDX, "date": r.index, "ret_1d": r.shift(-1).values})
    ev = ev.dropna(subset=["ret_1d"])
    perf = shock_performance(ev, shock["level"].reindex(r.index), horizon=1, n_perm=500)
    if not perf.empty:
        lines.append("\n[E 层] 次日指数收益（按冲击等级；已用 T+1 收益，避免同义反复）")
        lines.append(perf.to_string(index=False))

    # 危机/重大日明细（透明可查）
    lv = shock["level"].reindex(r.index)
    bad = r[lv.isin(["crisis", "major"])]
    if len(bad):
        lines.append("\n[crisis/major 日明细] 当日 → 次日")
        nxt_all = []
        for d in bad.index:
            nxt = r.index[r.index > d]
            nxt_v = r.loc[nxt[0]] if len(nxt) else float("nan")
            nxt_all.append((lv.loc[d], nxt_v))
            lines.append(f"  {d:%Y-%m-%d} lvl={lv.loc[d]:6s} 当日 {bad.loc[d]:+.2%} "
                         f"| 次日 {nxt_v:+.2%}")
        for lvl_name in ("crisis", "major"):
            vals = [v for k, v in nxt_all if k == lvl_name and v == v]
            if vals:
                lines.append(f"  -> {lvl_name} 次日均值 {sum(vals)/len(vals):+.2%} "
                             f"(n={len(vals)}, 上涨 {sum(1 for v in vals if v > 0)} 次)")

say(f"[3/3] 耗时 {time.time()-t0:.1f}s")
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("INDEX_REPORT_READY", flush=True)
