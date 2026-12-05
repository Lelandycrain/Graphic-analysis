# -*- coding: utf-8 -*-
"""官方快讯入库 + 与当日涨停原因交叉（v7.16）。

用法：
    py run_news_flash.py [YYYYMMDD] [--pages 8] [--tags 21103,21105] [--hours 12]

产物：
    data/cache/news_flash/news_flash_<date>.jsonl   全量快讯（按 id 去重、增量追加）
    output/news_flash_<date>.txt                    交叉命中报告
"""
from __future__ import annotations

import datetime as dt
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.data import hithink as H  # noqa: E402
from src.factors import news_flash as NF  # noqa: E402

args = sys.argv[1:]
D = next((a for a in args if a.isdigit() and len(a) == 8),
         (dt.datetime.now() - dt.timedelta(days=dt.datetime.now().weekday() - 4
                                           if dt.datetime.now().weekday() >= 5 else 0)
          ).strftime("%Y%m%d"))
PAGES = int(args[args.index("--pages") + 1]) if "--pages" in args else 8
HOURS = float(args[args.index("--hours") + 1]) if "--hours" in args else 0.0
TAGS = (tuple(int(x) for x in args[args.index("--tags") + 1].split(","))
        if "--tags" in args else NF.DEFAULT_TAGS)

OUT = os.path.join("output", "news_flash_%s.txt" % D)
os.makedirs("output", exist_ok=True)
o = io.open(OUT, "w", encoding="utf-8")


def w(s=""):
    o.write(str(s) + "\n")
    o.flush()


w("官方快讯入库 + 涨停原因交叉  %s   目标日 %s" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M"), D))
w("")
if not H.enabled():
    w("⚠️ 未配置 API Key → 跳过（不影响复盘）")
    o.close()
    print("no key -> skip")
    raise SystemExit(0)

# 1) 抓快讯
cut = None
if HOURS:
    cut = int((dt.datetime.strptime(D + " 15:00", "%Y%m%d %H:%M")
               - dt.timedelta(hours=HOURS)).timestamp() * 1000)
items = NF.collect(TAGS, max_pages=PAGES, min_ms=cut)
w("① 快讯：tags=%s ｜ 抓到 %d 条" % (list(TAGS), len(items)))
if items:
    w("   时间范围 %s ~ %s"
      % (dt.datetime.fromtimestamp(items[-1]["create_time_ms"] / 1000).strftime("%m-%d %H:%M"),
         dt.datetime.fromtimestamp(items[0]["create_time_ms"] / 1000).strftime("%m-%d %H:%M")))
w("   入库：%s" % NF.save_daily(items, D))

# 2) 当日涨停原因
reasons, pool_n = [], 0
try:
    pool = H.limit_up_pool(D)
    pool_n = len(pool)
    reasons = [x.get("limit_up_reason") or "" for x in pool]
except H.HithinkError as e:
    w("② 涨停池取不到（code=%s），改用本地池历史" % e.code)
    try:
        import json

        from src.data import compat as _compat
        rows = _compat.load_pool_history_list("ths")
        cur = next((x for x in rows if str(x.get("date")) == D), None)
        pool_n = (cur or {}).get("zt") or 0
    except Exception:  # noqa: BLE001
        pass
kws = NF.split_reasons(reasons)
w("② 涨停池 %d 只（有原因 %d 条）→ 催化词 %d 个，Top10：%s"
  % (pool_n, sum(1 for r in reasons if r), len(kws),
     "、".join("%s×%d" % (k, v) for k, v in kws.most_common(10))))

# 3) 交叉
matched = NF.match(items, kws, limit=30)
w("")
w("③ 交叉结果：")
for ln in NF.format_lines(matched, len(items), len(kws)):
    w(ln)
w("")
w("说明：官方快讯**没有红字/重要度字段**，这里是“自建重要性”——用当日涨停原因的词组匹配标题/摘要；")
w("      与 run_news_red.py（THS color=2 + 财联社 level=A）**互补**，不是替代。")
o.close()
print("done ->", OUT)
