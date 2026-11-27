# -*- coding: utf-8 -*-
"""盘中量能外推（用**成交额**，可直接与「亿元」比较）。

算法
----
① 取 沪(sh000001) + 深(sz399001) 的 5 分钟 K 线（新浪，含 amount）最近 ~6 个交易日
② 每日：cum_share(t) = 截至 t 的成交额 / 当日总成交额  ← 「日内累计占比曲线」ρ(t)
③ 同一时刻取近 N 日 ρ 的**中位数 + [min,max]**（不预设经验系数）
④ 今日外推：全天 ≈ 今日截至 t 的成交额 / ρ_hist(t)，并给区间
⑤ **同时段同比**：今日截至 t / 昨日截至 t − 1（回答"前 50 分钟是否缩量"）

用法：py run_intraday_amount.py [YYYYMMDD] [HHMM]
"""
from __future__ import annotations

import io
import json
import sys
from datetime import datetime

import requests

SINA = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
        "?symbol=%s&scale=5&ma=5&datalen=%d")
SYMS = [("sh000001", "沪"), ("sz399106", "深")]     # 深证综指=全深市；深证成指(399001) 只是成分股，会少算 50%
CUTS = ("1000", "1020", "1030", "1100", "1130", "1330", "1400", "1430", "1450")


def fetch(sym: str, n: int = 400):
    try:
        r = requests.get(SINA % (sym, n), headers={"User-Agent": "Mozilla/5.0"}, timeout=12)
        arr = json.loads(r.text) if r.text.strip().startswith("[") else []
    except Exception as e:  # noqa: BLE001
        print("%s ERR %s" % (sym, type(e).__name__))
        return []
    out = []
    for x in arr:
        try:
            d, tm = x["day"].split(" ")
            out.append((d.replace("-", ""), tm[0:2] + tm[3:5], float(x.get("amount") or 0)))
        except Exception:  # noqa: BLE001
            continue
    return out


def main():
    now = datetime.now()
    day = sys.argv[1] if len(sys.argv) > 1 else now.strftime("%Y%m%d")
    hhmm = sys.argv[2] if len(sys.argv) > 2 else now.strftime("%H%M")
    L = ["=== 盘中量能外推（%s 观察时刻 %s:%s，单位：亿元）===" % (day, hhmm[:2], hhmm[2:])]

    agg = {}
    for sym, nm in SYMS:
        for d, t, amt in fetch(sym):
            agg.setdefault(d, {})
            agg[d][t] = agg[d].get(t, 0.0) + amt
    days = sorted(k for k in agg if len(agg[k]) >= 40 or k == day)
    L.append("可用交易日：%s" % "、".join(days))
    if day not in days:
        L.append("今日 5 分钟数据不足（%d 条），无法外推" % len(agg.get(day, {})))
        io.open("output/intraday_amount.txt", "w", encoding="utf-8").write("\n".join(L))
        print("\n".join(L))
        return

    def cum(d, t):
        return sum(v for tt, v in agg[d].items() if tt <= t)

    def total(d):
        return sum(agg[d].values())

    L.append("")
    L.append("① 各日全天成交额（沪+深，校验用）")
    for d in days:
        L.append("   %s  %8.0f 亿" % (d, total(d) / 1e8))

    hist = [d for d in days if d < day][-5:]
    L.append("")
    L.append("② 历史日内累计占比 ρ(t)（近 %d 日：%s）" % (len(hist), "、".join(hist)))
    L.append("   时刻     ρ中位     ρ最小     ρ最大   全天/当前")
    for t in CUTS:
        rs = sorted(cum(d, t) / total(d) for d in hist if total(d) > 0)
        if not rs:
            continue
        med = rs[len(rs) // 2]
        L.append("   %s:%s %7.2f%% %8.2f%% %8.2f%% %8.2f×"
                 % (t[:2], t[2:], 100 * med, 100 * rs[0], 100 * rs[-1], 1 / med if med else 0))

    cur = cum(day, hhmm)
    L.append("")
    L.append("③ 今日（%s）截至 %s:%s：成交额 **%.0f 亿**" % (day, hhmm[:2], hhmm[2:], cur / 1e8))
    rs = sorted(cum(d, hhmm) / total(d) for d in hist if total(d) > 0)
    if rs:
        med, lo, hi = rs[len(rs) // 2], rs[0], rs[-1]
        L.append("   ρ 中位 %.2f%% → **全天 ≈ %.0f 亿**（%.2f× 当前）"
                 % (100 * med, cur / med / 1e8, 1 / med))
        L.append("   ρ 区间 [%.2f%%, %.2f%%] → 全天区间 **%.0f ~ %.0f 亿**"
                 % (100 * lo, 100 * hi, cur / hi / 1e8, cur / lo / 1e8))

    prev = [d for d in days if d < day]
    if prev:
        p = prev[-1]
        a, b = cur, cum(p, hhmm)
        L.append("")
        L.append("④ 同时段同比（%s vs %s，均为截至 %s:%s）" % (day, p, hhmm[:2], hhmm[2:]))
        L.append("   今日 %.0f 亿 ｜昨日同期 %.0f 亿 ｜**同比 %+.1f%%**"
                 % (a / 1e8, b / 1e8, 100 * (a / b - 1) if b else 0))
        L.append("   昨日全天 %.0f 亿 ｜ 今日已达昨日全天的 **%.1f%%**"
                 % (total(p) / 1e8, 100 * a / total(p)))

    L.append("")
    L.append("口径与局限：① 沪+深指数 5 分钟成交额（新浪），不含北交所；② ρ 随日内形态变化——")
    L.append("早盘缩量 → ρ 偏小 → 外推偏**高**；尾盘偷袭 → ρ 偏大 → 外推偏**低**，故给区间而非单点；")
    L.append("③ 建议每 30 分钟滚动重算，ρ 用中位数可抗单日异常；④ 极端行情（涨跌停潮/熔断）ρ 会失真。")
    io.open("output/intraday_amount.txt", "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main()
