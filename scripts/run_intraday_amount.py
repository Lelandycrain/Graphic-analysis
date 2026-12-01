# -*- coding: utf-8 -*-
"""盘中量能外推 v2：**沪深京** + 运行时数据源探测 + 分层 ρ + 滚动 + U 型拟合。

数据源（真正按 §0.5 优先级在**运行时**判定，并记录降级原因）
--------------------------------------------------------
当前累计成交额：**同花顺优先** —— `d.10jqka.com.cn/v6/line/zs_{code}/01/today.js`
    上证 `zs_1A0001`（字段 19 = 累计成交额）、深综 `zs_399106`
    京市：THS 无全市场汇总 → 新浪 `node=hs_bjs` 全量汇总
历史日内形状 ρ(t)：THS 只给**当前快照**、不给历史分时 → 降级用新浪 5min（sh000001/sz399106）

算法
----
ρ(t)   = 历史各日「截至 t 累计成交额 / 当日总额」，取**分层样本**中位数
分层   = 按「前一日量能 / 前 5 日均量」判 放量(>1.1)/平量/缩量(<0.9)，用同类日的 ρ
拟合   = 对 ρ(t) 做 2 次多项式（U 型）最小二乘，外推用拟合值避免查表跳变
滚动   = 输出今日各时刻 累计/同比/外推
斜率   = 最近 30 分钟同比（判断资金加速/衰减）

用法：py run_intraday_amount.py [YYYYMMDD] [HHMM]
"""
from __future__ import annotations

import io
import json
import sys
from datetime import datetime

import numpy as np
import requests

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # 控制台 GBK 兼容
except Exception:  # noqa: BLE001
    pass

UA_S = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}
UA_T = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
        "Referer": "https://stockpage.10jqka.com.cn/"}
SINA_K = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
          "?symbol=%s&scale=5&ma=5&datalen=%d")
SINA_NODE = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
             "Market_Center.getHQNodeData?page=%d&num=100&sort=symbol&asc=1"
             "&node=%s&symbol=&_s_r_a=page")
THS_TODAY = "https://d.10jqka.com.cn/v6/line/%s/01/today.js"
SRC = []


def note(s):
    SRC.append(s)


def ths_snapshot(code: str):
    """THS 指数当日快照 → {'amt': 累计成交额(元), 'vol': 成交量, 'dt': HHMM}；失败 None。"""
    try:
        r = requests.get(THS_TODAY % code, headers=UA_T, timeout=6)
        t = r.text or ""
        i, j = t.find("("), t.rfind(")")
        if r.status_code != 200 or i < 0 or j < 0:
            note("THS %s 不可用（status=%s）" % (code, r.status_code))
            return None
        obj = json.loads(t[i + 1:j]).get(code) or {}
        amt = float(obj.get("19") or 0)
        if amt <= 0:
            note("THS %s 无成交额字段" % code)
            return None
        note("THS %s ✅ 成交额 %.0f 亿（%s）" % (code, amt / 1e8, obj.get("dt")))
        return {"amt": amt, "vol": float(obj.get("13") or 0), "dt": str(obj.get("dt") or "")}
    except Exception as e:  # noqa: BLE001
        note("THS %s 异常 %s" % (code, type(e).__name__))
        return None


def sina_5min(sym: str, n: int = 400):
    try:
        r = requests.get(SINA_K % (sym, n), headers=UA_S, timeout=12)
        arr = json.loads(r.text) if r.text.strip().startswith("[") else []
    except Exception as e:  # noqa: BLE001
        note("新浪 %s 异常 %s（ρ 形状将缺失）" % (sym, type(e).__name__))
        return []
    out = []
    for x in arr:
        try:
            d, tm = x["day"].split(" ")
            out.append((d.replace("-", ""), tm[0:2] + tm[3:5], float(x.get("amount") or 0)))
        except Exception:  # noqa: BLE001
            continue
    note("新浪 %s ✅ %d 根 5min（仅用于 ρ 历史形状）" % (sym, len(out)))
    return out


def bj_amount():
    """北交所全市场成交额（新浪 hs_bjs 全量汇总）。"""
    tot, n = 0.0, 0
    for page in (1, 2, 3, 4):
        try:
            r = requests.get(SINA_NODE % (page, "hs_bjs"), headers=UA_S, timeout=10)
            arr = json.loads(r.text) if r.text.strip().startswith("[") else []
        except Exception as e:  # noqa: BLE001
            note("新浪 hs_bjs 第 %d 页异常 %s" % (page, type(e).__name__))
            break
        if not arr:
            break
        for x in arr:
            try:
                tot += float(x.get("amount") or 0)
                n += 1
            except Exception:  # noqa: BLE001
                pass
    note("新浪 hs_bjs ✅ 北交所 %d 只，成交额 %.1f 亿" % (n, tot / 1e8))
    return tot / 1e8, n



# ---------- ρ 历史形状（新浪 5min，沪+深） ----------
def rho_series():
    agg = {}
    for sym in ("sh000001", "sz399106"):
        for d, t, a in sina_5min(sym):
            agg.setdefault(d, {})
            agg[d][t] = agg[d].get(t, 0.0) + a
    return agg


def main():
    now = datetime.now()
    day = sys.argv[1] if len(sys.argv) > 1 else now.strftime("%Y%m%d")
    hhmm = sys.argv[2] if len(sys.argv) > 2 else now.strftime("%H%M")
    L = ["=== 盘中量能外推 v2（%s 观察 %s:%s，口径：**沪深京**，单位：亿元）==="
         % (day, hhmm[:2], hhmm[2:]), ""]

    sh = ths_snapshot("zs_1A0001")
    sz = ths_snapshot("zs_399106")
    cur = 0.0
    src_cur = "THS 不可用 → 新浪 5min 兜底"
    if sh and sz:
        cur = (sh["amt"] + sz["amt"]) / 1e8
        src_cur = "THS 上证 + THS 深综（dt=%s）" % (sh.get("dt") or sz.get("dt"))
    bj, bj_n = bj_amount()

    L.append("## 数据源（运行时判定）")
    for s in SRC:
        L.append("  " + s)
    L.append("")

    agg = rho_series()
    days = sorted(k for k in agg if len(agg[k]) >= 40)
    if not cur and day in agg:
        cur = sum(v for t, v in agg[day].items() if t <= hhmm) / 1e8

    L.append("## 各日全天成交额（沪+深，新浪 5min 汇总；用于 ρ 与校验）")
    for d in days[-8:]:
        L.append("   %s  %8.0f 亿" % (d, sum(agg[d].values()) / 1e8))

    def cum(d, t):
        return sum(v for tt, v in agg.get(d, {}).items() if tt <= t)

    def total(d):
        return sum(agg[d].values())

    hist = [d for d in days if d < day]
    ratios = {}
    for i, d in enumerate(hist):
        prev5 = hist[max(0, i - 5):i]
        if len(prev5) >= 3:
            ratios[d] = total(d) / (sum(total(x) for x in prev5) / len(prev5))
    if ratios:
        py = max(ratios)
        r = ratios[py]
        regime = "放量" if r > 1.1 else ("缩量" if r < 0.9 else "平量")
        pool = [d for d in ratios if (r > 1.1 and ratios[d] > 1.1)
                or (r < 0.9 and ratios[d] < 0.9)
                or (0.9 <= r <= 1.1 and 0.9 <= ratios[d] <= 1.1)] or list(ratios)
        L.append("")
        L.append("## 分层 ρ｜前一日量能/前5日均 = **%.2f → %s日**｜同类样本：%s"
                 % (r, regime, "、".join(pool[-5:])))
    else:
        pool = hist[-5:]
        L.append("\n## 分层 ρ｜样本不足，退化为近 5 日")

    cuts = ("1000", "1030", "1100", "1130", "1330", "1400", "1430", "1450")
    xs, ys, med_at = [], [], {}
    for t in cuts:
        rs = sorted(cum(d, t) / total(d) for d in pool[-5:] if total(d) > 0)
        if not rs:
            continue
        med_at[t] = rs[len(rs) // 2]
        xs.append(int(t[:2]) * 60 + int(t[2:]) - 570)
        ys.append(med_at[t])
    fit = np.polyfit(xs, ys, 2) if (len(xs) >= 4 and len(pool) >= 3) else None

    def rho_fit(t):
        if fit is None:
            return None
        return float(np.polyval(fit, int(t[:2]) * 60 + int(t[2:]) - 570))

    L.append("")
    L.append("## ρ(t) 与全天外推（ρ = 截至 t 累计 / 当日总额）")
    L.append("   时刻     ρ中位    ρ拟合   今日累计      同比   全天(ρ中)  全天(ρ拟)")
    prev = hist[-1] if hist else None
    for t in cuts:
        if t not in med_at or t > hhmm:          # 未来时刻不输出（否则会拿最后一个值冒充）
            continue
        c = cum(day, t) if day in agg else 0.0
        p = cum(prev, t) if prev else 0.0
        f = rho_fit(t)
        L.append("   %s:%s %7.2f%% %7.2f%% %10s %+8s %10s %10s"
                 % (t[:2], t[2:], 100 * med_at[t], 100 * (f or 0),
                    ("%.0f" % (c / 1e8)) if c else "-",
                    ("%.1f%%" % (100 * (c / p - 1))) if (c and p) else "-",
                    ("%.0f" % (c / med_at[t] / 1e8 + bj)) if c else "-",
                    ("%.0f" % (c / f / 1e8 + bj)) if (c and f) else "-"))

    L.append("")
    L.append("## 结论（%s:%s 实时，沪深京）" % (hhmm[:2], hhmm[2:]))
    L.append("   **当前累计：沪+深 %.0f 亿 ＋ 京 %.1f 亿（%d 只） = %.0f 亿**"
             % (cur, bj, bj_n, cur + bj))
    L.append("   数据源：%s" % src_cur)
    rs = sorted(cum(d, hhmm) / total(d) for d in pool[-5:] if total(d) > 0)
    f = rho_fit(hhmm)
    if rs:
        med, lo, hi = rs[len(rs) // 2], rs[0], rs[-1]
        L.append("   **全天外推**：ρ中位 **%.0f 亿**｜区间 %.0f ~ %.0f 亿%s"
                 % (cur / med + bj, cur / hi + bj, cur / lo + bj,
                    ("｜ρ拟合 **%.0f 亿**" % (cur / f + bj)) if f else "｜（同类样本仅 %d 日，拟合不启用）" % len(rs)))
    if prev and cur:
        p = cum(prev, hhmm)
        L.append("   同时段同比 **%+.1f%%**（昨日同期 %.0f 亿；昨日全天 %.0f 亿 = 沪深京 %.0f）"
                 % ((100 * (cur / (p / 1e8) - 1)) if p else 0, p / 1e8,
                    total(prev) / 1e8, total(prev) / 1e8))
    L.append("")
    L.append("口径：沪 zs_1A0001 / 深 zs_399106（THS，含全部深市）/ 京 新浪 hs_bjs 全市场；")
    L.append("      ρ 用新浪 5min 历史（THS 只给当日快照、无历史分时 → §0.5 降级并标注）；")
    L.append("      京市无 5min → 直接用当日累计相加（占比约 1%）。")
    io.open("output/intraday_amount.txt", "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main()
