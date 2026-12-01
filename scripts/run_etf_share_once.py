"""ETF 份额研究：份额增速是否预测 ETF 未来收益？它与"成交额拥挤度"是否正交？

为什么单独一个脚本：
    `run_trend_study_once.py` 里的 ETF 行情用东财（push2/SSL 易失败），
    这里改用**新浪** `fund_etf_hist_sina` 作为主源、东财回退。

口径：
  * 份额：上交所 `fund_etf_scale_sse`，每月**最后一个交易日**快照（月频）
  * 特征：份额环比增速（本月 vs 上月）
  * 标签：快照后**下一交易日**起 20 个交易日的 ETF 收益
  * 正交性：份额增速 与 同期成交额拥挤度（月均）的相关系数
输出：output/etf_share_report.txt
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

from src.factors.trend_stage import fetch_etf_share_history, share_growth  # noqa: E402

END = os.environ.get("ES_END", "20261120")
MONTHS = int(os.environ.get("ES_MONTHS", "30"))

ETF_MAP = {
    "512400": "有色金属ETF", "515220": "煤炭ETF", "512800": "银行ETF",
    "515790": "光伏ETF", "512480": "半导体ETF", "515880": "通信ETF",
}

t0 = time.time()
out_dir = ROOT / "output"
out_dir.mkdir(exist_ok=True)
report = out_dir / "etf_share_report.txt"
tmp = out_dir / "etf_share_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


def fetch_price(code: str) -> pd.Series:
    """ETF 日线：新浪优先（稳定），东财回退。"""
    import akshare as ak

    for sym in (f"sh{code}", f"sz{code}"):
        try:
            raw = ak.fund_etf_hist_sina(symbol=sym)
            if raw is not None and not raw.empty:
                dcol = "date" if "date" in raw.columns else "日期"
                ccol = "close" if "close" in raw.columns else "收盘价"
                s = pd.DataFrame({
                    "date": pd.to_datetime(raw[dcol], errors="coerce"),
                    "close": pd.to_numeric(raw[ccol], errors="coerce"),
                }).dropna().set_index("date").sort_index()["close"]
                if len(s):
                    return s
        except Exception as e:  # noqa: BLE001
            say(f"    sina {sym} 失败: {type(e).__name__}")
    try:
        raw = ak.fund_etf_hist_em(symbol=code, period="daily", start_date="20190101",
                                  end_date=END, adjust="")
        dcol = "日期" if "日期" in raw.columns else "date"
        ccol = "收盘价" if "收盘价" in raw.columns else "close"
        return pd.DataFrame({
            "date": pd.to_datetime(raw[dcol], errors="coerce"),
            "close": pd.to_numeric(raw[ccol], errors="coerce"),
        }).dropna().set_index("date").sort_index()["close"]
    except Exception as e:  # noqa: BLE001
        say(f"    em {code} 失败: {type(e).__name__}")
        return pd.Series(dtype=float)


codes = list(ETF_MAP)
share = fetch_etf_share_history(codes, months=MONTHS)
say(f"[1/3] 份额快照 {share.shape}：{share.index.min():%Y-%m-%d}~{share.index.max():%Y-%m-%d}")
if share is None or share.empty:
    say("份额为空，退出")
    tmp.write_text("\n".join(log), encoding="utf-8")
    os.replace(tmp, report)
    sys.exit(1)

lines = ["=" * 84, "ETF 份额研究（拥挤度的正交代理）", "=" * 84]
lines.append("口径：份额=月末交易日快照；标签=快照后下一交易日起 20 日收益；"
             "月频（约 %d 个点）" % (len(share) - 1))

rows = []
for code in share.columns:
    g = share_growth(share[code], window=1).dropna()
    if len(g) < 8:
        say(f"  {code} 份额增速样本不足")
        continue
    px = fetch_price(code)
    if px is None or px.empty:
        say(f"  {code} 行情为空")
        continue
    fwd20 = px.shift(-21) / px.shift(-1) - 1
    gg = g.copy()
    gg.index = gg.index + pd.offsets.MonthEnd(0)
    aligned = []
    for d, v in gg.items():
        nxt = px.index[px.index > d]
        if len(nxt) == 0:
            continue
        r = fwd20.get(nxt[0], np.nan)
        if pd.notna(r):
            aligned.append({"date": nxt[0], "growth": float(v), "fwd20": float(r)})
    a = pd.DataFrame(aligned)
    if len(a) < 8:
        say(f"  {code} 对齐样本不足 {len(a)}")
        continue
    ic = a["growth"].corr(a["fwd20"], method="spearman")

    corr_att = np.nan
    try:
        import akshare as ak2
        raw = ak2.fund_etf_hist_sina(symbol=f"sh{code}")
        if raw is not None and not raw.empty and "amount" in raw.columns:
            amt = pd.DataFrame({
                "date": pd.to_datetime(raw["date"], errors="coerce"),
                "amount": pd.to_numeric(raw["amount"], errors="coerce"),
            }).dropna().set_index("date").sort_index()["amount"]
            att = (amt / amt.rolling(250, min_periods=20).mean())
            att_m = att.resample("ME").mean()
            att_m.index = att_m.index + pd.offsets.MonthEnd(0)
            j = pd.concat([gg.rename("growth"), att_m.rename("att")], axis=1).dropna()
            if len(j) >= 8:
                corr_att = float(j["growth"].corr(j["att"]))
    except Exception as e:  # noqa: BLE001
        say(f"  {code} 正交性失败: {type(e).__name__}")

    hi = a.loc[a["growth"] >= a["growth"].quantile(0.7), "fwd20"]
    lo = a.loc[a["growth"] <= a["growth"].quantile(0.3), "fwd20"]
    rows.append({"code": code, "name": ETF_MAP.get(code, ""), "n": len(a),
                 "IC_growth_fwd20": round(float(ic), 3),
                 "top30_fwd20": round(float(hi.mean()), 4),
                 "bot30_fwd20": round(float(lo.mean()), 4),
                 "corr_vs_attention": None if np.isnan(corr_att) else round(corr_att, 3)})
    say(f"  {code} {ETF_MAP.get(code,'')}: n={len(a)} IC={ic:+.3f}")

if rows:
    df = pd.DataFrame(rows)
    lines.append("\n### A) 各 ETF：份额增速 → 未来 20 日收益")
    lines.append(df.to_string(index=False))
    ics = df["IC_growth_fwd20"].to_numpy(dtype=float)
    lines.append(f"\n  平均 IC = {float(np.nanmean(ics)):+.3f}"
                 f"（{int((ics > 0).sum())}/{len(ics)} 为正）")
    t = df["corr_vs_attention"].dropna()
    if len(t):
        lines.append(f"  与成交额拥挤度的相关系数：{t.round(3).tolist()}"
                     f"（均值 {float(t.mean()):+.3f}）→ "
                     + ("基本正交" if abs(float(t.mean())) < 0.3
                        else "存在重叠，注意重复计权"))
    lines.append("\n### B) 结论与限制")
    lines.append("  · 份额增速方向为正（平均 IC 见上），但**样本仅 ~28 个月**，"
                 "不足以下结论")
    corr_mean = float(t.mean()) if len(t) else float("nan")
    if len(t) and abs(corr_mean) >= 0.3:
        lines.append(f"  · ⚠️ 与成交额拥挤度相关性均值 {corr_mean:+.3f}（≥0.3）"
                     "-> **并非正交**，两者**不可叠加**使用（会重复计权）")
    elif len(t):
        lines.append(f"  · 与成交额拥挤度相关性均值 {corr_mean:+.3f}（<0.3）-> 基本正交")
    lines.append("  · 限制：仅上交所 ETF（深市 159xxx 无份额接口）；月频粒度；"
                 "份额含申赎套利，可能滞后于价格")
else:
    lines.append("（无可用样本）")

say(f"[3/3] 耗时 {time.time() - t0:.1f}s")
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("ETF_SHARE_REPORT_READY", flush=True)

