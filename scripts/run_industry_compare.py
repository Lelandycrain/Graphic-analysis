# -*- coding: utf-8 -*-
"""同花顺三级行业 vs 东财行业（code_industry.json）对比。

用法：py run_industry_compare.py
产物：output/industry_compare.txt

对比口径：
    同花顺：h1（一级）/ h2（二级）/ h3（三级），来自 F10 field.html 「三级行业分类：A -- B -- C（共 N 家）」
    东财：  code_industry.json = {code: [细分行业, 行业, 大类]}（三级）
    对标： THS.h3 ↔ 东财[0]（细分）；THS.h2 ↔ 东财[1]（行业）
"""
from __future__ import annotations

import io
import json
import os
import time
from collections import Counter

THS = os.path.join("data", "cache", "ths_industry_map.json")
EM = os.path.join("data", "cache", "code_industry.json")
SC = os.path.join("data", "cache", "ths_stock_concepts.json")
OUT = os.path.join("output", "industry_compare.txt")


def main() -> None:
    ths = json.loads(io.open(THS, encoding="utf-8").read()) if os.path.exists(THS) else {}
    ind = (ths.get("industries") or {})
    sc = json.loads(io.open(SC, encoding="utf-8").read()).get("data") or {}
    em = json.loads(io.open(EM, encoding="utf-8").read()) if os.path.exists(EM) else {}

    # 展开 THS：code -> (h1,h2,h3)
    code2ths = {}
    for h1, v1 in ind.items():
        for h2, v2 in v1.items():
            for h3, codes in v2.items():
                for c in codes:
                    code2ths[str(c).zfill(6)] = (h1, h2, h3)
    n_h1 = len(ind)
    n_h2 = sum(len(v1) for v1 in ind.values())
    n_h3 = sum(len(v2) for v1 in ind.values() for v2 in v1.values())

    L = []
    L.append("同花顺三级行业 vs 东财行业（code_industry.json）")
    L.append("=" * 70)
    L.append(f"THS 覆盖：股票 {len(code2ths)} 只（缓存 {len(sc)}）｜一级 {n_h1}｜二级 {n_h2}｜三级 {n_h3}")
    L.append(f"东财 覆盖：股票 {len(em)} 只")

    common = sorted(set(code2ths) & set(em))
    L.append(f"两边都有：{len(common)} 只")
    if not common:
        L.append("\n（THS 行业尚未抓到，先跑 run_ths_concepts.py）")
        io.open(OUT, "w", encoding="utf-8").write("\n".join(L) + "\n")
        print("\n".join(L))
        return

    same_h3 = sum(1 for c in common if code2ths[c][2] == (em[c][0] if em[c] else ""))
    same_h2 = sum(1 for c in common if code2ths[c][1] == (em[c][1] if len(em[c]) > 1 else ""))
    L.append(f"三级完全一致：{same_h3}/{len(common)} = {same_h3/len(common):.1%}")
    L.append(f"二级完全一致：{same_h2}/{len(common)} = {same_h2/len(common):.1%}")

    # 不一致样例：THS h3 -> 东财细分 的转移矩阵 Top
    pair = Counter((code2ths[c][2], em[c][0] if em[c] else "") for c in common
                   if code2ths[c][2] != (em[c][0] if em[c] else ""))
    L.append("\n不一致 Top15（THS 三级 → 东财 细分）：")
    for (a, b), n in pair.most_common(15):
        L.append(f"  {a or '-'}  →  {b or '-'} ：{n} 只")

    # 行业数量对比（三级 vs 东财细分）
    ths_cnt = Counter(v[2] for v in code2ths.values())
    em_cnt = Counter(v[0] for v in em.values() if v)
    L.append(f"\nTHS 三级行业数 {len(ths_cnt)}｜东财细分行业数 {len(em_cnt)}")
    L.append("THS 三级（家数 Top10）：" + "、".join(f"{k}({v})" for k, v in ths_cnt.most_common(10)))
    L.append("东财细分（家数 Top10）：" + "、".join(f"{k}({v})" for k, v in em_cnt.most_common(10)))

    # ===== 映射表：THS 三级 → 东财细分（多数票）=====
    votes: dict = {}
    for c in common:
        h3 = code2ths[c][2]
        e0 = em[c][0] if em[c] else ""
        if not h3 or not e0:
            continue
        votes.setdefault(h3, Counter())[e0] += 1
    mapping = {}
    for h3, cnt in votes.items():
        total = sum(cnt.values())
        em_name, n = cnt.most_common(1)[0]
        mapping[h3] = {"em": em_name, "n": n, "total": total, "ratio": round(n / total, 4)}
    mp = os.path.join("data", "cache", "industry_map_ths2em.json")
    io.open(mp, "w", encoding="utf-8").write(json.dumps(
        {"updated": time.strftime("%Y-%m-%d %H:%M:%S"), "map": mapping}, ensure_ascii=False))

    L.append(f"\n映射表（THS 三级 → 东财细分，多数票）：{len(mapping)} 条 → {mp}")
    one2one = sum(1 for v in mapping.values() if v["ratio"] >= 0.999)
    L.append(f"  一对一（同层级完全对齐）：{one2one}/{len(mapping)} = {one2one/len(mapping):.1%}")
    weak = [(k, v) for k, v in mapping.items() if v["ratio"] < 0.5][:10]
    if weak:
        L.append("  多数票不足 50%（说明两套体系分歧大）：")
        for k, v in weak:
            L.append(f"    {k} → {v['em']}（{v['n']}/{v['total']}）")

    os.makedirs("output", exist_ok=True)
    io.open(OUT, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
