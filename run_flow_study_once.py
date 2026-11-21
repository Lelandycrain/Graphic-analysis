"""I6 验证：增量资金（北向 / 新发偏股基金 / 宽基 ETF 份额）→ 未来指数收益。

五个问题：
  A) **北向**（2015-01~2024-08-16，唯一有 10 年样本）20 日累计净买入 → 未来 5/20 日上证收益
  B) **新发偏股基金**（月度，2022-10 起）3 月合计 → 次月指数收益（样本小，只作方向）
  C) **宽基 ETF 份额**（月度，约 2 年）→ 次月指数收益（样本更小，只作方向）
  D) **正交性**：北向 vs I3 杠杆分位；宽基 ETF vs 新发基金（防止同一笔钱算两次）
  E) **假零检测**：stock_hsgt_fund_flow_summary_em 对北向返回 0.0 —— 证明必须剔除

口径纪律：
  * 标签一律 **T+1 起**（当日净买入与当日收益同义反复）
  * 分位一律**滚动**（rolling percentile），不使用全样本分位
  * 显著性：Welch t + 置换检验；样本 <30 直接标注"样本不足，不作结论"
输出：output/flow_study_report.txt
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

# 给 requests 全局加超时：东财/Sina 接口偶发永久挂起（实测多次），不加超时会阻塞整条流程
import requests  # noqa: E402

_orig_get = requests.get
_orig_sess_get = requests.Session.get


def _get(*a, **k):
    k.setdefault("timeout", 30)
    return _orig_get(*a, **k)


def _sess_get(self, *a, **k):
    k.setdefault("timeout", 30)
    return _orig_sess_get(self, *a, **k)


requests.get = _get
requests.Session.get = _sess_get

from src.factors.capital_flow import (  # noqa: E402
    fetch_etf_broad,
    fetch_fund_issuance,
    fetch_northbound,
    fund_issuance_features,
    northbound_flow,
)
from src.research.macro_regime_study import permutation_p, welch_t  # noqa: E402

PERM = int(os.environ.get("FL_PERM", "500"))
NB_END = os.environ.get("FL_NB_END", "20240816")   # 北向停披日之前
# 深股通接口在第 3 页挂起（东财限流）-> 默认只用沪股通作北向代理，见报告局限性
NB_SYMBOLS = tuple(s for s in os.environ.get("FL_NB_SYMBOLS", "沪股通").split(",") if s)

t0 = time.time()
out_dir = ROOT / "output"
out_dir.mkdir(exist_ok=True)
report = out_dir / "flow_study_report.txt"
tmp = out_dir / "flow_study_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


def dump(lines):
    tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
    os.replace(tmp, report)


header = ["=" * 88, "I6 增量资金验证", "=" * 88]
dump(header)

# ---------------------------------------------------------------------------
# 0) 指数日线（Sina，1990-2026）
# ---------------------------------------------------------------------------
import akshare as ak  # noqa: E402

IDX_CACHE = ROOT / "data" / "cache" / "index_sh000001.pkl"
close = None
if IDX_CACHE.exists():
    try:
        cached = pd.read_pickle(IDX_CACHE)
        close = pd.to_numeric(cached["close"], errors="coerce").dropna()
        say(f"[0] 上证指数（本地缓存）{close.index.min():%Y-%m-%d} ~ "
            f"{close.index.max():%Y-%m-%d}（{len(close)} 行）")
    except Exception as e:  # noqa: BLE001
        say(f"[0] 缓存读取失败: {type(e).__name__}")
        close = None

if close is None:
    for attempt in range(1, 4):
        try:
            idx = ak.stock_zh_index_daily(symbol="sh000001")
            idx["date"] = pd.to_datetime(idx["date"])
            idx = idx.set_index("date").sort_index()
            idx["close"] = pd.to_numeric(idx["close"], errors="coerce")
            close = idx["close"].dropna()
            idx.to_pickle(IDX_CACHE)
            say(f"[0] 上证指数（在线第 {attempt} 次）{close.index.min():%Y-%m-%d} ~ "
                f"{close.index.max():%Y-%m-%d}（{len(close)} 行）")
            break
        except Exception as e:  # noqa: BLE001
            say(f"[0] 第 {attempt} 次获取失败: {type(e).__name__}: {str(e)[:80]}")
            time.sleep(5)

if close is None:
    say("[0] 指数获取失败，退出")
    dump(header + ["指数获取失败，退出"])
    sys.exit(1)

cum_idx = close  # 价格序列，用于累计收益


def fwd_ret(dates: pd.Index, h: int) -> pd.Series:
    """从 T 日收盘到 T+h 个交易日的累计收益（T+1 起，避免同义反复）。"""
    pos = pd.Series(np.arange(len(cum_idx)), index=cum_idx.index)
    p0 = pos.reindex(dates)
    p1 = p0 + h
    vals = cum_idx.to_numpy()
    out = []
    for a, b in zip(p0.to_numpy(), p1.to_numpy()):
        if np.isnan(a) or np.isnan(b) or int(b) >= len(vals):
            out.append(np.nan)
        else:
            out.append(vals[int(b)] / vals[int(a)] - 1.0)
    return pd.Series(out, index=dates)


# ---------------------------------------------------------------------------
# A) 北向
# ---------------------------------------------------------------------------
lines = list(header)
lines.append("\n### A) 北向 20 日累计净买入 → 未来上证收益（**唯一 10 年样本**）")
nb = pd.DataFrame()
try:
    nb = fetch_northbound(symbols=NB_SYMBOLS)
except Exception as e:  # noqa: BLE001
    lines.append(f"  取数失败: {type(e).__name__}: {e}")
if not nb.empty:
    lines.append(f"  口径：{' + '.join(NB_SYMBOLS)}"
                 f"（深股通接口第 3 页挂起 → 未纳入，见局限）")
    lines.append(f"  样本：{nb.index.min():%Y-%m-%d} ~ {nb.index.max():%Y-%m-%d}"
                 f"（{len(nb)} 个有值交易日）")
    nf = northbound_flow(nb)
    nf = nf.loc[:pd.Timestamp(NB_END)] if len(nf) else nf
    lines.append(f"  回测区间截到停披前：{NB_END}")
    if not nf.empty:
        for h in (5, 20):
            fwd = fwd_ret(nf.index, h)
            df = pd.DataFrame({"cum": nf["cum"], "pct": nf["pct"], "fwd": fwd}).dropna()
            if len(df) < 60:
                lines.append(f"  T+{h}: 样本不足（n={len(df)}）")
                continue
            ic = df["cum"].corr(df["fwd"], method="spearman")
            hi = df.loc[df["pct"] >= 0.8, "fwd"]
            lo = df.loc[df["pct"] <= 0.2, "fwd"]
            mid = df.loc[(df["pct"] > 0.2) & (df["pct"] < 0.8), "fwd"]
            lines.append(f"\n  T+{h}：IC(20日累计, 分位)={ic:+.3f}（n={len(df)}）")
            lines.append(f"    高流入(分位>=80%) {hi.mean():+.2%}"
                         f"（n={len(hi)}，胜率 {(hi > 0).mean():.1%}）")
            lines.append(f"    中性            {mid.mean():+.2%}（n={len(mid)}）")
            lines.append(f"    高流出(分位<=20%) {lo.mean():+.2%}"
                         f"（n={len(lo)}，胜率 {(lo > 0).mean():.1%}）")
            if len(hi) > 20 and len(lo) > 20:
                lines.append(f"    高流入−高流出 = {hi.mean() - lo.mean():+.2%} | "
                             f"t={welch_t(hi.to_numpy(), lo.to_numpy()):.2f} "
                             f"p={permutation_p(hi.to_numpy(), lo.to_numpy(), n_perm=PERM):.4f}")
        # 绝对额分档（不依赖分位）
        lines.append("\n  绝对额分档（20 日累计净买入，亿元）：")
        for lo_, hi_ in ((-np.inf, -300), (-300, -100), (-100, 100), (100, 300), (300, np.inf)):
            sub = nf.loc[(nf["cum"] >= lo_) & (nf["cum"] < hi_), "cum"]
            if len(sub) < 20:
                continue
            fwd = fwd_ret(sub.index, 5)
            v = fwd.dropna()
            lines.append(f"    [{lo_:+.0f}, {hi_:+.0f}) 亿：n={len(v)}，"
                         f"T+5 {v.mean():+.2%}（胜率 {(v > 0).mean():.1%}）")
    dump(lines)
else:
    lines.append("  北向数据为空")
    dump(lines)


# ---------------------------------------------------------------------------
# B) 新发偏股基金（月度）
# ---------------------------------------------------------------------------
lines.append("\n### B) 新发偏股基金（月度，2022-10 起）3 月合计 → 次月指数收益")
issue = pd.Series(dtype=float)
try:
    issue = fetch_fund_issuance()
except Exception as e:  # noqa: BLE001
    lines.append(f"  取数失败: {type(e).__name__}: {e}")
if issue is not None and not issue.empty:
    ff = fund_issuance_features(issue)
    lines.append(f"  样本：{ff.index.min():%Y-%m} ~ {ff.index.max():%Y-%m}（{len(ff)} 个月）")
    # 月度收盘：取每月最后一个交易日的收盘
    mclose = cum_idx.resample("ME").last().dropna()
    mret_next = mclose.pct_change().shift(-1)     # 次月收益
    m3 = mclose.pct_change(3)                     # 后 3 月收益（与 3 月发行窗口对齐）
    df = pd.DataFrame({"cum": ff["cum"], "pct": ff["pct"],
                       "r1": mret_next.reindex(ff.index), "r3": m3.reindex(ff.index)}).dropna(subset=["cum", "r1"])
    if len(df) >= 12:
        lines.append(f"  有效样本 {len(df)} 个月（**<30，只作方向，不做显著性结论**）")
        lines.append(f"  corr(3月发行, 次月收益) = {df['cum'].corr(df['r1']):+.3f}")
        hi = df.loc[df["pct"] >= 0.7, "r1"]
        lo = df.loc[df["pct"] <= 0.3, "r1"]
        lines.append(f"    发行分位>=70%：次月 {hi.mean():+.2%}（n={len(hi)}）")
        lines.append(f"    发行分位<=30%：次月 {lo.mean():+.2%}（n={len(lo)}）")
        if len(hi) > 2 and len(lo) > 2:
            lines.append(f"    差 {hi.mean() - lo.mean():+.2%} | "
                         f"t={welch_t(hi.to_numpy(), lo.to_numpy()):.2f}（**样本过小，仅供参考**）")
        lines.append("  最近 6 个月（发行规模亿元 / 3 月合计）：")
        for d, row in ff.tail(6).iterrows():
            lines.append(f"    {d:%Y-%m}: {row['issue_yi']:.1f} / 3月合计 {row['cum']:.1f}")
    else:
        lines.append(f"  有效样本仅 {len(df)} 个月，无法检验")
else:
    lines.append("  新发基金数据为空")
dump(lines)

# ---------------------------------------------------------------------------
# C) 宽基 ETF 份额（月度）
# ---------------------------------------------------------------------------
lines.append("\n### C) 宽基 ETF（510300/510500/510050/512100）合计份额 → 次月指数收益")
share = pd.DataFrame()
try:
    share = fetch_etf_broad(months=30)
except Exception as e:  # noqa: BLE001
    lines.append(f"  取数失败: {type(e).__name__}: {e}")
if share is not None and not share.empty:
    from src.factors.capital_flow import etf_broad_features  # noqa: E402

    ef = etf_broad_features(share)
    lines.append(f"  样本：{ef.index.min():%Y-%m-%d} ~ {ef.index.max():%Y-%m-%d}"
                 f"（{len(ef)} 个月末采样）")
    mclose = cum_idx.resample("ME").last().dropna()
    mret_next = mclose.pct_change().shift(-1)
    df = pd.DataFrame({"chg": ef["chg_1m"],
                       "r1": mret_next.reindex(ef.index.normalize())}).dropna()
    if len(df) >= 12:
        lines.append(f"  有效样本 {len(df)} 个月（**<30，只作方向**）")
        lines.append(f"  corr(份额月度增速, 次月收益) = {df['chg'].corr(df['r1']):+.3f}")
        hi = df.loc[df["chg"] >= 0.02, "r1"]
        lo = df.loc[df["chg"] <= -0.02, "r1"]
        lines.append(f"    份额 +2% 以上：次月 {hi.mean():+.2%}（n={len(hi)}）")
        lines.append(f"    份额 −2% 以下：次月 {lo.mean():+.2%}（n={len(lo)}）")
    else:
        lines.append(f"  有效样本仅 {len(df)} 个月，无法检验")
    lines.append("  最近 6 个月（合计份额/份，月度增速）：")
    for d, row in ef.tail(6).iterrows():
        ch = row["chg_1m"]
        lines.append(f"    {d:%Y-%m-%d}: {row['share'] / 1e8:.1f} 亿份 / "
                     f"{'n/a' if pd.isna(ch) else f'{ch:+.1%}'}")
else:
    lines.append("  宽基 ETF 份额为空")
dump(lines)


# ---------------------------------------------------------------------------
# D) 正交性（防止同一笔钱被算两次）
# ---------------------------------------------------------------------------
lines.append("\n### D) 正交性检验（与 I3 杠杆、I2 板块 ETF）")
try:
    from src.factors.valuation import fetch_margin_balance, margin_heat  # noqa: E402

    mg = fetch_margin_balance()
    if mg is not None and not mg.empty:
        mh = margin_heat(mg)
        # 日频 → 月末
        mp = mh["pct"].resample("ME").last().dropna()
        lines.append(f"  I3 杠杆分位：{mp.index.min():%Y-%m} ~ {mp.index.max():%Y-%m}"
                     f"（{len(mp)} 个月）")
        if not nb.empty:
            nf_all = northbound_flow(nb)
            nc = nf_all["cum"].resample("ME").last().dropna()
            both = pd.concat([nc.rename("north"), mp.rename("margin")], axis=1).dropna()
            if len(both) >= 12:
                lines.append(f"  corr(北向20日累计, 杠杆分位) = "
                             f"{both['north'].corr(both['margin']):+.3f}"
                             f"（月度重叠 n={len(both)}）→ "
                             f"{'正交，可并用' if abs(both['north'].corr(both['margin'])) < 0.4 else '不正交，需择一'}")
        if issue is not None and not issue.empty:
            ff2 = fund_issuance_features(issue)
            both2 = pd.concat([ff2["cum"].rename("fund"), mp.rename("margin")],
                              axis=1).dropna()
            if len(both2) >= 12:
                lines.append(f"  corr(新发基金3月合计, 杠杆分位) = "
                             f"{both2['fund'].corr(both2['margin']):+.3f}"
                             f"（n={len(both2)}）")
    else:
        lines.append("  杠杆数据为空（跳过）")
except Exception as e:  # noqa: BLE001
    lines.append(f"  杠杆正交性失败: {type(e).__name__}: {e}")

if (share is not None and not share.empty and issue is not None and not issue.empty):
    try:
        ef2 = etf_broad_features(share)
        ff3 = fund_issuance_features(issue)
        a = ef2["chg_1m"].resample("ME").last().dropna()
        b = ff3["cum"].resample("ME").last().dropna()
        both3 = pd.concat([a.rename("etf"), b.rename("fund")], axis=1).dropna()
        if len(both3) >= 8:
            r = both3["etf"].corr(both3["fund"])
            lines.append(f"  corr(宽基ETF份额增速, 新发基金3月合计) = {r:+.3f}"
                         f"（n={len(both3)}）→ "
                         f"{'正交，可并用' if abs(r) < 0.4 else '不正交，需择一'}")
    except Exception as e:  # noqa: BLE001
        lines.append(f"  ETF×基金正交性失败: {type(e).__name__}")
dump(lines)

# ---------------------------------------------------------------------------
# E) 假零检测（北向 summary 接口返回 0.0）
# ---------------------------------------------------------------------------
lines.append("\n### E) 假零检测：stock_hsgt_fund_flow_summary_em 的北向净买额")
try:
    sm = ak.stock_hsgt_fund_flow_summary_em()
    if sm is not None and not sm.empty and "资金方向" in sm.columns:
        north_rows = sm.loc[sm["资金方向"] == "北向"]
        vals = pd.to_numeric(north_rows.get("成交净买额"), errors="coerce").dropna()
        lines.append(f"  北向行数 {len(north_rows)}，成交净买额 = {list(vals)}")
        if len(vals) and (vals == 0).all():
            lines.append("  → **全部为 0.0：这是\"停止披露\"的假零，不是\"零流入\"**")
            lines.append("     实盘绝不能用该接口判断北向方向；I6 已改为只用"
                         " stock_hsgt_hist_em 的历史段（≤2024-08-16）")
        else:
            lines.append("  → 有非零值，可正常使用（若未来恢复披露）")
    else:
        lines.append("  接口返回空/字段变化")
except Exception as e:  # noqa: BLE001
    lines.append(f"  检测失败: {type(e).__name__}: {e}")

# 当前读数
lines.append("\n### F) 当前读数（I6 四档）")
try:
    from src.factors.capital_flow import flow_snapshot, format_flow_line  # noqa: E402

    snap = flow_snapshot(months=30)
    lines.append("  " + format_flow_line(snap))
    lines.append(f"  level={snap.get('level')} score={snap.get('score')} "
                 f"cap_mult={snap.get('cap_mult')} live={snap.get('live_available')}")
    if snap.get("reasons"):
        lines.append("  reasons: " + " | ".join(snap["reasons"]))
    lines.append(f"  → {snap.get('text')}")
    lines.append(f"  动作：{snap.get('actions')} ｜ 最长持有 {snap.get('max_hold_days')} 日"
                 f" ｜ 隔夜 {snap.get('overnight')} ｜ 接力 {snap.get('relay')}")
except Exception as e:  # noqa: BLE001
    lines.append(f"  快照失败: {type(e).__name__}: {e}")

say(f"[done] 耗时 {time.time() - t0:.1f}s")
dump(lines)
print("FLOW_REPORT_READY", flush=True)
