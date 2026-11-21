"""I2 验证：真渗透率（仅当前）+ 拥挤度代理（可回测）。

Q1 新能源车渗透率现在处于什么阶段？（真数据，但只有 12 个月窗口）
Q2 用"成交额/250 日均值"作为**资金关注度阶段代理**，能否预测行业指数未来收益？
Q3 拥挤（≥2×）是否该回避？无人问津（≤0.5×）是否机会？

口径：attention 只用 T 日及以前；标签 = T+1 起的 5/20 日收益。
输出：output/trend_study_report.txt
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

from src.factors.trend_stage import (  # noqa: E402
    attention_level,
    attention_ratio,
    fetch_etf_share_history,
    fetch_nev_penetration,
    merged_penetration,
    nev_stage,
    penetration_stage,
    share_growth,
)
from src.research.macro_regime_study import permutation_p, welch_t  # noqa: E402

START = os.environ.get("TS_START", "20240101")
END = os.environ.get("TS_END", "20261120")
PERM = int(os.environ.get("TS_PERM", "500"))
INDUSTRIES = ("钢铁", "工业金属", "化学制品", "建筑材料", "电池", "光伏设备",
              "半导体", "汽车整车")

t0 = time.time()
out_dir = ROOT / "output"
out_dir.mkdir(exist_ok=True)
report = out_dir / "trend_study_report.txt"
tmp = out_dir / "trend_study_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


def rank_ic(x: pd.Series, y: pd.Series) -> float:
    df = pd.concat([x, y], axis=1).dropna()
    if len(df) < 30:
        return float("nan")
    return float(df.iloc[:, 0].corr(df.iloc[:, 1], method="spearman"))


lines = ["=" * 84, f"I2 产业趋势阶段验证  样本 {START}~{END}", "=" * 84]

# A) 真渗透率
lines.append("\n### A) 新能源车渗透率（乘联会，真数据；**仅 12 个月窗口，不可回测**）")
pen = fetch_nev_penetration()
if pen is not None and not pen.empty:
    lines.append(pen.to_string(index=False))
    st = nev_stage()
    lines.append(f"\n  最新 {st.get('as_of')}：渗透率 {st.get('level'):.1%} "
                 f"斜率 {st.get('slope'):+.2%}/月 -> 阶段 **{st.get('stage')}**")
    lines.append(f"  {st.get('text')}")
    lines.append(f"  约束：最多持 {st.get('max_hold_days')} 日，"
                 f"隔夜 {'允许' if st.get('overnight') else '禁止'}")
else:
    lines.append("（渗透率数据缺失）")

# A2) 合并历史后：S 阶段 → 电池/汽车整车指数收益（**真检验 1→10 是否超额**）
lines.append("\n### A2) 补全历史后的阶段检验（新能源车渗透率 → 电池/汽车整车）")
merged = merged_penetration()
if merged is not None and not merged.empty:
    lines.append(f"  合并样本 {len(merged)} 个月（{merged['month'].min():%Y-%m}~"
                 f"{merged['month'].max():%Y-%m}），来源分布 "
                 f"{merged['source'].value_counts().to_dict()}")
    # 月度渗透率 -> 判定阶段（滞后 1 个月，避免未来函数：当月只能用上月已公布值）
    lag = merged.assign(nev_lag=merged["nev"].shift(1)).dropna(subset=["nev_lag"])
    stages = []
    for _, r in lag.iterrows():
        st = penetration_stage(float(r["nev_lag"]), config=None)["stage"]
        stages.append({"month": r["month"], "nev_lag": float(r["nev_lag"]), "stage": st})
    stag = pd.DataFrame(stages).set_index("month")
    lines.append("  阶段分布（按滞后 1 月渗透率判定）：" +
                 str(stag["stage"].value_counts().to_dict()))

    import akshare as ak2  # noqa: E402

    for name in ("电池", "汽车整车"):
        try:
            raw = ak2.stock_board_industry_index_ths(symbol=name, start_date="20190101",
                                                     end_date=END)
        except Exception as e:  # noqa: BLE001
            lines.append(f"  !! {name}: {type(e).__name__}")
            continue
        if raw is None or raw.empty:
            continue
        d = pd.DataFrame({
            "date": pd.to_datetime(raw["日期"], errors="coerce"),
            "close": pd.to_numeric(raw["收盘价"], errors="coerce"),
        }).dropna().set_index("date").sort_index()["close"]
        fwd20 = d.shift(-21) / d.shift(-1) - 1
        # 把月度阶段映射到日频（用月末最后一个交易日，之后 ffill）
        st_map = stag["stage"].copy()
        st_map.index = st_map.index + pd.offsets.MonthEnd(0)
        st_daily = st_map.reindex(st_map.index.union(fwd20.index)).sort_index().ffill()
        st_daily = st_daily.reindex(fwd20.index)
        df = pd.DataFrame({"fwd20": fwd20, "stage": st_daily}).dropna()
        if df.empty:
            continue
        lines.append(f"\n  【{name}】各阶段未来 20 日收益（日频，n={len(df)}）：")
        g = df.groupby("stage")["fwd20"].agg(["mean", "count"])
        lines.append(g.round(4).to_string())
        s1 = df.loc[df["stage"] == "S1", "fwd20"].to_numpy()
        s3 = df.loc[df["stage"] == "S3", "fwd20"].to_numpy()
        if len(s1) > 10 and len(s3) > 10:
            lines.append(f"    S1 vs S3：{s1.mean():+.2%}（n={len(s1)}） vs "
                         f"{s3.mean():+.2%}（n={len(s3)}）| 差 {s1.mean()-s3.mean():+.2%} "
                         f"t={welch_t(s1, s3):.2f} p={permutation_p(s1, s3, n_perm=PERM):.4f}")
        else:
            lines.append(f"    S1 vs S3：样本不足（{len(s1)}/{len(s3)}）")
else:
    lines.append("  （合并渗透率失败）")


# B) 拥挤度代理（可回测）
lines.append("\n### B) 拥挤度代理 = 成交额 / 250 日均值（**不是产业渗透率**）")
import akshare as ak  # noqa: E402

rows, pooled = [], []
for name in INDUSTRIES:
    try:
        raw = ak.stock_board_industry_index_ths(symbol=name, start_date=START, end_date=END)
    except Exception as e:  # noqa: BLE001
        say(f"!! {name} 指数获取失败: {type(e).__name__}")
        continue
    if raw is None or raw.empty:
        continue
    d = pd.DataFrame({
        "date": pd.to_datetime(raw["日期"], errors="coerce"),
        "close": pd.to_numeric(raw["收盘价"], errors="coerce"),
        "amount": pd.to_numeric(raw.get("成交额"), errors="coerce"),
    }).dropna(subset=["date", "close"]).set_index("date").sort_index()
    att = attention_ratio(amount=d["amount"])
    fwd5 = d["close"].shift(-6) / d["close"].shift(-1) - 1
    fwd20 = d["close"].shift(-21) / d["close"].shift(-1) - 1
    df = pd.DataFrame({"att": att, "fwd5": fwd5, "fwd20": fwd20}).dropna(subset=["att"])
    if df.empty:
        continue
    df["bucket"] = np.where(df["att"] >= 2.0, "hot",
                            np.where(df["att"] <= 0.5, "cold", "normal"))
    row = {"industry": name, "n": len(df),
           "IC_att_fwd5": round(rank_ic(df["att"], df["fwd5"]), 3),
           "IC_att_fwd20": round(rank_ic(df["att"], df["fwd20"]), 3),
           "att_last": round(float(df["att"].iloc[-1]), 2)}
    for b in ("cold", "normal", "hot"):
        sub = df.loc[df["bucket"] == b, "fwd5"]
        row[f"{b}_fwd5"] = round(float(sub.mean()), 4) if len(sub) else None
        row[f"n_{b}"] = int(len(sub))
    rows.append(row)
    pooled.append(df.assign(industry=name))
    say(f"{name}: {len(df)} 日，最新拥挤度 {df['att'].iloc[-1]:.2f}×")

lines.append(pd.DataFrame(rows).to_string(index=False))

# C) 汇总
if pooled:
    all_df = pd.concat(pooled)
    lines.append(f"\n### C) 汇总（{all_df['industry'].nunique()} 个行业混合）")
    lines.append(f"  IC(拥挤度 → 5 日)  = {rank_ic(all_df['att'], all_df['fwd5']):+.3f}")
    lines.append(f"  IC(拥挤度 → 20 日) = {rank_ic(all_df['att'], all_df['fwd20']):+.3f}")
    g = all_df.groupby("bucket")[["fwd5", "fwd20"]].agg(["mean", "count"])
    lines.append("\n  分档均值：\n" + g.round(4).to_string())
    hot = all_df.loc[all_df["bucket"] == "hot", "fwd5"].dropna().to_numpy()
    cold = all_df.loc[all_df["bucket"] == "cold", "fwd5"].dropna().to_numpy()
    norm = all_df.loc[all_df["bucket"] == "normal", "fwd5"].dropna().to_numpy()
    if len(hot) > 2 and len(norm) > 2:
        lines.append(f"\n  hot  fwd5 = {hot.mean():+.2%}（n={len(hot)}，胜率 {(hot > 0).mean():.1%}）"
                     f" vs normal {norm.mean():+.2%}（n={len(norm)}）| "
                     f"差 {hot.mean() - norm.mean():+.2%} t={welch_t(hot, norm):.2f} "
                     f"p={permutation_p(hot, norm, n_perm=PERM):.4f}")
    if len(cold) > 2 and len(norm) > 2:
        lines.append(f"  cold fwd5 = {cold.mean():+.2%}（n={len(cold)}，胜率 {(cold > 0).mean():.1%}）"
                     f" vs normal {norm.mean():+.2%} | "
                     f"差 {cold.mean() - norm.mean():+.2%} t={welch_t(cold, norm):.2f} "
                     f"p={permutation_p(cold, norm, n_perm=PERM):.4f}")
    try:
        q_df = all_df.dropna(subset=["att", "fwd5"]).copy()
        q_df["q"] = pd.qcut(q_df["att"], 5, labels=False, duplicates="drop")
        q = q_df.groupby("q")["fwd5"].agg(["mean", "count"])
        lines.append("\n  拥挤度五分组（fwd5 均值）：\n" + q.round(4).to_string())
    except Exception as e:  # noqa: BLE001
        lines.append(f"  五分组失败: {e}")

    # D) 当前各行业提示
    lines.append("\n### D) 最新拥挤度与提示")
    for name in all_df["industry"].unique():
        sub = all_df[all_df["industry"] == name]
        a = float(sub["att"].iloc[-1])
        lv = attention_level(a)
        lines.append(f"  {name:8s} {str(sub.index[-1])[:10]} 拥挤度 {a:.2f}× -> "
                     f"{lv['level']:7s} {lv['hint']}")

# E) ETF 份额：拥挤度的正交代理（份额=持有量；成交额=换手热度）
lines.append("\n### E) ETF 份额（**正交代理**）：份额增速 → 未来收益")
ETF_MAP = {
    "512400": "有色金属ETF", "515220": "煤炭ETF", "512800": "银行ETF",
    "515790": "光伏ETF", "159915": "创业板ETF(深/不支持)", "512480": "半导体ETF",
}
codes = [c for c in ETF_MAP if not c.startswith("159")]
try:
    share = fetch_etf_share_history(codes, months=30)
except Exception as e:  # noqa: BLE001
    share = pd.DataFrame()
    lines.append(f"  !! ETF 份额获取失败: {type(e).__name__}: {e}")
if share is not None and not share.empty:
    lines.append(f"  份额快照 {share.shape}：{share.index.min():%Y-%m-%d}~"
                 f"{share.index.max():%Y-%m-%d}（月频）")
    import akshare as ak3  # noqa: E402

    rows2 = []
    for code in share.columns:
        g = share_growth(share[code], window=1).dropna()
        if len(g) < 6:
            continue
        # ETF 自身行情（东财，可能限流 -> 失败则跳过）
        try:
            px = ak3.fund_etf_hist_em(symbol=code, period="daily",
                                      start_date=share.index.min().strftime("%Y%m%d"),
                                      end_date=END, adjust="")
        except Exception:  # noqa: BLE001
            continue
        if px is None or px.empty:
            continue
        p = pd.DataFrame({
            "date": pd.to_datetime(px["日期"], errors="coerce"),
            "close": pd.to_numeric(px["收盘价"], errors="coerce"),
        }).dropna().set_index("date").sort_index()["close"]
        fwd20 = p.shift(-21) / p.shift(-1) - 1
        gg = g.copy()
        gg.index = gg.index + pd.offsets.MonthEnd(0)
        # 份额增速（月）对齐到下一交易日起的未来 20 日收益
        aligned = []
        for d, v in gg.items():
            nxt = p.index[p.index > d]
            if len(nxt) == 0:
                continue
            d0 = nxt[0]
            r = fwd20.get(d0, np.nan)
            if pd.notna(r):
                aligned.append({"growth": v, "fwd20": r})
        a = pd.DataFrame(aligned)
        if len(a) < 8:
            continue
        ic = a["growth"].corr(a["fwd20"], method="spearman")
        hi = a.loc[a["growth"] >= a["growth"].quantile(0.7), "fwd20"].to_numpy()
        lo = a.loc[a["growth"] <= a["growth"].quantile(0.3), "fwd20"].to_numpy()
        rows2.append({
            "code": code, "name": ETF_MAP.get(code, ""), "n": len(a),
            "IC_share_growth": round(float(ic), 3),
            "top30_mean": round(float(np.mean(hi)), 4),
            "bot30_mean": round(float(np.mean(lo)), 4),
        })
    if rows2:
        lines.append(pd.DataFrame(rows2).to_string(index=False))
        lines.append("\n  注：份额增速为月频（月末快照），与其后 20 日 ETF 收益对齐；"
                     "样本仅 ~30 个月，**结论只作方向参考**")
    else:
        lines.append("  （ETF 行情取数失败，仅保留份额快照）")
else:
    lines.append("  （ETF 份额为空）")


say(f"耗时 {time.time() - t0:.1f}s")
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("TREND_REPORT_READY", flush=True)


