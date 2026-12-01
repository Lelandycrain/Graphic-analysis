# -*- coding: utf-8 -*-
"""②' 用 dump + 复权事件全量重建「前复权」日线（v7.11），并**先验证公式**。

为什么需要验证：
    `adjustment-factors` 只给「每股分红 / 每股送股 / 配股比例 / 配股价」，
    前复权因子要用标准公式推算。算错了会**静默污染全部历史**，所以先用官方
    `prices/historical(adjust=forward)` 对带除权事件的票做抽样校验，再落库。

公式（标准）：
    除权日 e 的调整因子 f_e = (P_{e-1} − 每股分红 + 配股价×配股比例) /
                            (P_{e-1} × (1 + 每股送股 + 配股比例))
    前复权价 P^f_t = P_t × Π_{e: e > t} f_e

产物：
    data/cache/bulk_hist_v2.parquet   （ticker,date,open,high,low,close,volume,amount,pct_chg）
    output/build_bars_from_dump.txt   （校验结果 + 规模）
用法：
    py run_build_bars_from_dump.py --validate        # 只校验公式（抽样 20 只）
    py run_build_bars_from_dump.py --build           # 校验通过后全量落库
"""
from __future__ import annotations

import datetime as dt
import io
import os
import sys

import pandas as pd

sys.path.insert(0, ".")
from src.data import hithink as H  # noqa: E402
from src.data import hithink_dump as D  # noqa: E402

OUT = os.path.join("output", "build_bars_from_dump.txt")
DB = os.path.join("data", "cache", "bulk_hist_v2.parquet")
MODE_V = "--validate" in sys.argv
MODE_B = "--build" in sys.argv
o = io.open(OUT, "w", encoding="utf-8")


def w(s=""):
    o.write(str(s) + "\n")
    o.flush()


w("dump → 前复权日线重建  %s" % dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
w("mode: %s" % ("build" if MODE_B else "validate"))
w("")
if not (MODE_V or MODE_B):
    w("请给 --validate 或 --build")
    o.close()
    raise SystemExit(2)


def load_events() -> pd.DataFrame:
    ev = pd.read_parquet(D._path("adjustment-factors"))
    ev["ticker"] = ev["ticker"].astype(str).str.zfill(6)
    ev["ex_date"] = pd.to_datetime(ev["ex_date_ms"], unit="ms", utc=True) \
        .dt.tz_convert("Asia/Shanghai").dt.normalize()
    for c in ("dividend_per_share", "per_share_bonus", "allotment_ratio", "allotment_price"):
        ev[c] = pd.to_numeric(ev[c], errors="coerce").fillna(0.0)
    return ev[["ticker", "ex_date", "dividend_per_share", "per_share_bonus",
               "allotment_ratio", "allotment_price"]]


def forward_adjust(df: pd.DataFrame, ev: pd.DataFrame) -> pd.DataFrame:
    """df: ticker/date(YYYYMMDD)/open..close；ev: 该票事件。返回前复权后的 df。"""
    d = df.copy()
    d["dt"] = pd.to_datetime(d["date"], format="%Y%m%d")
    fac = pd.Series(1.0, index=d.index)
    for _, e in ev.sort_values("ex_date").iterrows():
        prev = d[d["dt"] < e["ex_date"]]
        if prev.empty:
            continue
        p0 = float(prev["close"].iloc[-1])
        if p0 <= 0:
            continue
        num = p0 - e["dividend_per_share"] + e["allotment_price"] * e["allotment_ratio"]
        den = p0 * (1.0 + e["per_share_bonus"] + e["allotment_ratio"])
        if den <= 0:
            continue
        f = num / den
        fac[d["dt"] < e["ex_date"]] *= f
    for c in ("open", "high", "low", "close"):
        d[c] = d[c] * fac
    d["pct_chg"] = d["close"].pct_change() * 100
    return d.drop(columns=["dt"])


# ---------------- 读 dump ----------------
w("=== 1. 读取 dump（近 3 年窗口，避免 1000 万行吃满内存） ===")
START = "20240101"
raw = D.load_window("daily-k", START)
raw["date"] = raw["date"].astype(str)
raw["ticker"] = raw["ticker"].astype(str).str.zfill(6)
w("  %d 行 / %d 只 / %s~%s" % (len(raw), raw["ticker"].nunique(),
                              raw["date"].min(), raw["date"].max()))
ev = load_events()
w("  复权事件 %d 条 / %d 只 / 最早 %s"
  % (len(ev), ev["ticker"].nunique(), ev["ex_date"].min().date()))

# ---------------- 校验 ----------------
# 选「近两年有除权事件」的票做校验（没事件的票复权前后一致，验不出问题）
# v7.11 修订：改用 history_batch（10 只/次、**只取近 2 年**），否则 20 次十年请求会卡很久
recent = ev[ev["ex_date"] >= "2024-01-01"]["ticker"].unique().tolist()
w("")
w("=== 2. 公式校验（用官方 prices/historical-batch adjust=forward 对照，近 2 年） ===")
w("  近两年有除权的票 %d 只" % len(recent))
pick = [c for c in recent[:30]]
V_START = (dt.datetime.strptime("20261127", "%Y%m%d") - dt.timedelta(days=730)).strftime("%Y%m%d")
ok_all, checked = True, 0

def _ref_map(code, rows):
    return pd.DataFrame({
        "date": pd.to_datetime([r["date_ms"] for r in rows], unit="ms", utc=True)
                  .tz_convert("Asia/Shanghai").strftime("%Y%m%d"),
        "ref": [r.get("close_price") for r in rows]})

for i in range(0, len(pick), 10):
    part = pick[i:i + 10]
    try:
        got = H.history_batch(part, V_START, "20261127", adjust="forward")
    except Exception as e:  # noqa: BLE001
        w("  批次 %s 取数失败 %s" % (part[:3], type(e).__name__))
        continue
    for c in part:
        rows = got.get(c) or []
        sub = raw[(raw["ticker"] == c) & (raw["date"] >= V_START)]
        if not rows or sub.empty:
            continue
        mine = forward_adjust(sub.copy(), ev[ev["ticker"] == c])
        m = mine[["date", "close"]].merge(_ref_map(c, rows), on="date", how="inner").dropna()
        if m.empty:
            continue
        rel = ((m["close"] - m["ref"]).abs() / m["ref"].replace(0, pd.NA)).max()
        ok = bool(rel <= 0.005)
        ok_all = ok_all and ok
        checked += 1
        w("  %s 对照 %d 日 ｜ 最大相对差 %.4f%%  %s"
          % (c, len(m), 100 * float(rel), "OK" if ok else "**超阈值**"))
w("  共校验 %d 只" % checked)

if not MODE_B:
    w("")
    w("结论：%s" % ("公式可用（相对差 ≤0.5%）" if ok_all else "**公式未通过，不要落库**"))
    o.close()
    print("validate ->", OUT)
    raise SystemExit(0 if ok_all else 1)

if not ok_all:
    w("")
    w("**校验未通过 → 拒绝 build**（避免静默污染历史）")
    o.close()
    print("validate failed, build aborted")
    raise SystemExit(1)

# ---------------- 全量重建 ----------------
w("")
w("=== 3. 全量重建 ===")
parts = []
for i, (code, sub) in enumerate(raw.groupby("ticker", sort=False), 1):
    e = ev[ev["ticker"] == code]
    out = forward_adjust(sub, e) if not e.empty else sub.assign(
        pct_chg=sub["close"].pct_change() * 100)
    parts.append(out)
    if i % 1000 == 0:
        w("  进度 %d 只" % i)
allb = pd.concat(parts, ignore_index=True)[
    ["ticker", "date", "open", "high", "low", "close", "volume", "amount", "pct_chg"]]
allb.to_parquet(DB, index=False)
w("  已写 %s（%.1f MB / %d 行 / %d 只）"
  % (DB, os.path.getsize(DB) / 1024 / 1024, len(allb), allb["ticker"].nunique()))
w("")
w("注意：这是**新文件**（bulk_hist_v2.parquet），未覆盖 data/cache/bulk_hist/*.pkl；")
w("      切换前建议再用 run_hithink_sync.py 的比值法对账一次。")
o.close()
print("build ->", OUT)

