# -*- coding: utf-8 -*-
"""第 4 项：用「全量概念成员」重算当日「涨停/成分比」，与旧口径（概念页 5 页截断）对比。

用法：py run_concept_ratio_check.py [YYYYMMDD]
产物：output/concept_ratio_check.txt

旧口径 = THS 概念页翻页（未登录最多 5 页）：机器人概念只拿到 76~180 只
新口径 = 逐股反查后全量成员（机器人概念 1241 只）
"""
from __future__ import annotations

import io
import json
import os
import sys

DATE = sys.argv[1] if len(sys.argv) > 1 else "20261124"
MEM = "data/cache/chain_members.json"
OUT = "output/concept_ratio_check.txt"

# 旧口径（概念页截断）实测值：来自 v6.30/v6.31 报告
OLD = {"机器人概念": 76, "人形机器人": 50, "减速器": 50, "PCB概念": 50,
       "先进封装": 50, "数据中心(AIDC)": 50, "算力租赁": 50, "液冷服务器": 50,
       "稀土永磁": 58, "自动化装备": 100, "共封装光学(CPO)": 50,
       "存储芯片": 50, "多模态AI": 50, "铜缆高速连接": 49, "传感器": 50}

data = json.load(open("_rv_data.json", encoding="utf-8"))
hist = data["hist"]
day = hist.get(DATE) or hist[sorted(hist)[-1]]
zt = {str(x.get("c")).zfill(6) for x in (day.get("zt_pool") or [])}
zb = {str(x.get("c")).zfill(6) for x in (day.get("zb_pool") or [])}

mem = json.load(open(MEM, encoding="utf-8")).get("members") or {}
L = [f"概念「涨停/成分比」重算（{DATE}；涨停 {len(zt)}、炸板 {len(zb)}）", "=" * 76,
     "概念                 全量成分  涨停  新比例   旧成分  旧比例   备注"]
for k, v in sorted(mem.items()):
    name = v.get("name") or k
    codes = {str(c).zfill(6) for c in v.get("codes") or []}
    n_new = len(codes)
    hit = len(zt & codes)
    hzb = len(zb & codes)
    r_new = (hit / n_new) if n_new else 0
    n_old = OLD.get(name)
    if n_old:
        r_old = hit / n_old
        note = "旧口径分母偏小→比例偏高" if r_new < r_old else ""
        L.append(f"{name:<18} {n_new:>7}  {hit:>4}  {r_new:>7.2%}  {n_old:>6}  {r_old:>7.2%}   {note}"
                 + (f"｜炸板 {hzb}" if hzb else ""))
    else:
        L.append(f"{name:<18} {n_new:>7}  {hit:>4}  {r_new:>7.2%}  {'-':>6}  {'-':>7}")
os.makedirs("output", exist_ok=True)
io.open(OUT, "w", encoding="utf-8").write("\n".join(L) + "\n")
print("\n".join(L))
