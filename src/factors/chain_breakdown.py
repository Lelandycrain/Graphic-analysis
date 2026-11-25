# -*- coding: utf-8 -*-
"""通用产业链拆解：按「该概念的**核心行业**」判定链位，跨行业成员单独列出并说明原因。

为什么改（v6.43）：
    旧版按个股**自身一级行业**硬判位置，产生荒谬结论——机器人概念里
    百傲化学(农药) 被标「上游」、金新农(饲料) 被标「上游」、九阳(小家电) 被标「下游」，
    但它们在该概念中的角色并非养殖/化肥/家电产业链，而是"机器人业务/投资标的"= 跨行业成员。

新口径（三层）：
    ① 先算概念**核心行业**：一级行业计数占比 ≥ `min_core_share`（默认 15%）；
       核心覆盖率 < `core_cover`（默认 60%）→ 判「跨行业标签（无主导环节）」，不做上下游臆测；
    ② 核心行业内的个股 → 一级行业映射；少数三级行业**覆盖**（原料药=上游、医药流通=下游、
       半导体材料/设备=上游、消费电子=下游…）；
    ③ 核心行业外的个股 → 归「跨行业」，附涨停理由说明其为何在该概念里。
    每个位置**列出全部个股**。
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Mapping, Optional

POSITION: Dict[str, str] = {
    "有色金属": "上游", "煤炭": "上游", "石油石化": "上游", "钢铁": "上游",
    "基础化工": "上游", "农林牧渔": "上游", "建筑材料": "上游",
    "电子": "中游", "电力设备": "中游", "机械设备": "中游", "汽车": "中游",
    "国防军工": "中游", "医药生物": "中游", "计算机": "中游", "通信": "中游",
    "轻工制造": "中游", "纺织服饰": "中游", "环保": "中游", "建筑装饰": "中游",
    "食品饮料": "下游", "家用电器": "下游", "商贸零售": "下游", "社会服务": "下游",
    "美容护理": "下游", "传媒": "下游", "交通运输": "下游", "公用事业": "下游",
    "房地产": "下游", "银行": "下游", "非银金融": "其他", "综合": "其他",
}

H3_POSITION: Dict[str, str] = {
    "原料药": "上游", "中药材": "上游", "半导体材料": "上游", "半导体设备": "上游",
    "光学元件": "上游", "稀土": "上游", "磁性材料": "上游",
    "化学制剂": "中游", "中药Ⅲ": "中游", "印制电路板": "中游", "元件": "中游",
    "医药流通": "下游", "药店": "下游", "消费电子": "下游", "品牌化妆品": "下游",
}

ORDER = ("上游", "中游", "下游", "跨界进入", "沾边", "其他")

# 主题关键词（用于区分「跨界进入」与「沾边」；缺省用概念名本身）
THEME_ALIAS: Dict[str, List[str]] = {
    "机器人概念": ["机器人", "人形", "减速器", "执行器", "灵巧手", "丝杠", "伺服"],
    "人形机器人": ["机器人", "人形", "减速器", "执行器", "灵巧手", "丝杠", "伺服"],
    "人工智能": ["AI", "AIGC", "算力", "大模型", "多模态", "智能"],
    "芯片概念": ["芯片", "半导体", "存储", "封装", "晶圆", "光刻"],
    "国企改革": ["国企", "国资", "央企", "混改"],
    "流感": ["流感", "感冒", "退烧", "解热", "布洛芬", "奥司他韦", "止咳"],
    "乡村振兴": ["乡村振兴", "种业", "农机", "水产", "养殖", "饲料", "农业"],
    "医疗器械概念": ["医疗", "器械", "影像", "诊断", "耗材"],
}


def theme_keywords(name: str) -> List[str]:
    """概念名 → 关键词列表（用于判定「跨界进入」）。"""
    if not name:
        return []
    if name in THEME_ALIAS:
        return THEME_ALIAS[name]
    clean = name.replace("概念", "").replace("板块", "").replace("指数", "").strip()
    kws = [clean] if clean else []
    for suffix in ("(AIDC)", "(CPO)", "Ⅲ", "Ⅱ"):
        kws = [k.replace(suffix, "") for k in kws]
    return [k for k in kws if k]


def position_of(h1: str, h3: str = "") -> str:
    if h3 and h3 in H3_POSITION:
        return H3_POSITION[h3]
    return POSITION.get((h1 or "").strip(), "其他")


def _label(c: str, names: Mapping[str, str], reasons: Mapping[str, str]) -> str:
    nm = names.get(c) or ""
    rn = (reasons.get(c) or "").replace("+", "、")
    return "%s %s%s" % (c, nm, ("（%s）" % rn) if rn else "")


def chain_breakdown(
    codes: Iterable[str],
    stock_meta: Mapping[str, Mapping[str, Any]],
    names: Optional[Mapping[str, str]] = None,
    reasons: Optional[Mapping[str, str]] = None,
    theme: str = "",
    keywords: Optional[Iterable[str]] = None,
    min_core_share: float = 0.15,
    core_cover: float = 0.60,
) -> Dict[str, Any]:
    """概念 → {mode, core, cover, parts, order, verdict, keywords}。

    mode = "chain"（产业链驱动）| "label"（跨行业标签，无主导环节）
    核心行业外：涨停理由含主题关键词 → **跨界进入**；否则 → **沾边**。
    """
    names, reasons = names or {}, reasons or {}
    kws = [k for k in (list(keywords) if keywords else theme_keywords(theme)) if k]
    codes = [c for c in codes if c]
    total = len(codes) or 1
    h1_of = {c: (stock_meta.get(c) or {}).get("h1") or "" for c in codes}
    h3_of = {c: (stock_meta.get(c) or {}).get("h3") or "" for c in codes}

    cnt = Counter(h1_of.values())
    need = max(2, min_core_share * total)                  # 核心行业至少要 2 家，且占比达阈值
    core = {h for h, n in cnt.items() if h and n >= need}
    if len(core) > 4:
        core = set(h for h, _ in cnt.most_common(3))
    cover = sum(cnt[h] for h in core) / total
    mode = "chain" if cover >= core_cover else "label"

    def _touches(c: str) -> bool:
        txt = (reasons.get(c) or "") + " " + (names.get(c) or "")
        return any(k and k in txt for k in kws)

    buckets: Dict[str, List[str]] = defaultdict(list)
    h3_counter: Dict[str, Counter] = defaultdict(Counter)
    for c in codes:
        if h1_of[c] in core:
            pos = position_of(h1_of[c], h3_of[c])
        elif mode == "chain":
            pos = "跨界进入" if _touches(c) else "沾边"
        else:
            pos = "跨界进入" if _touches(c) else "其他"
        buckets[pos].append(c)
        h3_counter[pos][h3_of[c] or "未分类"] += 1

    order = [p for p in ORDER if buckets.get(p)]
    parts = {}
    for p in order:
        cs = sorted(buckets[p])
        parts[p] = {"n": len(cs), "share": len(cs) / total,
                    "h3": h3_counter[p].most_common(4),
                    "stocks": [_label(c, names, reasons) for c in cs]}
    if mode == "chain":
        verdict = "产业链驱动（核心行业 %s，覆盖 %.0f%%）" % (
            "、".join(sorted(core)) or "-", 100 * cover)
    else:
        verdict = ("**跨行业标签**（一级行业 %d 个，核心仅覆盖 %.0f%%）→ 不是产业链驱动；"
                   "下方位置仅供看成分，不代表上下游" % (len([h for h in cnt if h]), 100 * cover))
    return {"parts": parts, "order": order, "total": total, "mode": mode,
            "core": sorted(core), "cover": cover, "verdict": verdict, "keywords": kws}


def format_chain_breakdown(res: Mapping[str, Any]) -> str:
    """一行：上游 2（化学原料1…）｜中游 5（化学制剂4…）｜跨行业 3｜口径判定。"""
    if not res or not res.get("parts"):
        return "无数据"
    segs = []
    for p in res["order"]:
        v = res["parts"][p]
        h3 = "、".join("%s%d" % (k, n) for k, n in v["h3"][:2])
        segs.append("%s %d（%s）" % (p, v["n"], h3 or "-"))
    return "｜".join(segs) + "｜" + res.get("verdict", "")
