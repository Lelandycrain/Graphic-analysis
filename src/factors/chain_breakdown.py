# -*- coding: utf-8 -*-
"""通用产业链拆解：把任意概念的涨停股，按 **THS 一级/二级行业 → 链条位置** 归位。

为什么要它：`chain_map` 只手工维护了少数主题（机器人 / AI算力 等）；
但复盘时**每个主线/支线都该能看出「上游/中游/下游」分布**。
本模块用「行业 → 链位」映射表做通用拆解，不依赖手工链定义。

口径声明（重要）：
    · 位置判定是**行业属性**，不是当日资金行为 —— 只做归因，不进打分；
    · 同一概念跨行业时，输出各位置的家数与代表股，由人判断是"下游点火"还是"上游瓶颈"；
    · 未收录的一级行业归为「其他」，不臆测。
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

# THS 一级行业 → 链条位置
POSITION: Dict[str, str] = {
    # 上游：资源 / 原材料 / 农产品 / 能源
    "有色金属": "上游", "煤炭": "上游", "石油石化": "上游", "钢铁": "上游",
    "基础化工": "上游", "农林牧渔": "上游", "建筑材料": "上游", "非银金融": "其他",
    # 中游：制造 / 电子 / 设备 / 医药制造
    "电子": "中游", "电力设备": "中游", "机械设备": "中游", "汽车": "中游",
    "国防军工": "中游", "医药生物": "中游", "计算机": "中游", "通信": "中游",
    "轻工制造": "中游", "纺织服饰": "中游", "环保": "中游", "建筑装饰": "中游",
    # 下游：消费 / 渠道 / 服务
    "食品饮料": "下游", "家用电器": "下游", "商贸零售": "下游", "社会服务": "下游",
    "美容护理": "下游", "传媒": "下游", "交通运输": "下游", "公用事业": "下游",
    "房地产": "下游", "银行": "下游", "综合": "其他",
}


def position_of(h1: str) -> str:
    return POSITION.get((h1 or "").strip(), "其他")


def chain_breakdown(
    codes: Iterable[str],
    stock_meta: Mapping[str, Mapping[str, Any]],
    names: Optional[Mapping[str, str]] = None,
    reasons: Optional[Mapping[str, str]] = None,
    top: int = 3,
) -> Dict[str, Any]:
    """概念/板块的涨停股 → 按「上游/中游/下游/其他」归位。

    `stock_meta`：{code: {"h1": 一级行业, "h2":…, "h3":…, "region":…}}
    返回 {parts: {位置: {n, reps, h3}}, order: [...], total, shares}
    """
    names = names or {}
    reasons = reasons or {}
    buckets: Dict[str, List[str]] = defaultdict(list)
    h3_of: Dict[str, Counter] = defaultdict(Counter)
    for c in codes:
        m = stock_meta.get(c) or {}
        pos = position_of(m.get("h1") or "")
        buckets[pos].append(c)
        h3_of[pos][m.get("h3") or "未分类"] += 1
    order = [p for p in ("上游", "中游", "下游", "其他") if buckets.get(p)]
    total = sum(len(v) for v in buckets.values()) or 1
    parts = {}
    for p in order:
        cs = buckets[p]
        reps = []
        for c in cs[:top]:
            nm = names.get(c) or ""
            rn = (reasons.get(c) or "").split("+")[0]
            reps.append("%s %s%s" % (c, nm, ("(%s)" % rn) if rn else ""))
        parts[p] = {"n": len(cs), "share": len(cs) / total,
                    "h3": h3_of[p].most_common(3), "reps": reps}
    return {"parts": parts, "order": order, "total": len(set(sum(buckets.values(), []))),
            "flow": " → ".join(order) if order else "无"}


def format_chain_breakdown(res: Mapping[str, Any]) -> str:
    """一行输出：上游 2（化学原料 1…）｜中游 5（化学制剂 4…）｜下游 3。"""
    if not res or not res.get("parts"):
        return "无数据"
    segs = []
    for p in res["order"]:
        v = res["parts"][p]
        h3 = "、".join("%s%d" % (k, n) for k, n in v["h3"][:2])
        segs.append("%s %d（%s）" % (p, v["n"], h3 or "-"))
    return "｜".join(segs)
