"""题材/板块分类器：区分 产业 / 行业 / 概念 / 题材（含"名称梗"与"科学叙事"）。

[为什么需要这个模块]
    1.2.2 总谱表的 I1（产业景气）只能处理"有商品价格/库存"的链条；
    I2（产业趋势）只能处理"渗透率可测"的阶段。
    但市场上大量炒作**两者都不满足**：
        · "羊"字辈（名称/谐音聚合）      -> 与主营无关，无任何可验证数据
        · "室温超导"（科学叙事，LK-99）  -> 有技术名词，但无收入/无产能/复现失败
    如果不分类，模型会把它们硬塞进 I1/I2，得出"景气度低 → 不参与"的错误结论，
    或者反过来给它们编一个"景气分"。**正确答案是：它们只能走情绪层，且必须限制持有期。**

[三层的硬边界（2026-11-21 实测）]
    行业板块（THS）：90 个，**客观分类**，A 股全覆盖，互斥（一只票一个行业）
    概念板块（THS）：375 个，**人为定义**，高度重叠（一只票可属多个概念）
    题材：按日动态聚合（涨停池 + 消息），数量无限，隔日可能消失

[判据（全部可用代码算，见 classify_theme）]
    name_meme      : 成分股名称共享字符比例 ≥ 0.6，且所属行业数 ≥ 5
    industry_chain : 命中 CHAINS 商品链（有期货价格 + 库存）
    concept_science: 名称命中"科学名词"，且无渗透率数据（不可证伪）
    concept_tech   : 名称命中"技术/产品名词"（可能有渗透率）
    concept_policy : 名称命中"政策用语"
    industry       : 名称在 THS 90 个行业名单内
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from src.factors.industry_cycle import CHAINS

logger = logging.getLogger(__name__)

THEME_TYPES = ("industry", "industry_chain", "concept_tech", "concept_policy",
               "concept_science", "name_meme", "unknown")

# 各类型的"模型路由"（这才是分类的目的：决定用哪一层、能拿几天、能不能过夜）
ROUTE: Dict[str, Dict[str, Any]] = {
    "industry": {
        "model": "行业相对强度 + 板块阶段（第 5 / 4 章）",
        "data": "财务报表 / 行业指数", "max_hold_days": 5, "overnight": True,
        "note": "客观分类，可用业绩与估值锚定",
    },
    "industry_chain": {
        "model": "I1 产业景气 + I2 产业趋势",
        "data": "商品价格 / 库存 / 渗透率", "max_hold_days": 5, "overnight": True,
        "note": "有外生数据，可区分'真景气'与'纯情绪'",
    },
    "concept_tech": {
        "model": "I2 产业趋势（若渗透率可测）+ 情绪",
        "data": "销量 / 装机 / 渗透率（常缺）", "max_hold_days": 5, "overnight": True,
        "note": "有产业路径，验证点是订单与渗透率",
    },
    "concept_policy": {
        "model": "M3 政策分级 + I2",
        "data": "政策文件 / 试点名单", "max_hold_days": 5, "overnight": True,
        "note": "政策可验证（文件/名单），但落地慢",
    },
    "concept_science": {
        "model": "事件跟踪（**不可证伪**）：只跟验证节点",
        "data": "论文 / 复现实验 / 专利（均非财务）", "max_hold_days": 3,
        "overnight": False,
        "note": "无收入无产能；证伪点=复现失败，可能一步到位归零",
    },
    "name_meme": {
        "model": "情绪周期（纯博弈，第 7 章）",
        "data": "**无**（名称/谐音是唯一线索）", "max_hold_days": 2,
        "overnight": False,
        "note": "与主营无关；退潮无基本面支撑，易连续跌停",
    },
    "unknown": {
        "model": "按情绪与板块阶段执行",
        "data": "—", "max_hold_days": 3, "overnight": False,
        "note": "信息不足，按最保守处理",
    },
}

# 科学名词（不可证伪 / 无产品）：命中即倾向 concept_science
SCIENCE_WORDS: Sequence[str] = (
    "超导", "室温超导", "核聚变", "可控核聚变", "量子", "反重力", "永动机",
    "室温电子", "拓扑绝缘", "暗物质", "神经接口", "脑机",
)

# 技术/产品名词（可能有渗透率与订单）
TECH_WORDS: Sequence[str] = (
    "人工智能", "AI", "机器人", "人形机器人", "固态电池", "钠离子", "钙钛矿",
    "光模块", "CPO", "液冷", "算力", "芯片", "半导体", "碳化硅", "氢能",
    "储能", "光伏", "风电", "智能驾驶", "无人驾驶", "低空经济", "合成生物",
)

# 政策用语
POLICY_WORDS: Sequence[str] = (
    "一体化", "自贸", "央企改革", "国企改革", "新质生产力", "共同富裕",
    "一带一路", "乡村振兴", "城市更新", "设备更新", "以旧换新", "并购重组",
)

# 客观行业名单（THS 90 个，见 docs；此处只放判定用的关键词集合）
_KNOWN_INDUSTRIES = set(CHAINS.keys()) | {
    "半导体", "白酒", "白色家电", "保险", "包装印刷", "厨卫电器", "电池", "电机",
    "电力", "电网设备", "多元金融", "电子化学品", "房地产", "风电设备",
    "非金属材料", "服装家纺", "纺织制造", "工程机械", "光伏设备", "贵金属",
    "轨交设备", "港口航运", "公路铁路运输", "钢铁", "光学光电子", "工业金属",
    "环保设备", "环境治理", "互联网电商", "黑色家电", "化学纤维", "化学原料",
    "化学制品", "化学制药", "IT服务", "机场航运", "军工电子", "军工装备",
    "家居用品", "计算机设备", "金属新材料", "教育", "建筑材料", "建筑装饰",
    "零售", "旅游及酒店", "美容护理", "煤炭开采加工", "贸易", "农产品加工",
    "农化制品", "能源金属", "汽车服务及其他", "汽车零部件", "汽车整车",
    "其他电源设备", "其他电子", "软件开发", "燃气", "塑料制品", "食品加工制造",
    "生物制品", "石油加工贸易", "通信服务", "通信设备", "通用设备", "物流",
    "消费电子", "小家电", "小金属", "橡胶制品", "元件", "医疗服务", "医疗器械",
    "饮料制造", "油气开采及服务", "游戏", "银行", "医药商业", "养殖业",
    "自动化设备", "综合", "证券", "中药", "专用设备", "造纸", "种植业与林业",
}


def _hits(name: str, words: Sequence[str]) -> List[str]:
    s = str(name or "")
    return [w for w in words if w and w in s]


def name_share_ratio(members: Optional[Iterable[str]],
                     name: str = "") -> Dict[str, Any]:
    """成分股"名称共享字"比例（识别名称梗的核心量化指标）。

    例：'X 羊' / 'XX 羊' / '羊 XX' 聚在一起 -> 共享字比例接近 1，且跨多个行业。
    返回 best_char / ratio / n。
    """
    names = [str(m) for m in (members or []) if m]
    if not names:
        return {"best_char": None, "ratio": 0.0, "n": 0}
    chars = [c for c in str(name or "") if "\u4e00" <= c <= "\u9fff"]
    best_c, best_r = None, 0.0
    for ch in set(chars):
        r = sum(1 for n in names if ch in n) / float(len(names))
        if r > best_r:
            best_c, best_r = ch, r
    return {"best_char": best_c, "ratio": round(best_r, 3), "n": len(names)}


def classify_theme(
    name: str,
    members: Optional[Iterable[str]] = None,
    industry_count: Optional[int] = None,
    has_commodity: Optional[bool] = None,
    has_penetration: Optional[bool] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """板块/题材名 → 类型 + 模型路由 + 持有期与隔夜约束。

    参数
        name            : 板块名（如 "超导概念" / "羊羊羊" / "钢铁"）
        members         : 成分股名称列表（可选，用于识别名称梗）
        industry_count  : 成分股覆盖的行业数（可选，跨行业 ≥5 更可能是概念/题材）
        has_commodity   : 是否有对应期货/库存（I1 链条）
        has_penetration : 是否有可测渗透率/销量（I2）
    """
    c = dict(((config or {}).get("theme_type") or {}))
    meme_ratio = float(c.get("meme_name_ratio", 0.60))
    meme_inds = int(c.get("meme_industry_count", 5))

    s = str(name or "")
    share = name_share_ratio(members, s)
    sci = _hits(s, SCIENCE_WORDS)
    tech = _hits(s, TECH_WORDS)
    pol = _hits(s, POLICY_WORDS)

    # 1) 商品链（最硬：有外生价格与库存）
    if has_commodity is True or s in CHAINS:
        t = "industry_chain"
        why = ["命中商品链（有期货价格与库存）"]
    # 2) 名称梗（成员名称共享字 ≥60% 且跨 ≥5 行业）
    elif (members is not None and share["ratio"] >= meme_ratio
          and (industry_count is None or industry_count >= meme_inds)):
        t = "name_meme"
        why = [f"成分股名称共享 '{share['best_char']}' 达 {share['ratio']:.0%}",
               f"跨行业数 {industry_count if industry_count is not None else '未知'}"]
    # 3) 科学叙事（不可证伪）
    elif sci and has_penetration is not True:
        t = "concept_science"
        why = [f"命中科学名词 {sci}", "无渗透率/收入数据（不可证伪）"]
    # 4) 技术/产品概念
    elif tech:
        t = "concept_tech"
        why = [f"命中技术名词 {tech}"]
    # 5) 政策概念
    elif pol:
        t = "concept_policy"
        why = [f"命中政策用语 {pol}"]
    # 6) 客观行业
    elif s in _KNOWN_INDUSTRIES:
        t = "industry"
        why = ["属于 THS 客观行业分类（90 个之一）"]
    else:
        t = "unknown"
        why = ["未命中任何规则"]

    route = dict(ROUTE[t])
    return {
        "name": s, "type": t, "reasons": why, "route": route,
        "max_hold_days": route["max_hold_days"], "overnight": route["overnight"],
        "model": route["model"], "data": route["data"], "note": route["note"],
        "share": share,
        "verifiable": t in ("industry", "industry_chain", "concept_tech", "concept_policy"),
    }


def format_theme_line(result: Mapping[str, Any]) -> str:
    if not result:
        return "主题类型: 未知"
    return (f"主题类型: {result.get('type')}（{result.get('model')}）| "
            f"最多持 {result.get('max_hold_days')} 日 | "
            f"隔夜 {'允许' if result.get('overnight') else '禁止'} | "
            f"可证伪={'是' if result.get('verifiable') else '否'}")

