# -*- coding: utf-8 -*-
"""B1 对账：同花顺官方 API ↔ 本项目抓取结果（逐项比对，输出差异清单）。

用法：
    py run_hithink_reconcile.py [YYYYMMDD]        # 默认 20261127

比对项：
    涨停家数 / 涨停代码集合 / 连板家数 / 最高板 / 炸板家数 / 跌停家数 / 封板率
    + 官方 page_boards / exact_boards 与本地连板分布
产物：output/hithink_reconcile_<date>.txt
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.data import hithink as H  # noqa: E402

D = sys.argv[1] if len(sys.argv) > 1 else "20261127"
OUT = os.path.join("output", "hithink_reconcile_%s.txt" % D)
os.makedirs("output", exist_ok=True)
o = io.open(OUT, "w", encoding="utf-8")


def w(s=""):
    o.write(str(s) + "\n")
    o.flush()


def local_pool(date: str):
    """读本地池历史（run_pool_history.py 落盘）。"""
    p = "data/cache/pool_history_ths.json"
    if not os.path.exists(p):
        return None
    rows = json.load(io.open(p, encoding="utf-8"))
    for x in rows:
        if str(x.get("date")) == date:
            return x
    return None


def tk(s):
    return str(s or "").split(".")[0].zfill(6)


w("B1 对账  同花顺官方 API ↔ 本项目抓取")
w("时间 %s   交易日 %s" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M"), D))
w("Key 来源：%s" % ("环境变量" if (os.environ.get(H.KEY_ENV) or "").strip() else "Key 文件/无"))
w("")

if not H.enabled():
    w("⚠️ 未检测到 API Key：请按 docs/同花顺官方API接入说明.md 配置后重跑。")
    o.close()
    print("no key ->", OUT)
    raise SystemExit(2)

L = local_pool(D)
if L is None:
    w("⚠️ 本地无 %s 的池历史（data/cache/pool_history_ths.json）" % D)
    o.close()
    print("no local ->", OUT)
    raise SystemExit(2)

w("=== 0. 本地（抓取）口径 ===")
for k in ("zt", "zt_history", "zb", "dt", "lianban", "max_board", "seal_rate"):
    w("  %-11s %s" % (k, L.get(k)))
lz = {tk(c) for c in (L.get("zt_codes") or [])}
w("  zt_codes    %d 个" % len(lz))

w("")
w("=== 1. 官方：涨停池 / 炸板池 / 跌停池 ===")
up = H.limit_up_pool(D)
br = H.limit_break_pool(D)
dn = H.limit_down_pool(D)
ou = {tk(x.get("ticker") or x.get("thscode")) for x in up}
ob = {tk(x.get("ticker") or x.get("thscode")) for x in br}
od = {tk(x.get("ticker") or x.get("thscode")) for x in dn}
w("  涨停 %d ｜ 炸板 %d ｜ 跌停 %d" % (len(up), len(br), len(dn)))

w("")
w("=== 2. 逐项比对 ===")
w("  项                本地      官方      差")
w("  涨停家数          %-9s %-9s %+d" % (L.get("zt"), len(up), len(up) - int(L.get("zt") or 0)))
w("  炸板家数          %-9s %-9s %+d" % (L.get("zb"), len(br), len(br) - int(L.get("zb") or 0)))
w("  跌停家数          %-9s %-9s %+d" % (L.get("dt"), len(dn), len(dn) - int(L.get("dt") or 0)))
lb_o = sum(1 for x in up if int(x.get("continue_day_cnt") or 1) >= 2)
mx_o = max([int(x.get("continue_day_cnt") or 1) for x in up] or [0])
w("  连板家数(≥2板)    %-9s %-9s %+d" % (L.get("lianban"), lb_o, lb_o - int(L.get("lianban") or 0)))
w("  最高板            %-9s %-9s %+d" % (L.get("max_board"), mx_o, mx_o - int(L.get("max_board") or 0)))

w("")
w("=== 3. 代码集合差异 ===")
only_l = sorted(lz - ou)
only_o = sorted(ou - lz)
inter = lz & ou
w("  交集 %d ｜ 仅本地 %d ｜ 仅官方 %d" % (len(inter), len(only_l), len(only_o)))
if len(lz):
    w("  一致率(Jaccard) %.1f%%（交集/并集 = %d/%d）"
      % (100.0 * len(inter) / len(lz | ou) if (lz | ou) else 0, len(inter), len(lz | ou)))
name = {tk(x.get("ticker") or x.get("thscode")): x.get("name") for x in up}
if only_l:
    w("  仅本地有（官方涨停池无）：")
    for c in only_l[:25]:
        w("    %s" % c)
if only_o:
    w("  仅官方有（本地未收录）：")
    for c in only_o[:25]:
        w("    %s %s" % (c, name.get(c, "")))
w("")
w("=== 4. 涨停统计 / 连板天梯（官方独有口径） ===")
try:
    st = H.limit_up_statistics(D)
    w("  trade_date=%s seal_rate=%s 打开家数=%s 封板家数=%s 基数=%s"
      % (st.get("trade_date"), st.get("seal_rate"), st.get("open_stock_count"),
         st.get("limit_up_stock_count"), st.get("touched_limit_up_stock_count")))
    for b in st.get("page_boards") or []:
        w("    page %-10s 家数 %-5s 晋级率 %s" % (b.get("board_level"), b.get("stock_count"),
                                                b.get("promotion_rate")))
    ex = st.get("exact_boards") or []
    if ex:
        w("    exact 板数分布：" + "、".join("%s板×%s" % (x.get("board_num"), x.get("stock_count"))
                                          for x in ex))
    if st.get("seal_rate") is not None and L.get("seal_rate") is not None:
        w("  封板率对比：本地 %.4f ｜ 官方 %.4f ｜ 差 %+.4f"
          % (float(L["seal_rate"]), float(st["seal_rate"]),
             float(st["seal_rate"]) - float(L["seal_rate"])))
except H.HithinkError as e:
    w("  涨停统计不可用：code=%s %s" % (e.code, e.message))
try:
    lad = H.limit_up_ladder()
    days = (lad.get("window") or {}).get("date_list") or []
    w("  连板天梯：%d 个交易日（最新 %s）｜caps=%s"
      % (len(days), days[0] if days else "-", (lad.get("window") or {}).get("board_caps")))
    today = next((x for x in (lad.get("item") or []) if x.get("date") == D), None)
    if today:
        cnt = {k: len(v or []) for k, v in (today.get("boards") or {}).items()}
        w("    %s 各板位家数：%s" % (D, cnt))
except H.HithinkError as e:
    w("  连板天梯不可用：code=%s %s" % (e.code, e.message))

w("")
w("=== 5. 本地连板分布（按 continue_day 近似，仅供对照） ===")
w("  官方 continue_day_cnt 分布：" + "、".join(
    "%s板×%d" % (k, v) for k, v in sorted(Counter(
        int(x.get("continue_day_cnt") or 1) for x in up).items(), reverse=True)))
w("  官方 continue_day_text 样例：" + "、".join(
    sorted({str(x.get("continue_day_text")) for x in up})[:10]))
w("")
w("=== 6. 附：官方炸板前 5（含开板次数，本地此前只有家数） ===")
for x in sorted(br, key=lambda y: -(y.get("open_times") or 0))[:5]:
    w("  %s %-6s 开板 %-2s 次 首封 %-5s 换手 %s%% 成交额 %.2f 亿"
      % (tk(x.get("ticker")), x.get("name"), x.get("open_times"),
         x.get("first_seal_time") or "-", x.get("turnover_ratio_pct"),
         float(x.get("turnover") or 0) / 1e8))

w("")
w("结论口径：① 家数一致 = 池子口径对齐；② 代码集合一致率 ≥95% = 可用官方替代抓取；")
w("          ③ 连板家数差异要区分「≥2 板」与项目内定义（首板是否计入），不得混用。")
o.close()
print("done ->", OUT)
