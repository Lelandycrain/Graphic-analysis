"""I5 验证：市场宽度（可回测）→ 未来收益；梯队结构（30 日快照）。

三个问题：
  A) **市场宽度**（上涨占比）→ 未来 5/20 日指数收益：普涨之后是继续还是分歧？
  B) **涨停家数 / 最高连板**（用缓存日线自算）→ 未来 5 日**涨停次日溢价**
  C) **梯队结构**（当前快照，涨停池只有最近 30 日）→ 只描述，不回测

口径：
  * 宽度用 600 只缓存日线自算（pct_chg 阈值按板块涨停幅度）
  * 标签一律 T+1 起（宽度是"当日广度"，不能解释当日收益）
输出：output/breadth_study_report.txt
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
from src.factors.breadth import (  # noqa: E402
    breadth_level,
    daily_breadth,
    format_breadth_line,
    ladder_structure,
)
from src.research.macro_regime_study import (  # noqa: E402
    limit_up_events,
    market_returns,
    permutation_p,
    welch_t,
)

START = os.environ.get("BS_START", "20240101")
END = os.environ.get("BS_END", "20261106")
LIMIT = int(os.environ.get("BS_LIMIT", "600"))
PERM = int(os.environ.get("BS_PERM", "500"))

t0 = time.time()
out_dir = ROOT / "output"
out_dir.mkdir(exist_ok=True)
report = out_dir / "breadth_study_report.txt"
tmp = out_dir / "breadth_study_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


# 1) 取日线
man = Path(os.environ.get("BS_MANIFEST", str(ROOT / "data" / "cache" / "universe_manifest.txt")))
codes = [c.strip() for c in man.read_text(encoding="utf-8").splitlines() if c.strip()]
if len(codes) > LIMIT:
    step = len(codes) / float(LIMIT)
    codes = [codes[int(i * step)] for i in range(LIMIT)]
bd = BulkDownloader(start_date=START, end_date=END, max_workers=1)
dm = {}
for c in codes:
    d = bd.load_cached(c)
    if d is not None and not d.empty:
        dm[c] = d
say(f"[1/4] 日线 {len(dm)} 只（{START}~{END}）")
if not dm:
    say("无数据，退出")
    sys.exit(1)

# 2) 宽度
say("[2/4] 自算市场宽度…")
br = daily_breadth(dm)
say(f"      {br.shape}  {br.index.min():%Y-%m-%d}~{br.index.max():%Y-%m-%d}")
if br.empty:
    say("宽度为空，退出")
    sys.exit(1)

mkt = market_returns(dm)
events = limit_up_events(dm, horizons=(1, 5))
say(f"[3/4] 全市场等权日收益 {len(mkt)} 日 / 涨停事件 {len(events)}")

lines = ["=" * 84, "I5 板块宽度与梯队验证", "=" * 84]
lines.append(f"样本：{len(dm)} 只 / {len(br)} 个交易日"
             f"（{br.index.min():%Y-%m-%d}~{br.index.max():%Y-%m-%d}）")
lines.append("宽度 = 当日上涨家数占比；标签 = T+1 起（不能用当日解释当日）")
lines.append("\n当前读数：" + format_breadth_line(
    breadth_level(float(br["advance_ratio"].iloc[-1]), float(br["zt_count"].iloc[-1])),
    {"n_1board": None} if False else None))

# A) 宽度 → 未来指数收益（**用累计收益**；不能用"日收益率相除"）
lines.append("\n### A) 市场宽度 → 未来指数（等权）收益")
cum = (1 + mkt.fillna(0)).cumprod()
for h in (5, 20):
    # T 日收盘信号 → T 到 T+h 的累计收益（不能用 shift(-h-1)/shift(-1)，那是把收益率当价格）
    fwd = cum.shift(-h) / cum - 1
    df = pd.DataFrame({"breadth": br["advance_ratio"], "fwd": fwd}).dropna()
    if len(df) < 100:
        lines.append(f"  T+{h}: 样本不足")
        continue
    ic = df["breadth"].corr(df["fwd"], method="spearman")
    hi = df.loc[df["breadth"] >= 0.60, "fwd"]
    lo = df.loc[df["breadth"] <= 0.40, "fwd"]
    mid = df.loc[(df["breadth"] > 0.40) & (df["breadth"] < 0.60), "fwd"]
    lines.append(f"\nT+{h}：IC={ic:+.3f}（n={len(df)}）")
    lines.append(f"  普涨(>=60%) {hi.mean():+.2%}（n={len(hi)}，胜率 {(hi > 0).mean():.1%}）")
    lines.append(f"  中性  {mid.mean():+.2%}（n={len(mid)}）")
    lines.append(f"  宽度窄(<=40%) {lo.mean():+.2%}（n={len(lo)}，胜率 {(lo > 0).mean():.1%}）")
    if len(hi) > 20 and len(lo) > 20:
        lines.append(f"  普涨−窄 = {hi.mean() - lo.mean():+.2%} | "
                     f"t={welch_t(hi.to_numpy(), lo.to_numpy()):.2f} "
                     f"p={permutation_p(hi.to_numpy(), lo.to_numpy(), n_perm=PERM):.4f}")

# B) 涨停家数 / 最高连板 → 涨停次日溢价
lines.append("\n### B) 涨停家数 / 最高连板 → 未来涨停接力（按当日宽度指标分档）")
for feat in ("zt_count", "max_board", "ladder_2plus"):
    for h in (1,):
        col = f"ret_{h}d"
        if col not in events.columns:
            continue
        ev = events.copy()
        ev["date"] = pd.to_datetime(ev["date"])
        ev["x"] = ev["date"].map(br[feat])
        ev = ev.dropna(subset=["x", col])
        if len(ev) < 200:
            continue
        hi_thr = ev["x"].quantile(0.8)
        lo_thr = ev["x"].quantile(0.2)
        a = ev.loc[ev["x"] >= hi_thr, col].to_numpy()
        b = ev.loc[ev["x"] <= lo_thr, col].to_numpy()
        # 按天聚合（cluster）
        ga = ev.loc[ev["x"] >= hi_thr].groupby("date")[col].mean().to_numpy()
        gb = ev.loc[ev["x"] <= lo_thr].groupby("date")[col].mean().to_numpy()
        lines.append(f"  {feat} T+{h}：高分组 {a.mean():+.2%}（n={len(a)}） vs "
                     f"低分组 {b.mean():+.2%}（n={len(b)}）| 差 {a.mean()-b.mean():+.2%} "
                     f"p={permutation_p(a, b, n_perm=PERM):.4f}")
        if len(ga) > 5 and len(gb) > 5:
            lines.append(f"      cluster（按天）：{ga.mean():+.2%}（{len(ga)} 天） vs "
                         f"{gb.mean():+.2%}（{len(gb)} 天）| 差 {ga.mean()-gb.mean():+.2%} "
                         f"p={permutation_p(ga, gb, n_perm=PERM):.4f}")

# C) 梯队结构快照（涨停池只有最近 30 日）
lines.append("\n### C) 梯队结构（**当前快照**：涨停池仅最近 30 个交易日，不可回测）")
try:
    import akshare as ak
    snap_dates = [d.strftime("%Y%m%d") for d in sorted(br.index)[-3:]]
    for ds in snap_dates:
        try:
            pool = ak.stock_zt_pool_em(date=ds)
        except Exception as e:  # noqa: BLE001
            lines.append(f"  {ds}: 获取失败 {type(e).__name__}")
            continue
        if pool is None or pool.empty:
            lines.append(f"  {ds}: 空（非交易日或超出 30 日窗口）")
            continue
        st = ladder_structure(pool)
        lines.append(f"  {ds}: 涨停 {st['n_total']} | 1板 {st['n_1board']} / 2板 {st['n_2board']}"
                     f" / 3板+ {st['n_3plus']} | 最高 {st['max_board']} 板 | "
                     f"高度占比 {st['ladder_ratio']:.1%}")
    lines.append("\n  → 该段**不可回测**（接口只给最近 30 日），只能作为当日结构描述")
except Exception as e:  # noqa: BLE001
    lines.append(f"  快照失败: {type(e).__name__}: {e}")

say(f"[4/4] 耗时 {time.time() - t0:.1f}s")
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("BREADTH_REPORT_READY", flush=True)

