"""I2 三条加固：
  ① 插值方法稳健性：线性插值 vs S 曲线（logistic，滚动扩展拟合）
  ② 剥离大盘：用**超额收益**（相对上证指数）重算 S1 vs S3
  ③ 正交化：ETF 份额增速对拥挤度做 OLS 取残差，再看残差 IC

口径纪律：
  * 阶段判定一律用**滞后 1 个月**渗透率
  * logistic 拟合**只用当期及以前**的已知点（expanding），避免未来函数
  * 超额 = 行业 20 日累计收益 − 上证 20 日累计收益
输出：output/i2_hardening_report.txt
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
    fetch_etf_share_history,
    merged_penetration,
    penetration_stage,
    share_growth,
)
from src.research.macro_regime_study import permutation_p, welch_t  # noqa: E402

END = os.environ.get("IH_END", "20261120")
PERM = int(os.environ.get("IH_PERM", "500"))

t0 = time.time()
out_dir = ROOT / "output"
out_dir.mkdir(exist_ok=True)
report = out_dir / "i2_hardening_report.txt"
tmp = out_dir / "i2_hardening_report.tmp"
log = []


def say(m):
    log.append(str(m))
    print(m, flush=True)


def stage_of(nev: float) -> str:
    return penetration_stage(float(nev))["stage"]


# ---------------------------------------------------------------- ① 插值方法
def logistic_fill(known: pd.Series, L: float = 100.0) -> pd.Series:
    """S 曲线（logistic）滚动填充。

    对每个月份 m，只用 **<= m** 的已知点拟合 (k, t0)（网格搜索），再求 m 的拟合值。
    这样不会把未来信息带进历史。
    """
    kn = known.dropna().sort_index()
    out = {}
    grid_k = np.arange(0.3, 3.01, 0.15)
    grid_t0 = np.arange(0.5, 9.01, 0.25)
    for m in pd.date_range(kn.index.min(), kn.index.max(), freq="MS"):
        sub = kn[kn.index <= m]
        if len(sub) < 3:
            out[m] = np.nan
            continue
        tt = (sub.index - sub.index[0]).days.to_numpy() / 365.25
        y = sub.to_numpy(dtype=float)
        best = (np.inf, 1.0, 4.0)
        for k in grid_k:
            for t0v in grid_t0:
                pred = L / (1 + np.exp(-k * (tt - t0v)))
                err = float(np.mean((pred - y) ** 2))
                if err < best[0]:
                    best = (err, float(k), float(t0v))
        tm = (m - sub.index[0]).days / 365.25
        out[m] = float(L / (1 + np.exp(-best[1] * (tm - best[2]))))
    s = pd.Series(out).sort_index()
    s.update(kn)          # 已知点保留真实值
    return s


say("[1/4] 读取合并渗透率…")
merged = merged_penetration()
if merged is None or merged.empty:
    say("渗透率不可用，退出")
    sys.exit(1)
known = merged.set_index("month")["nev"].astype(float)

# 线性插值版（现状）
lin = known.interpolate(method="time", limit_area="inside")
# logistic 版
logi = logistic_fill(known)
say(f"      线性 {len(lin)} 个月 / logistic {len(logi)} 个月 "
    f"（{lin.index.min():%Y-%m}~{lin.index.max():%Y-%m}）")

lag_lin = lin.shift(1).dropna()
lag_logi = logi.shift(1).dropna()
st_lin = pd.Series({m: stage_of(v) for m, v in lag_lin.items()})
st_logi = pd.Series({m: stage_of(v) for m, v in lag_logi.items()})
cmp = pd.concat([st_lin.rename("linear"), st_logi.rename("logistic")], axis=1).dropna()
diff = int((cmp["linear"] != cmp["logistic"]).sum())
say(f"      阶段判定差异：{diff}/{len(cmp)} 个月（{diff/len(cmp):.1%}）")

# ---------------------------------------------------------------- ② 超额收益
say("[2/4] 取行业指数与上证基准…")
import akshare as ak  # noqa: E402


def fetch_ths(name: str, tries: int = 3) -> pd.Series:
    for i in range(tries):
        try:
            raw = ak.stock_board_industry_index_ths(symbol=name, start_date="20190101",
                                                    end_date=END)
            if raw is not None and not raw.empty:
                return pd.DataFrame({
                    "date": pd.to_datetime(raw["日期"], errors="coerce"),
                    "close": pd.to_numeric(raw["收盘价"], errors="coerce"),
                }).dropna().set_index("date").sort_index()["close"]
        except Exception as e:  # noqa: BLE001
            say(f"      {name} 第 {i+1} 次失败: {type(e).__name__}")
            time.sleep(3)
    return pd.Series(dtype=float)


try:
    bench = ak.stock_zh_index_daily(symbol="sh000001")
    bench_s = pd.DataFrame({
        "date": pd.to_datetime(bench["date"], errors="coerce"),
        "close": pd.to_numeric(bench["close"], errors="coerce"),
    }).dropna().set_index("date").sort_index()["close"]
except Exception as e:  # noqa: BLE001
    say(f"上证基准失败: {type(e).__name__}")
    bench_s = pd.Series(dtype=float)
say(f"      上证 {len(bench_s)} 日")

results = {}
for name in ("电池", "汽车整车"):
    px = fetch_ths(name)
    if px.empty or bench_s.empty:
        say(f"      {name} 数据缺失，跳过")
        continue
    b = bench_s.reindex(px.index).ffill()
    c_ind = px.shift(-21) / px.shift(-1) - 1
    c_bch = b.shift(-21) / b.shift(-1) - 1
    results[name] = {"px": px, "excess": c_ind - c_bch, "fwd20": c_ind}


def stage_daily(stages: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    s = stages.copy()
    s.index = s.index + pd.offsets.MonthEnd(0)
    out = s.reindex(s.index.union(index)).sort_index().ffill()
    return out.reindex(index)


lines = ["=" * 84, "I2 三项加固报告", "=" * 84]
lines.append("\n### ① 插值方法稳健性（线性 vs logistic S 曲线）")
lines.append(f"  样本 {len(lin)} 个月；**阶段判定差异 {diff}/{len(cmp)} "
             f"（{diff/len(cmp):.1%}）**")
lines.append("  各阶段月数对比：")
tab = pd.DataFrame({
    "linear": st_lin.value_counts(),
    "logistic": st_logi.value_counts(),
}).fillna(0).astype(int)
lines.append(tab.to_string())
lines.append("\n  差异月份明细（前 12 个）：")
d = cmp[cmp["linear"] != cmp["logistic"]].head(12)
lines.append(d.to_string() if len(d) else "  （无差异）")

lines.append("\n### ② 剥离大盘：绝对 vs 超额（S1 vs S3）")
for name, r in results.items():
    st_l = stage_daily(st_lin, r["px"].index)
    df = pd.DataFrame({"fwd20": r["fwd20"], "excess": r["excess"],
                       "stage": st_l}).dropna()
    lines.append(f"\n  【{name}】n={len(df)}")
    g = df.groupby("stage")[["fwd20", "excess"]].agg(["mean", "count"])
    lines.append(g.round(4).to_string())
    for col, label in (("fwd20", "绝对"), ("excess", "超额")):
        s1 = df.loc[df["stage"] == "S1", col].to_numpy()
        s3 = df.loc[df["stage"] == "S3", col].to_numpy()
        if len(s1) > 10 and len(s3) > 10:
            lines.append(f"    S1 vs S3（{label}）：{s1.mean():+.2%} vs {s3.mean():+.2%}"
                         f" | 差 {s1.mean()-s3.mean():+.2%} t={welch_t(s1, s3):.2f} "
                         f"p={permutation_p(s1, s3, n_perm=PERM):.4f}")

lines.append("\n### ③ ETF 份额正交化（对拥挤度回归取残差）")
ETF_MAP = {"512400": "有色金属ETF", "515220": "煤炭ETF", "512800": "银行ETF",
           "515790": "光伏ETF", "512480": "半导体ETF"}
share = fetch_etf_share_history(list(ETF_MAP), months=30)
rows = []
if share is not None and not share.empty:
    for code in share.columns:
        g = share_growth(share[code], window=1).dropna()
        if len(g) < 8:
            continue
        try:
            raw = ak.fund_etf_hist_sina(symbol=f"sh{code}")
        except Exception:  # noqa: BLE001
            continue
        if raw is None or raw.empty or "amount" not in raw.columns:
            continue
        px = pd.DataFrame({
            "date": pd.to_datetime(raw["date"], errors="coerce"),
            "close": pd.to_numeric(raw["close"], errors="coerce"),
            "amount": pd.to_numeric(raw["amount"], errors="coerce"),
        }).dropna().set_index("date").sort_index()
        att = px["amount"] / px["amount"].rolling(250, min_periods=20).mean()
        att_m = att.resample("ME").mean()
        att_m.index = att_m.index + pd.offsets.MonthEnd(0)
        gg = g.copy()
        gg.index = gg.index + pd.offsets.MonthEnd(0)
        fwd20 = px["close"].shift(-21) / px["close"].shift(-1) - 1
        recs = []
        for dte, v in gg.items():
            nxt = px.index[px.index > dte]
            if len(nxt) == 0:
                continue
            rr = fwd20.get(nxt[0], np.nan)
            aa = att_m.get(dte, np.nan)
            if pd.notna(rr) and pd.notna(aa):
                recs.append({"growth": float(v), "att": float(aa), "fwd20": float(rr)})
        x = pd.DataFrame(recs)
        if len(x) < 10:
            continue
        bcoef, a0 = np.polyfit(x["att"], x["growth"], 1)
        x["resid"] = x["growth"] - (a0 + bcoef * x["att"])
        ic_raw = x["growth"].corr(x["fwd20"], method="spearman")
        ic_res = x["resid"].corr(x["fwd20"], method="spearman")
        rows.append({"code": code, "name": ETF_MAP[code], "n": len(x),
                     "IC_raw": round(float(ic_raw), 3),
                     "IC_resid": round(float(ic_res), 3),
                     "corr_resid_att": round(float(x["resid"].corr(x["att"])), 3)})
if rows:
    rdf = pd.DataFrame(rows)
    lines.append(rdf.to_string(index=False))
    lines.append(f"\n  平均：IC_raw {rdf['IC_raw'].mean():+.3f} -> "
                 f"IC_resid {rdf['IC_resid'].mean():+.3f}")
    lines.append("  · IC_resid 明显低于 IC_raw -> 份额的预测力主要来自拥挤度（重复计权）")
    lines.append("  · IC_resid 仍为正 -> 存在独立信息（可用）")
    lines.append("  · corr_resid_att 应接近 0（构造使然），用于确认正交化生效")
else:
    lines.append("  （ETF 数据不足）")

say(f"[4/4] 耗时 {time.time() - t0:.1f}s")
tmp.write_text("\n".join(log + [""] + lines), encoding="utf-8")
os.replace(tmp, report)
print("I2_HARDENING_READY", flush=True)


