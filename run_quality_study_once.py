"""C1 验证：盈利质量/护城河 对**短线**到底有没有用。

两个问题：
  A) **业绩预告事件**（大样本）：预告为负（预减/首亏/增亏）vs 为预增/略增
     → 公告后 T+1/T+5/T+10 收益差（**按公告日 cluster**，因为同一天会集中公告）
  B) **护城河静态分档**（子样本）：A/B/C/D 四档的**日均收益**与**5 日收益**
     → 检验"高质量股短线是否更好"（按日 cluster，避免横截面相关放大显著性）
  C) 当前读数：几只代表股的 moat 档位 + 一行日报

口径纪律：
  * 事件日 = **公告日期**（不是报告期）；收益从公告日的**下一个交易日**起算
  * 同一 (股票, 公告日) 只算一次（`parse_forecasts` 已去重，优先归母净利润）
  * 横截面/同日多股 → 一律 **按日聚合后再比较**
输出：output/quality_study_report.txt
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

import requests  # noqa: E402

_og, _osg = requests.get, requests.Session.get


def _g(*a, **k):
    k.setdefault("timeout", 25)
    return _og(*a, **k)


def _sg(self, *a, **k):
    k.setdefault("timeout", 25)
    return _osg(self, *a, **k)


requests.get = _g
requests.Session.get = _sg

import akshare as ak  # noqa: E402

from src.data.bulk import BulkDownloader  # noqa: E402
from src.factors.fundamental import (  # noqa: E402
    fetch_financials,
    format_quality_line,
    moat_metrics,
    moat_score,
    parse_forecasts,
)
from src.research.macro_regime_study import permutation_p, welch_t  # noqa: E402

_FC_DIR = ROOT / "data" / "cache" / "forecast"
_QL_FILE = _FC_DIR / "quarters.txt"


def _quarters():
    """季度清单优先级：环境变量 > 缓存目录下的 quarters.txt（只含已抓到的）> 默认全量。"""
    env = os.environ.get("QL_QUARTERS")
    if env:
        return [x.strip() for x in env.split(",") if x.strip()]
    if _QL_FILE.exists():
        got = [x.strip() for x in _QL_FILE.read_text(encoding="utf-8").splitlines() if x.strip()]
        if got:
            return got
    return ["20240331", "20240630", "20240930", "20241231", "20250331",
            "20250630", "20250930", "20251231", "20260331", "20260630", "20260930"]


QUARTERS = _quarters()
LIMIT = int(os.environ.get("QL_LIMIT", "600"))
FIN_N = int(os.environ.get("QL_FIN_N", "80"))
PERM = int(os.environ.get("QL_PERM", "500"))
START = os.environ.get("QL_START", "20240101")
END = os.environ.get("QL_END", "20261120")

t0 = time.time()
out_dir = ROOT / "output"
out_dir.mkdir(exist_ok=True)
report = out_dir / "quality_study_report.txt"
tmp = report.with_suffix(".tmp")
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


def dump(lines):
    tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
    os.replace(tmp, report)


header = ["=" * 90, "C1 盈利质量 / 护城河 —— 对短线到底有没有用", "=" * 90]

# ---------------------------------------------------------------------------
# 1) 日线（600 只缓存）
# ---------------------------------------------------------------------------
man = ROOT / "data" / "cache" / "universe_manifest.txt"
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
dump(header + [f"日线 {len(dm)} 只"])
if not dm:
    sys.exit(1)

from src.data.cleaner import standardize_daily  # noqa: E402


def bars(raw):
    d = standardize_daily(raw)
    if d.empty or "date" not in d.columns or "close" not in d.columns:
        return None
    idx = pd.DatetimeIndex(pd.to_datetime(d["date"]))
    # 关键：用 to_numpy() 赋值。直接赋 Series 会按"原 RangeIndex"对齐 -> 全 NaN
    out = pd.DataFrame({
        "close": pd.to_numeric(d["close"], errors="coerce").to_numpy(),
        "pct": pd.to_numeric(d.get("pct_chg"), errors="coerce").to_numpy()
        if "pct_chg" in d.columns else np.nan,
    }, index=idx)
    out = out.sort_index()
    if out["pct"].isna().all():
        out["pct"] = out["close"].pct_change() * 100.0
    return out.dropna(subset=["close"])


BARS = {c: bars(raw) for c, raw in dm.items()}
BARS = {c: b for c, b in BARS.items() if b is not None and len(b) > 60}
say(f"      有效日线 {len(BARS)} 只")
dump(header + [f"日线 {len(BARS)} 只"])


def fwd_stats(code: str, date: pd.Timestamp, horizons=(1, 5, 10)):
    """从**公告日收盘**起算的 h 个交易日收益（%）。

    事件在公告日盘后，所以 T+1 收益 = close[D+1]/close[D] − 1：
    基准必须取 `pos-1`（公告日当天），取 `pos` 会让 h=1 恒等于 0。
    """
    b = BARS.get(code)
    if b is None:
        return {}
    idx = b.index
    pos = idx.searchsorted(date, side="right")      # 严格大于 date -> 下一交易日
    out = {}
    for h in horizons:
        j = pos + h - 1
        if pos <= 0 or pos >= len(idx) or j >= len(idx):
            out[h] = np.nan
            continue
        c0, c1 = b["close"].iloc[pos - 1], b["close"].iloc[j]
        out[h] = (c1 / c0 - 1.0) * 100.0 if c0 else np.nan
    return out


# ---------------------------------------------------------------------------
# A) 业绩预告事件研究（大样本）
# ---------------------------------------------------------------------------
lines = list(header)
lines.append("\n### A) 业绩预告事件：预告为负 vs 为预增，公告后收益")
fc_dir = ROOT / "data" / "cache" / "forecast"
fc_dir.mkdir(parents=True, exist_ok=True)
lines.append(f"  季度清单：{QUARTERS}")
frames = []
for q in QUARTERS:
    p = fc_dir / f"{q}.pkl"
    d = None
    if p.exists():
        try:
            d = pd.read_pickle(p)
        except Exception:  # noqa: BLE001
            d = None
    if d is None:
        try:
            d = ak.stock_yjyg_em(date=q)
        except Exception as e:  # noqa: BLE001
            lines.append(f"  {q}: 取数失败 {type(e).__name__}")
            d = None
        if d is not None and not d.empty:
            try:
                d.to_pickle(p)
            except Exception:  # noqa: BLE001
                pass
    if d is not None and not d.empty:
        d = d.copy()
        d["_q"] = q
        frames.append(d)
    say(f"[2/4] 预告 {q}: {0 if d is None else len(d)} 行")
    dump(lines + [f"预告 {q}: {0 if d is None else len(d)} 行"])

if not frames:
    lines.append("  无预告数据，跳过 A")
else:
    fc = parse_forecasts(pd.concat(frames, ignore_index=True))
    lines.append(f"  合并去重后事件（股票×公告日）：**{len(fc)}**"
                 f"（{fc['date'].min():%Y-%m-%d} ~ {fc['date'].max():%Y-%m-%d}）")
    lines.append(f"  类型分布：{fc['group'].value_counts().to_dict()}")
    sub = fc[fc["code"].isin(BARS.keys())].copy()
    lines.append(f"  其中在日线样本内：{len(sub)} 个事件")
    rows = []
    for _, r in sub.iterrows():
        st = fwd_stats(r["code"], r["date"])
        if not st:
            continue
        rows.append({"date": r["date"], "code": r["code"], "group": r["group"],
                     "ftype": r["ftype"], "chg_pct": r["chg_pct"],
                     **{f"r{h}": st.get(h) for h in (1, 5, 10)}})
    ev = pd.DataFrame(rows)
    if ev.empty:
        lines.append("  可对齐事件为 0，跳过")
    else:
        lines.append(f"  可计算收益的事件：{len(ev)}")
        for h in (1, 5, 10):
            col = f"r{h}"
            lines.append(f"\n  T+{h}：")
            for g in ("bad", "neutral", "good"):
                s = ev.loc[ev["group"] == g, col].dropna()
                if len(s) < 10:
                    continue
                lines.append(f"    {g:8s} n={len(s):5d}  均值 {s.mean():+7.2f}%  "
                             f"中位 {s.median():+6.2f}%  胜率 {(s > 0).mean():5.1%}")
            a = ev.loc[ev["group"] == "bad", col].dropna().to_numpy()
            b = ev.loc[ev["group"] == "good", col].dropna().to_numpy()
            if len(a) > 10 and len(b) > 10:
                lines.append(f"    bad−good = {a.mean() - b.mean():+.2f}% | "
                             f"t={welch_t(a, b):+.2f} p={permutation_p(a, b, n_perm=PERM):.4f}")
                # cluster：按公告日聚合
                ga = ev.loc[ev["group"] == "bad"].groupby("date")[col].mean().dropna().to_numpy()
                gb = ev.loc[ev["group"] == "good"].groupby("date")[col].mean().dropna().to_numpy()
                if len(ga) > 5 and len(gb) > 5:
                    lines.append(f"    cluster(按公告日)：bad {ga.mean():+.2f}%（{len(ga)} 天） vs "
                                 f"good {gb.mean():+.2f}%（{len(gb)} 天）| 差 "
                                 f"{ga.mean() - gb.mean():+.2f}% "
                                 f"p={permutation_p(ga, gb, n_perm=PERM):.4f}")
    dump(lines)


# ---------------------------------------------------------------------------
# B) 护城河静态分档 → 短线收益（子样本）
# ---------------------------------------------------------------------------
lines.append("\n### B) 护城河 A/B/C/D 分档 → 短线收益（子样本，按日 cluster）")
moat: dict = {}
fin_codes: list = []
if FIN_N <= 0:
    lines.append("  已跳过（QL_FIN_N=0）：财务接口 ~1.7s/只，本次先只看事件层")
else:
    fin_codes = list(BARS.keys())
    if len(fin_codes) > FIN_N:
        step = len(fin_codes) / float(FIN_N)
        fin_codes = [fin_codes[int(i * step)] for i in range(FIN_N)]
    say(f"[3/4] 取财务指标 {len(fin_codes)} 只（首次约 2s/只，之后走缓存）")

for i, c in enumerate(fin_codes, 1):
    try:
        fin = fetch_financials(c)
    except Exception as e:  # noqa: BLE001
        lines.append(f"  {c}: {type(e).__name__}")
        continue
    if fin is None or fin.empty:
        continue
    moat[c] = moat_score(moat_metrics(fin))
    if i % 10 == 0:
        say(f"      {i}/{len(fin_codes)}")
        dump(lines + [f"财务进度 {i}/{len(fin_codes)}"])
lines.append(f"  取得有效财务：{len(moat)} 只")
dist = pd.Series([v["level"] for v in moat.values()]).value_counts().to_dict()
lines.append(f"  档位分布：{dist}")

if len(moat) >= 20:
    pct = pd.DataFrame({c: BARS[c]["pct"] for c in moat if c in BARS}).sort_index()
    pct = pct.loc[(pct.index >= pd.Timestamp(START)) & (pct.index <= pd.Timestamp(END))]
    groups = {}
    for lv in ("A", "B", "C", "D"):
        cs = [c for c, v in moat.items() if v["level"] == lv and c in pct.columns]
        if cs:
            groups[lv] = pct[cs].mean(axis=1).dropna()
    lines.append(f"  各组股票数：" + "，".join(f"{k}={len([c for c, v in moat.items() if v['level'] == k])}" for k in groups))
    lines.append("\n  日均收益（%）：")
    for lv, s in groups.items():
        f5 = (s.rolling(5).sum() / 5)     # 平滑，避免单日噪声
        lines.append(f"    {lv}: 日 {s.mean():+.3f}%（{len(s)} 天，胜率 {(s > 0).mean():.1%}）"
                     f" ｜ 5 日均 {f5.mean():+.3f}%")
    if "A" in groups and "D" in groups:
        a, d = groups["A"].to_numpy(), groups["D"].to_numpy()
        n = min(len(a), len(d))
        lines.append(f"\n    A − D = {a.mean() - d.mean():+.3f}%/日 | "
                     f"t={welch_t(a, d):+.2f} p={permutation_p(a, d, n_perm=PERM):.4f}")
        # 5 日累计口径
        ra = (1 + groups["A"] / 100).cumprod()
        rd = (1 + groups["D"] / 100).cumprod()
        f5a = (ra.shift(-5) / ra - 1).dropna() * 100
        f5d = (rd.shift(-5) / rd - 1).dropna() * 100
        lines.append(f"    A 未来 5 日 {f5a.mean():+.2f}% vs D {f5d.mean():+.2f}% | "
                     f"差 {f5a.mean() - f5d.mean():+.2f}% "
                     f"p={permutation_p(f5a.to_numpy(), f5d.to_numpy(), n_perm=PERM):.4f}")
    # 与涨停/大涨的关系：A/D 组出现 pct>=9.5% 的频率
    lines.append("\n  极端上涨日（pct>=9.5%）出现频率：")
    for lv in groups:
        cs = [c for c, x in moat.items() if x["level"] == lv and c in pct.columns]
        if not cs:
            continue
        hit = (pct[cs] >= 9.5).to_numpy().mean()
        lines.append(f"    {lv}: {hit:.3%}（{len(cs)} 只）")
dump(lines)

# ---------------------------------------------------------------------------
# C) 当前读数
# ---------------------------------------------------------------------------
lines.append("\n### C) 当前读数（代表股）")
demo = ["600519", "300750", "000001", "601318", "002594"]
demo = [c for c in demo if c in moat] or list(moat.keys())[:5]
for c in demo:
    r = moat[c]
    lines.append(f"  {c}: " + format_quality_line(r))
    if r.get("reasons"):
        lines.append(f"        原因：{'；'.join(r['reasons'])}")
lines.append("\n  解读：`hold_as_core=True` 的（A/B）才允许做中线底仓；"
             "D 档**禁止做底仓**，只允许做事件/情绪驱动，且不隔夜。")

say(f"[4/4] 耗时 {time.time() - t0:.1f}s")
dump(lines)
print("QUALITY_REPORT_READY", flush=True)
