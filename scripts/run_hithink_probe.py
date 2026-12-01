# -*- coding: utf-8 -*-
"""同花顺官方 API 探针（v7.01：按官方文档逐接口验证 + 权限区分）。

用法：
    $env:HITHINK_FINANCE_API_KEY="xxxx"      # https://fuyao.aicubes.cn/admin/
    py run_hithink_probe.py [YYYYMMDD]

产物：output/hithink_probe.txt
    只写摘要与字段名；**不写 Key、不写预签名 URL**。
    结果分三类：OK / 无权限(2003，端内专用) / ERR(参数或服务异常)
"""
from __future__ import annotations

import datetime as dt
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.data import hithink as H  # noqa: E402

D = sys.argv[1] if len(sys.argv) > 1 else dt.datetime.now().strftime("%Y%m%d")
OUT = os.path.join("output", "hithink_probe.txt")
os.makedirs("output", exist_ok=True)
o = io.open(OUT, "w", encoding="utf-8")


def w(s=""):
    o.write(str(s) + "\n")
    o.flush()


w("同花顺官方 API 探针  %s  日期=%s" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M"), D))
_p = H.ping()
w("连通性：HTTP=%s code=%s message=%s has_key=%s"
  % (_p.get("http"), _p.get("code"), _p.get("message"), _p.get("has_key")))
if not H.enabled():
    w("")
    w("⚠️ 未设置 HITHINK_FINANCE_API_KEY → 只能看连通性，无法探接口。")
    w("   1) https://fuyao.aicubes.cn/admin/ 生成 Key（或改用 CLI OAuth，见 docs）")
    w('   2) $env:HITHINK_FINANCE_API_KEY="你的Key"')
    w("   3) py run_hithink_probe.py")
    o.close()
    print("no key ->", OUT)
    raise SystemExit(0)

rows = []


def case(name, fn):
    try:
        v = fn()
        if isinstance(v, list):
            desc = "list[%d]%s" % (len(v),
                                   (" fields=" + ",".join(sorted(v[0].keys())[:10])) if v else "")
        elif isinstance(v, dict):
            desc = "dict keys=" + ",".join(sorted(v.keys())[:10])
        else:
            desc = str(v)[:90]
        rows.append((name, "OK", desc))
    except H.HithinkUnavailable:
        rows.append((name, "NO_KEY", "-"))
    except H.HithinkError as e:
        tag = "无权限" if e.is_permission else "ERR"
        rows.append((name, tag, "code=%s %s" % (e.code, str(e.message)[:80])))
    except Exception as e:  # noqa: BLE001
        rows.append((name, "ERR", "%s: %s" % (type(e).__name__, str(e)[:80])))


Y = (dt.datetime.strptime(D, "%Y%m%d") - dt.timedelta(days=400)).strftime("%Y%m%d")
D10 = (dt.datetime.strptime(D, "%Y%m%d") - dt.timedelta(days=10)).strftime("%Y%m%d")

# —— 基础 ——
case("标的检索 茅台", lambda: H.ticker_search("贵州茅台", 3))
case("代码表 a-share", lambda: H.tickers_list("a-share", limit=5))
case("交易日历 近10日", lambda: H.trading_days(D10, D))
# —— 行情 ——
case("个股快照 600519/000001", lambda: H.snapshot(["600519", "000001"]))
case("个股日K 600519(400天)", lambda: H.history("600519", Y, D))
case("批量日K x2", lambda: H.history_batch(["600519", "000001"], Y, D))
case("指数快照 上证/深成/创业板",
     lambda: H.index_snapshot(["000001.SH", "399001.SZ", "399006.SZ"]))
case("指数日K 上证", lambda: H.index_history("000001.SH", Y, D))
# —— 特色数据（我们最缺）——
case("涨停池 %s" % D, lambda: H.limit_up_pool(D))
case("跌停池 %s" % D, lambda: H.limit_down_pool(D))
case("炸板池 %s" % D, lambda: H.limit_break_pool(D))
case("连板天梯", lambda: H.limit_up_ladder())
case("涨停统计 %s" % D, lambda: H.limit_up_statistics(D))
case("龙虎榜 %s" % D, lambda: H.dragon_tiger(D))
case("龙虎榜-机构榜", lambda: H.dragon_tiger(D, "org"))
case("热股榜", lambda: H.hot_stock_list("day", 10))
case("飙升榜", lambda: H.skyrocket_list("day", 10))
case("历史热股 %s" % D, lambda: H.hot_stock_history(D))
case("异动原因（2 只）", lambda: H.anomaly_analysis_stock(["600519", "000001"]))
case("异动原因列表", lambda: H.anomaly_analysis_list())
case("严重异动/重点监控(当前)", lambda: H.abnormal_monitor("current", 10))
# —— 竞价 ——
case("集合竞价快照", lambda: H.auction_snapshot(["600519", "000001"]))
case("竞价基准", H.auction_benchmark)
case("竞价机会 %s" % D, lambda: H.auction_opportunities(D, size=5))
# —— 指数/板块（替代逐股反查）——
case("板块目录 概念", lambda: H.index_catalog("cn_concept"))
case("板块目录 行业", lambda: H.index_catalog("industry"))
case("板块目录 地域", lambda: H.index_catalog("region"))
case("成分股 白酒概念", lambda: H.index_constituents("886042.TI"))
case("个股→概念/行业/地域", lambda: H.sector_memberships(["600519", "000001"]))
# —— 财务/估值 ——
case("利润表 600519(年报4期)", lambda: H.financials("income", "600519", limit=4))
case("批量资产负债表 x2", lambda: H.financials_batch("balance", ["600519", "000001"], limit=2))
case("财务指标 600519 2025-1", lambda: H.financial_indicators("600519", "2025-1"))
case("估值 600519/000001", lambda: H.valuations(["600519", "000001"]))
# —— 资讯 ——
case("快讯 tag=21103", lambda: H.news_flash(21103, "0"))
case("异动解读 区间", lambda: H.news_anomaly_analysis(D10, D))
# —— 导出 / 基金 ——
case("dump 字段名(不打印URL)", lambda: H.dump_meta("daily-k-10d"))
case("ETF 快照 510300", lambda: H.fund_snapshot(["510300"]))

w("")
w("%-30s %-8s %s" % ("测试", "结果", "摘要"))
for n, st, d in rows:
    w("%-30s %-8s %s" % (n, st, d))
ok = sum(1 for _, s, _ in rows if s == "OK")
perm = sum(1 for _, s, _ in rows if s == "无权限")
bad = sum(1 for _, s, _ in rows if s == "ERR")
w("")
w("通过 %d / %d（无权限 %d，失败 %d）" % (ok, len(rows), perm, bad))
if perm:
    w("说明：无权限 = code 2003，官方标为「同花顺AI客户端端内专用」，不是本项目代码问题。")
o.close()
print("done ->", OUT, "ok=%d perm=%d err=%d" % (ok, perm, bad))
