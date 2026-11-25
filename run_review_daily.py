# -*- coding: utf-8 -*-
"""每日情绪落盘（为 60 日温度累积样本）。

⚠️ 已被 `run_pool_history.py` 取代（后者口径更全：含最高板/连板/封板率，且支持历史回补）。
   保留仅为兼容旧的 review_history.csv 读者。

为什么需要：涨停池接口只保留近 15 个交易日，单次复盘**永远凑不够 60 日分位**。
本脚本每天落一行到 `data/cache/review_history.csv`，累积 60 个交易日后
`run_review_report.py` 就能用与代码一致的 60 日口径算 T。

用法：py run_review_daily.py [YYYYMMDD]      # 默认今天（或接口返回的最新日）
产物：data/cache/review_history.csv（去重按日期覆盖）+ output/review_daily_<date>.txt
"""
from __future__ import annotations

import os
import sys

import pandas as pd
import requests

HIST = os.path.join("data", "cache", "review_history.csv")
OUT_DIR = "output"
UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
UT = "7eea3edcaed734bea9cbfc24409ed989"
DATE = sys.argv[1] if len(sys.argv) > 1 else pd.Timestamp.today().strftime("%Y%m%d")
COLS = ["date", "zt_n", "zb_n", "dt_n", "max_board", "lianban_n"]


def pool(kind: str, date: str, timeout: int = 8):
    for _ in range(2):
        try:
            js = requests.get("https://push2ex.eastmoney.com/getTopic%sPool" % kind,
                              params={"ut": UT, "dpt": "wz.ztzt", "Pageindex": "0",
                                      "pagesize": "400", "sort": "fbt:asc", "date": date},
                              headers=UA, timeout=timeout).json()
            d = (js or {}).get("data") or {}
            return d.get("pool") or [], int(d.get("tc") or 0), d.get("qdate")
        except Exception:  # noqa: BLE001
            continue
    return [], 0, None


zt, zt_tc, qdate = pool("ZT", DATE)
if not zt and not zt_tc:
    print(f"[daily] {DATE} 无涨停池数据（非交易日或接口不可用），跳过落盘")
    sys.exit(0)
zb, zb_tc, _ = pool("ZB", DATE)
dt, dt_tc, _ = pool("DT", DATE)
row = {"date": str(qdate or DATE), "zt_n": zt_tc or len(zt), "zb_n": zb_tc or len(zb),
       "dt_n": dt_tc or len(dt),
       "max_board": max([int(x.get("lbc") or 1) for x in zt], default=0),
       "lianban_n": sum(1 for x in zt if int(x.get("lbc") or 1) >= 2)}

os.makedirs(os.path.dirname(HIST), exist_ok=True)
hist = pd.read_csv(HIST, dtype={"date": str}) if os.path.exists(HIST) else pd.DataFrame(columns=COLS)

# 首次运行：若本次复盘已抓过 30 日池（_rv_data.json），先回填，避免从 1 天开始
if (hist.empty or len(hist) < 5) and os.path.exists("_rv_data.json"):
    try:
        import json

        cap = json.load(open("_rv_data.json", encoding="utf-8")).get("hist") or {}
        seed = [{"date": k, "zt_n": v["zt_n"], "zb_n": v["zb_n"], "dt_n": v["dt_n"],
                 "max_board": v["max_board"], "lianban_n": v["lianban_n"]}
                for k, v in cap.items() if v.get("zt_n")]
        if seed:
            hist = pd.concat([hist, pd.DataFrame(seed)], ignore_index=True)
            hist = hist.drop_duplicates(subset=["date"], keep="last")
            print(f"[daily] 已从 _rv_data.json 回填 {len(seed)} 天")
    except Exception as e:  # noqa: BLE001
        print(f"[daily] 回填失败（忽略）: {e}")

hist = hist[hist["date"] != row["date"]]
hist = pd.concat([hist, pd.DataFrame([row])], ignore_index=True).sort_values("date")
hist.to_csv(HIST, index=False, encoding="utf-8-sig")

# ---- 温度（4 项代理，最多 60 日；不足则按实际天数）
d = hist.tail(60).reset_index(drop=True)
d["zbr"] = d["zb_n"] / (d["zt_n"] + d["zb_n"]).replace(0, 1)
d["ratio"] = d["zt_n"] / d["dt_n"].replace(0, 1)


def pct(s: pd.Series, v: float, invert: bool = False) -> float:
    p = 100.0 * float((s <= v).mean())
    return 100.0 - p if invert else p


vals = []
for i in range(len(d)):
    r = d.iloc[: i + 1]
    t = (25 * pct(r["zt_n"], r["zt_n"].iloc[-1]) + 20 * pct(r["max_board"], r["max_board"].iloc[-1])
         + 15 * pct(r["zbr"], r["zbr"].iloc[-1], True) + 10 * pct(r["ratio"], r["ratio"].iloc[-1])) / 70.0
    vals.append(round(t, 1))
d["T"] = vals
T = float(d["T"].iloc[-1])
dT = T - float(d["T"].iloc[-4]) if len(d) >= 4 else 0.0
n = len(d)

lines = [f"== 每日情绪落盘 {row['date']} ==",
         f"  样本天数（累计）= {n} / 60",
         f"  涨停 {row['zt_n']} ｜ 炸板 {row['zb_n']}（率 {100 * d['zbr'].iloc[-1]:.1f}%）"
         f" ｜ 跌停 {row['dt_n']} ｜ 最高 {row['max_board']} 板 ｜ 连板 {row['lianban_n']}",
         f"  T={T:.1f}（{n} 日分位·4 项代理）  ΔT={dT:+.1f}",
         ("  → 已满 60 日样本：可用与代码一致的 60 日口径" if n >= 60
          else f"  → 还需 {60 - n} 个交易日才能用 60 日口径（先按 {n} 日分位看）")]
os.makedirs(OUT_DIR, exist_ok=True)
txt = os.path.join(OUT_DIR, "review_daily_%s.txt" % row["date"])
open(txt, "w", encoding="utf-8", newline="").write("\n".join(lines) + "\n")
print("\n".join(lines))
print(f"[daily] 已写入 {HIST} 与 {txt}")
