# -*- coding: utf-8 -*-
"""同花顺官方 API 连通性与字段探针（首次接入用）。

用法：
    set HITHINK_FINANCE_API_KEY=xxxx        # 从 https://fuyao.aicubes.cn/admin/ 获取
    py run_hithink_probe.py [YYYYMMDD]

产物：output/hithink_probe.txt（只写摘要与字段名，不写 Key / 不写预签名 URL）
"""
from __future__ import annotations

import datetime as dt
import io
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.data import hithink as H  # noqa: E402

D = sys.argv[1] if len(sys.argv) > 1 else dt.datetime.now().strftime("%Y%m%d")
OUT = os.path.join("output", "hithink_probe.txt")
os.makedirs("output", exist_ok=True)
o = io.open(OUT, "w", encoding="utf-8")


def w(s=""):
    o.write(str(s) + "\n")


w("同花顺官方 API 探针  %s  日期=%s" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), D))
if not H.enabled():
    w("")
    w("⚠️ 未设置环境变量 HITHINK_FINANCE_API_KEY，无法探针。")
    w("   1) 打开 https://fuyao.aicubes.cn/admin/ 生成 API Key")
    w("   2) PowerShell:  $env:HITHINK_FINANCE_API_KEY=\"你的Key\"")
    w("   3) 重跑:        py run_hithink_probe.py")
    o.close()
    print("no key ->", OUT)
    raise SystemExit(0)

tests = []


def case(name, fn):
    try:
        v = fn()
        if isinstance(v, list):
            desc = "list[%d] fields=%s" % (len(v), sorted(v[0].keys())[:12] if v else [])
        elif isinstance(v, dict):
            desc = "dict keys=%s" % sorted(v.keys())[:8]
        else:
            desc = str(v)[:80]
        tests.append((name, "OK", desc))
    except Exception as e:  # noqa: BLE001
        tests.append((name, "ERR", "%s: %s" % (type(e).__name__, str(e)[:160])))


case("行情快照 600519/000001", lambda: H.snapshot(["600519", "000001"]))
case("涨停池 %s" % D, lambda: H.limit_up_pool(D))
case("炸板池 %s" % D, lambda: H.limit_break_pool(D))
case("跌停池 %s" % D, lambda: H.limit_down_pool(D))
case("连板天梯", lambda: H.limit_up_ladder())
case("龙虎榜 %s" % D, lambda: H.dragon_tiger(D))
case("热股榜", lambda: H.hot_stock_list())
case("财务指标 600519", lambda: H.financial_indicators("600519", limit=4))
case("估值 600519", lambda: H.valuation_snapshot(["600519"]))
case("指数/板块目录", lambda: H.index_list())
case("日K 600519（近30日）", lambda: H.history("600519",
                                              (dt.datetime.strptime(D, "%Y%m%d") - dt.timedelta(days=40)).strftime("%Y%m%d"), D))
case("dump 签名（不打印 URL）", lambda: "presigned_url 长度=%d" % len(H.dump_url("daily-k-10d")))

w("")
w("%-28s %-4s %s" % ("测试", "结果", "摘要"))
for n, st, d in tests:
    w("%-28s %-4s %s" % (n, st, d))
ok = sum(1 for _, s, _ in tests if s == "OK")
w("")
w("通过 %d / %d" % (ok, len(tests)))
o.close()
print("done ->", OUT, "ok=%d/%d" % (ok, len(tests)))
