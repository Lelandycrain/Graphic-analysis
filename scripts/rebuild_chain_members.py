# -*- coding: utf-8 -*-
"""用 THS 逐股反查结果（ths_stock_concepts.json）重建 chain_members.json。

替代旧缓存（概念页 5 页截断 ≈180 只），改为**全量反推**：
    概念标签 → 该概念全部成分股（5657 只反查所得）
    行业标签 → h1/h2/h3 命中的全部个股
    地域     → 按省份归集

用法：py rebuild_chain_members.py [YYYYMMDD]
"""
from __future__ import annotations

import io
import json
import os
import sys
from collections import defaultdict

import yaml

from run_chain_fetch import THS_ALIAS

D = sys.argv[1] if len(sys.argv) > 1 else "20261125"
SC_PATH = os.path.join("data", "cache", "ths_stock_concepts.json")
OUT = os.path.join("data", "cache", "chain_members.json")

SC = json.load(io.open(SC_PATH, encoding="utf-8"))["data"]
CM = yaml.safe_load(io.open("config/config.yaml", encoding="utf-8"))["chain_map"]

tags, ind_tags = [], []
for theme, roles in CM.items():
    for role, segs in (roles or {}).items():
        for seg in segs or []:
            tags += [t for t in (seg.get("tags") or []) if t not in tags]
            ind_tags += [t for t in (seg.get("ind_tags") or []) if t not in ind_tags]

concept_of = defaultdict(set)
regions = defaultdict(set)
ind_of = defaultdict(set)
for code, it in SC.items():
    if not isinstance(it, dict):
        continue
    for n in it.get("c") or []:
        concept_of[n].add(code)
    r = (it.get("r") or "").strip()
    if r:
        regions[r].add(code)
    for k in ("h1", "h2", "h3"):
        v = it.get(k)
        if v:
            ind_of[v].add(code)

members, unresolved = {}, []
for t in tags:
    names = [t] + ([THS_ALIAS[t]] if THS_ALIAS.get(t) else [])
    codes, src = set(), "concept"
    for n in names:
        if concept_of.get(n):
            codes |= concept_of[n]
    if not codes:
        for n in names:
            if ind_of.get(n):
                codes |= ind_of[n]
                src = "industry"
    if codes:
        members["THSR_" + t] = {"name": t, "codes": sorted(codes), "source": src,
                                "matched": [n for n in names if concept_of.get(n) or ind_of.get(n)]}
    else:
        unresolved.append(t)
for t in ind_tags:
    if ("THSR_" + t) in members:
        continue
    codes = ind_of.get(t) or set()
    if codes:
        members["THSR_" + t] = {"name": t, "codes": sorted(codes), "source": "industry"}
    else:
        unresolved.append(t)

payload = {
    "fetched": D,
    "source": "ths_rev",
    "members": members,
    "unresolved": unresolved,
    "regions": {k: sorted(v) for k, v in regions.items()},
    "n_stock": len(SC),
}
os.makedirs(os.path.dirname(OUT), exist_ok=True)
io.open(OUT, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False))

print("stocks=%d concepts=%d regions=%d" % (len(SC), len(concept_of), len(regions)))
print("chain tags: %d 命中 %d / 缺失 %d" % (len(tags) + len(ind_tags), len(members), len(unresolved)))
top = sorted(members.items(), key=lambda kv: -len(kv[1]["codes"]))[:8]
for k, v in top:
    print("  %-24s %5d 只（%s）" % (v["name"], len(v["codes"]), v["source"]))
if unresolved:
    print("缺失（THS 无同名概念/行业）：" + "、".join(unresolved))
print("->", OUT)
