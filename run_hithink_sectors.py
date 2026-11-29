# -*- coding: utf-8 -*-
"""B3：用官方 API 秒级取「个股 → 概念/行业/地域」，替代 5657 次 F10 抓取。

用法：
    py run_hithink_sectors.py            # 全量（57 批 × 100 只）
    py run_hithink_sectors.py --limit 500  # 只做前 500 只（试跑）

产物：
    data/cache/hithink_sectors.json      个股→板块（catalog + data）
    output/hithink_sectors.txt           覆盖/对比报告
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.data import hithink as H  # noqa: E402

args = sys.argv[1:]
LIMIT = int(args[args.index("--limit") + 1]) if "--limit" in args else 0
OUT_JSON = os.path.join("data", "cache", "hithink_sectors.json")
PARTIAL = os.path.join("data", "cache", "hithink_sectors.partial.json")
RESUME = "--resume" in args
OUT_TXT = os.path.join("output", "hithink_sectors.txt")
os.makedirs("output", exist_ok=True)
os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
o = io.open(OUT_TXT, "w", encoding="utf-8")


def w(s=""):
    o.write(str(s) + "\n")
    o.flush()


w("B3 官方板块映射（个股 → 概念/行业/地域/特色）  %s"
  % dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
w("")
if not H.enabled():
    w("⚠️ 未配置 API Key")
    o.close()
    print("no key")
    raise SystemExit(2)

# 1) 目录（概念/行业/地域/特色）
w("=== 1. 板块目录（catalog，单 tag 全量） ===")
catalog = {}
for tag in ("cn_concept", "industry", "region", "tszs"):
    try:
        item = H.index_catalog(tag)
        catalog[tag] = [{"thscode": x.get("thscode"), "name": x.get("name")} for x in item]
        w("  %-11s %d 个（示例：%s）"
          % (tag, len(item), "、".join(str(x.get("name")) for x in item[:5])))
    except H.HithinkError as e:
        w("  %-11s 失败 code=%s %s" % (tag, e.code, e.message))
        catalog[tag] = []

# 2) 股票池
w("")
w("=== 2. 股票池 ===")
try:
    codes = H.all_a_share_codes()
except H.HithinkError as e:
    w("  取代码表失败：code=%s %s" % (e.code, e.message))
    codes = []
if not codes:
    w("  回退本地 ths_stock_concepts.json 的键")
    try:
        codes = sorted(json.load(io.open("data/cache/ths_stock_concepts.json",
                                         encoding="utf-8"))["data"].keys())
    except Exception:  # noqa: BLE001
        codes = []
if LIMIT:
    codes = codes[:LIMIT]
w("  %d 只" % len(codes))

# 3) 逐股反查（100 只/批）
w("")
w("=== 3. 逐股反查（≤100 只/次） ===")
data, fail = {}, 0
if RESUME and os.path.exists(PARTIAL):
    try:
        data = json.load(io.open(PARTIAL, encoding="utf-8")).get("data") or {}
        w("  续跑：已有 %d 只" % len(data))
    except Exception:  # noqa: BLE001
        data = {}
todo = [c for c in codes if c not in data]
for i in range(0, len(todo), 100):
    chunk = todo[i:i + 100]
    try:
        got = H.sector_memberships(chunk)
        for k, v in got.items():
            data[k] = {"cn_concept": [], "industry": [], "region": [], "tszs": []}
            for x in v:
                t = x.get("type")
                if t in data[k]:
                    data[k][t].append({"thscode": x.get("thscode"), "name": x.get("name")})
        n_done = min(i + 100, len(todo))
        if (i // 100 + 1) % 5 == 0 or n_done >= len(todo):
            w("  进度 %d/%d（累计 %d 只）" % (n_done, len(todo), len(data)))
            json.dump({"updated_at": dt.datetime.now().isoformat(timespec="seconds"),
                       "catalog": catalog, "data": data},
                      io.open(PARTIAL, "w", encoding="utf-8"), ensure_ascii=False)
    except H.HithinkError as e:
        fail += 1
        w("  批次 %d 失败 code=%s %s" % (i // 100 + 1, e.code, str(e.message)[:80]))
    if fail > 8:
        w("  连续失败过多，终止（已保存断点，可 --resume）")
        break

w("  覆盖 %d / %d 只（失败批次 %d）" % (len(data), len(codes), fail))

# 4) 对比本地缓存
w("")
w("=== 4. 与本地 THS 抓取缓存对比（data/cache/ths_stock_concepts.json） ===")
try:
    local = json.load(io.open("data/cache/ths_stock_concepts.json", encoding="utf-8"))["data"]
except Exception:  # noqa: BLE001
    local = {}
if local:
    inter = set(local) & set(data)
    w("  股票交集 %d（本地 %d / 官方 %d）" % (len(inter), len(local), len(data)))
    # 行业名集合对比（本地 h3 = 三级行业 vs 官方 industry 指数名）
    lh3 = {(v or {}).get("h3") for v in local.values() if isinstance(v, dict)}
    lh3 = {x for x in lh3 if x}
    oi = {x["name"] for x in catalog.get("industry", []) if x.get("name")}
    w("  本地三级行业 %d 个 ｜ 官方行业指数 %d 个 ｜ 名称交集 %d"
      % (len(lh3), len(oi), len(lh3 & oi)))
    lc = set()
    for v in local.values():
        if isinstance(v, dict):
            lc |= set(v.get("c") or [])
    oc = {x["name"] for x in catalog.get("cn_concept", []) if x.get("name")}
    w("  本地概念 %d 个 ｜ 官方概念 %d 个 ｜ 名称交集 %d（%.1f%%）"
      % (len(lc), len(oc), len(lc & oc), 100.0 * len(lc & oc) / max(1, len(lc))))
    # 抽样一致率：取交集里前 50 只，比 industry 名字是否包含
    import random
    smp = random.Random(42).sample(sorted(inter), min(50, len(inter)))
    same = 0
    for c in smp:
        a = (local.get(c) or {}).get("h3")
        b = {x["name"] for x in data.get(c, {}).get("industry", [])}
        if a and b and any(a in x or x in a for x in b):
            same += 1
    w("  抽样 %d 只行业口径吻合 %d 只（%.0f%%）" % (len(smp), same, 100.0 * same / max(1, len(smp))))
else:
    w("  本地缓存缺失，跳过对比")

# 5) 落盘
payload = {"updated_at": dt.datetime.now().isoformat(timespec="seconds"),
           "source": "hithink official api",
           "catalog": catalog, "data": data}
json.dump(payload, io.open(OUT_JSON, "w", encoding="utf-8"), ensure_ascii=False)
w("")
w("已写 %s（%.1f MB）" % (OUT_JSON, os.path.getsize(OUT_JSON) / 1024 / 1024))
o.close()
print("done ->", OUT_TXT)
