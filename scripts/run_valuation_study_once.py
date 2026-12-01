"""I3 验证：估值分位是否预测收益？杠杆拥挤度是否与成交额拥挤度正交？

三个问题：
  A) 全 A PE/PB 分位 → 未来 1/3/6 月上证收益：低估值真的跑赢吗？（**短线是否有用**）
  B) 融资余额 20 日增速 / 分位 → 未来 5/20 日上证收益：加杠杆是看多还是过热？
  C) 杠杆拥挤度 与 I2 成交额拥挤度 的相关性（**防止重复计权**）

口径：
  * 估值是月频、月末值 → 标签取"下一个月起"的 1/3/6 月收益（不用当月）
  * 杠杆是日频 → 标签 T+1 起 5/20 日
  * 分位一律**滚动**（默认 60 期/250 日），无未来函数
输出：output/valuation_study_report.txt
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

from src.factors.valuation import (  # noqa: E402
    fetch_margin_balance,
    fetch_market_valuation,
    margin_heat,
    rolling_percentile,
    valuation_level,
)
from src.research.macro_regime_study import permutation_p, welch_t  # noqa: E402

PERM = int(os.environ.get("VS_PERM", "500"))
t0 = time.time()
out_dir = ROOT / "output"
out_dir.mkdir(exist_ok=True)
report = out_dir / "valuation_study_report.txt"
tmp = out_dir / "valuation_study_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


def rank_ic(x: pd.Series, y: pd.Series) -> float:
    df = pd.concat([x, y], axis=1).dropna()
    if len(df) < 20:
        return float("nan")
    return float(df.iloc[:, 0].corr(df.iloc[:, 1], method="spearman"))


# 上证指数（长历史，作为市场基准）
import akshare as ak  # noqa: E402

say("[1/4] 取上证指数…")
try:
    idx = ak.stock_zh_index_daily(symbol="sh000001")
    mkt = pd.DataFrame({
        "date": pd.to_datetime(idx["date"], errors="coerce"),
        "close": pd.to_numeric(idx["close"], errors="coerce"),
    }).dropna().set_index("date").sort_index()["close"]
except Exception as e:  # noqa: BLE001
    say(f"上证失败: {type(e).__name__}")
    sys.exit(1)
say(f"      {len(mkt)} 日（{mkt.index.min():%Y-%m-%d}~{mkt.index.max():%Y-%m-%d}）")

say("[2/4] 取全 A 估值（月频）…")
val = fetch_market_valuation()
if val is None or val.empty:
    say("估值不可用，退出")
    sys.exit(1)
say(f"      {val.shape}（{val.index.min():%Y-%m}~{val.index.max():%Y-%m}）")

lines = ["=" * 84, "I3 估值与拥挤度验证", "=" * 84]
lines.append("\n### A) 全 A 估值分位 → 未来市场收益（月频）")

# 月末估值 → 未来 1/3/6 月收益（用上证月末收盘）
m_close = mkt.resample("ME").last()
pe = pd.to_numeric(val.get("pe_ttm"), errors="coerce").dropna()
pb = pd.to_numeric(val.get("pb"), errors="coerce").dropna()
pe.index = pe.index + pd.offsets.MonthEnd(0)
pb.index = pb.index + pd.offsets.MonthEnd(0)
pe_pct = rolling_percentile(pe, 60)
pb_pct = rolling_percentile(pb, 60)

rows = []
for horizon, label in ((1, "1M"), (3, "3M"), (6, "6M")):
    # T 月末信号 → T 月末收盘买入 → 持有 h 个月（**不能用 shift(-1) 做分母**，否则 1M 恒为 0）
    fwd = m_close.shift(-horizon) / m_close - 1
    for name, s in (("PE分位", pe_pct), ("PB分位", pb_pct)):
        df = pd.DataFrame({"pct": s, "fwd": fwd}).dropna()
        if len(df) < 30:
            continue
        ic = df["pct"].corr(df["fwd"], method="spearman")
        hi = df.loc[df["pct"] >= 0.9, "fwd"]
        lo = df.loc[df["pct"] <= 0.1, "fwd"]
        mid = df.loc[(df["pct"] > 0.3) & (df["pct"] < 0.7), "fwd"]
        row = {"指标": name, "周期": label, "n": len(df),
               "IC": round(float(ic), 3),
               "极高90%": round(float(hi.mean()), 4) if len(hi) else None,
               "n_hi": int(len(hi)),
               "极低10%": round(float(lo.mean()), 4) if len(lo) else None,
               "n_lo": int(len(lo)),
               "中位": round(float(mid.mean()), 4) if len(mid) else None}
        if len(hi) > 3 and len(lo) > 3:
            row["t(高-低)"] = round(welch_t(hi.to_numpy(), lo.to_numpy()), 2)
            row["p"] = round(permutation_p(hi.to_numpy(), lo.to_numpy(), n_perm=PERM), 4)
        rows.append(row)

if rows:
    lines.append(pd.DataFrame(rows).to_string(index=False))
else:
    lines.append("（样本不足）")

lines.append("\n  当前读数：")
snap_level = valuation_level(float(pe_pct.iloc[-1]) if pd.notna(pe_pct.iloc[-1]) else None)
lines.append(f"    PE(TTM 中位) {pe.iloc[-1]:.2f}，5 年分位 {pe_pct.iloc[-1]:.0%} -> {snap_level['level']}")
lines.append(f"    PB(中位) {pb.iloc[-1]:.2f}，5 年分位 {pb_pct.iloc[-1]:.0%}")
lines.append(f"    {snap_level['text']}")

# ---------------------------------------------------------------- B) 杠杆
say("[3/4] 取融资余额（日频）…")
mg = fetch_margin_balance()
lines.append("\n### B) 杠杆拥挤度（融资余额）→ 未来 5/20 日上证收益")
if mg is None or mg.empty:
    lines.append("  （融资余额不可用）")
else:
    heat = margin_heat(mg, window=250, growth_win=20)
    say(f"      {len(mg)} 日（{mg.index.min():%Y-%m-%d}~{mg.index.max():%Y-%m-%d}）")
    daily = mkt.pct_change()
    rows_b = []
    for h in (5, 20):
        fwd_d = mkt.shift(-h - 1) / mkt.shift(-1) - 1
        for name, s in (("杠杆分位", heat["pct"]), ("杠杆增速20d", heat["growth"])):
            df = pd.DataFrame({"x": s, "fwd": fwd_d}).dropna()
            if len(df) < 100:
                continue
            ic = df["x"].corr(df["fwd"], method="spearman")
            hi = df.loc[df["x"] >= df["x"].quantile(0.9), "fwd"]
            lo = df.loc[df["x"] <= df["x"].quantile(0.1), "fwd"]
            mid = df.loc[(df["x"] > df["x"].quantile(0.3)) & (df["x"] < df["x"].quantile(0.7)), "fwd"]
            row = {"指标": name, "周期": f"T+{h}", "n": len(df), "IC": round(float(ic), 3),
                   "极高": round(float(hi.mean()), 4), "极低": round(float(lo.mean()), 4),
                   "中位": round(float(mid.mean()), 4)}
            row["t(高-低)"] = round(welch_t(hi.to_numpy(), lo.to_numpy()), 2)
            row["p"] = round(permutation_p(hi.to_numpy(), lo.to_numpy(), n_perm=PERM), 4)
            rows_b.append(row)
    lines.append(pd.DataFrame(rows_b).to_string(index=False))
    lines.append(f"\n  当前：融资余额 {mg['balance'].iloc[-1]/1e8:.0f} 亿，"
                 f"分位 {heat['pct'].iloc[-1]:.0%}，20 日增速 {heat['growth'].iloc[-1]:+.1%}")

# ---------------------------------------------------------------- C) 正交性
lines.append("\n### C) 与 I2 成交额拥挤度的正交性（防重复计权）")
try:
    ind_amt = None
    for nm in ("电池", "半导体"):
        try:
            raw = ak.stock_board_industry_index_ths(symbol=nm, start_date="20190101",
                                                    end_date="20261120")
            if raw is not None and not raw.empty:
                ind_amt = pd.DataFrame({
                    "date": pd.to_datetime(raw["日期"], errors="coerce"),
                    "amount": pd.to_numeric(raw.get("成交额"), errors="coerce"),
                }).dropna().set_index("date").sort_index()["amount"]
                lines.append(f"  用 {nm} 行业成交额作对照（{len(ind_amt)} 日）")
                break
        except Exception:  # noqa: BLE001
            continue
    if ind_amt is not None and mg is not None and not mg.empty:
        att = ind_amt / ind_amt.rolling(250, min_periods=20).mean()
        heat2 = margin_heat(mg)
        a_m = att.resample("ME").mean()
        b_m = heat2["growth"].resample("ME").last()
        j = pd.concat([a_m.rename("att"), b_m.rename("margin")], axis=1).dropna()
        if len(j) >= 12:
            lines.append(f"  月度对齐 n={len(j)}；"
                         f"corr(成交额拥挤度, 杠杆增速) = {j['att'].corr(j['margin']):+.3f}")
            r = float(j["att"].corr(j["margin"]))
            lines.append("  -> " + ("**不正交（|r|≥0.3）**，不可叠加，只能二选一"
                                    if abs(r) >= 0.3 else "基本正交，可同时观察"))
        else:
            lines.append("  （月度对齐样本不足）")
    else:
        lines.append("  （缺行业成交额或融资余额）")
except Exception as e:  # noqa: BLE001
    lines.append(f"  正交性检验失败: {type(e).__name__}: {e}")

say(f"[4/4] 耗时 {time.time() - t0:.1f}s")
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("VALUATION_REPORT_READY", flush=True)

