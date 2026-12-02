# -*- coding: utf-8 -*-
"""**数据源优先级（全局约定，唯一出处）+ 运行期台账（v6.84）**

规则（用户 2026-11-27 定，写入 §0.5）：
    **同花顺（THS） ＞ 东方财富（EM） ＞ 其他（新浪 / 腾讯 / baostock）**

v6.84 起不再只靠"记得先试 THS"，而是**机制化**：
    ① `FIELDS`：每个数据项登记「首选源、允许的降级源、降级理由是否必需」；
    ② `record()`：取数处必须登记实际用了哪个源；**未登记的字段直接报错**（逼着新增取数先登记）；
    ③ `verify()`：非首选源且没有理由 → 视为违规，调用方须报错退出（报告里也会打印）。

已知「THS 有等价端点」的数据项（**禁止降级**）：
    * 涨停池 / 炸板家数 / 跌停家数（池 payload 的 open_num / limit_down_count）
    * 历史成交额（指数年度线 `v6/line/zs_{code}/01/{year}.js` 字段 7）
    * 行业 / 概念 / 地域（F10 逐股反查；官方 API 可进一步用 ths-index-list-by-stock）

已知 THS 不可用、允许降级（**必须写理由**）：
    * 北证50 成交额（`zs_899050` 404）→ 东财 push2his
    * 指数实时快照（`v6/realhead` 502）→ 新浪
    * 外围 / ETF → 腾讯

v7.01 起**官方 API（fuyao.aicubes.cn，见 src/data/hithink.py）**扭转了上表的大部分「不可用」，
但需要 `HITHINK_FINANCE_API_KEY`；未配置 Key 时仍按上面的抓取降级路径执行。
官方 API 能提供（当前抓取是降级方案，配 Key 后可切首选）：
    * 炸板/跌停**个股明细**（limit-break-pool / limit-down-pool）→ 现用东财 push2ex
    * 指数实时快照与历史线（a-share-index/prices/snapshot、historical）→ 现用新浪/腾讯
    * C1 财务 / C3 估值（financials、valuations）→ 现用 THS F10 / 新浪 / 腾讯
    * 全 A 代码表（meta/tickers/list）→ 现用新浪
官方明确「端内专用」（Key 不授权，**必须降级或不用**）：
    * 资金流向（capital-flow）、高频动向（high-frequency）、筹码形态、成交额预测、
      资讯事件库（news/events/search）、指数主力资金分时
"""
from __future__ import annotations

from typing import Dict, List, Tuple

SOURCE_ORDER = ("ths", "em", "sina", "tencent", "baostock", "akshare", "tushare", "other")

LABEL = {
    "ths": "同花顺",
    "em": "东方财富",
    "sina": "新浪",
    "tencent": "腾讯",
    "baostock": "baostock",
    "akshare": "AKShare",
    "tushare": "Tushare",
    "other": "其他",
}

# 字段登记表：prefer = 首选（第 1 个即"应然"源）；allow = 允许使用的源；need_reason = 非首选是否必须给理由
FIELDS: Dict[str, Dict] = {
    # —— 禁止降级（THS 有等价端点）——
    "涨停池": {"prefer": ("ths",), "allow": ("ths",), "need_reason": False},
    "炸板家数": {"prefer": ("ths",), "allow": ("ths", "em"), "need_reason": True},
    "跌停家数": {"prefer": ("ths",), "allow": ("ths", "em"), "need_reason": True},
    "历史成交额": {"prefer": ("ths",), "allow": ("ths", "em", "baostock"), "need_reason": True},
    "当日成交额": {"prefer": ("ths",), "allow": ("ths", "sina"), "need_reason": True},  # THS today.js
    "行业概念地域": {"prefer": ("ths",), "allow": ("ths",), "need_reason": False},
    "板块资金流": {"prefer": ("ths",), "allow": ("ths",), "need_reason": False},
    # v7.34：同花顺网页 ggzjl/gnzjl/hyzjl，均支持 即时/3/5/10/20 日（ths_fund.fetch_fund_flow）
    "个股资金流": {"prefer": ("ths",), "allow": ("ths",), "need_reason": False},
    # 自由流通股本：Tushare `daily_basic.free_share`（真自由流通）→ 东财 F10 FREE_SHARES（非限售，近似）
    "自由流通股本": {"prefer": ("tushare",), "allow": ("tushare", "em"), "need_reason": True},
    "龙虎榜": {"prefer": ("ths",), "allow": ("ths",), "need_reason": False},
    "个股日线": {"prefer": ("ths",), "allow": ("ths", "baostock", "tencent"), "need_reason": True},
    # —— THS 不可用（允许降级，须写理由）——
    # v7.01：官方 API 已提供个股级明细，故首选回到 ths（配 Key 即用官方，未配则如实降级 em）
    "炸板明细": {"prefer": ("ths",), "allow": ("ths", "em"), "need_reason": True},
    "跌停明细": {"prefer": ("ths",), "allow": ("ths", "em"), "need_reason": True},
    # —— 仅官方 API 可取（未配 Key 则整段不可用，不做抓取降级）——
    "涨停统计": {"prefer": ("ths",), "allow": ("ths",), "need_reason": False},
    "连板天梯": {"prefer": ("ths",), "allow": ("ths",), "need_reason": False},
    "严重异动监控": {"prefer": ("ths",), "allow": ("ths",), "need_reason": False},
    "集合竞价": {"prefer": ("ths",), "allow": ("ths",), "need_reason": False},
    "热榜": {"prefer": ("ths",), "allow": ("ths",), "need_reason": False},
    "异动原因": {"prefer": ("ths",), "allow": ("ths",), "need_reason": False},
    # 新股日历 / 营业部（v7.33 新接，均为官方能力，不做抓取降级）
    "新股日历": {"prefer": ("ths",), "allow": ("ths",), "need_reason": False},
    "营业部战绩": {"prefer": ("ths",), "allow": ("ths",), "need_reason": False},
    "营业部历史": {"prefer": ("ths",), "allow": ("ths",), "need_reason": False},
    "北证成交额": {"prefer": ("ths",), "allow": ("ths", "em", "sina"), "need_reason": True},
    "指数快照": {"prefer": ("ths",), "allow": ("ths", "sina", "tencent"), "need_reason": True},
    "基准指数日线": {"prefer": ("tencent",), "allow": ("tencent", "baostock"), "need_reason": True},
    "C1财务": {"prefer": ("ths",), "allow": ("ths", "sina"), "need_reason": True},  # THS finance api json
    "C3估值": {"prefer": ("tencent",), "allow": ("tencent", "ths"), "need_reason": True},
    "外围指数": {"prefer": ("tencent",), "allow": ("tencent",), "need_reason": False},
    "ETF行情": {"prefer": ("tencent",), "allow": ("tencent",), "need_reason": False},
    "全A名称": {"prefer": ("sina",), "allow": ("sina", "ths"), "need_reason": True},
    # 本地派生：由 all_a_names.json（新浪）名称过滤 ST/*ST，零请求
    "ST名单": {"prefer": ("sina",), "allow": ("sina",), "need_reason": False},
}

# 兼容旧接口（文档/脚本里仍在引用）
FALLBACK_OK = {k: v["allow"][-1] for k, v in FIELDS.items() if len(v["allow"]) > 1}

_LEDGER: List[Dict] = []


def rank(src: str) -> int:
    """数值越小优先级越高；未知源排最后。"""
    try:
        return SOURCE_ORDER.index(src)
    except ValueError:
        return len(SOURCE_ORDER)


def pick(*sources: str) -> str:
    """在给定候选源里取优先级最高的。"""
    return sorted(sources, key=rank)[0]


def record(field: str, used: str, reason: str = "") -> None:
    """登记某字段实际使用的数据源（**每个取数点都必须调用**）。

    field 未在 `FIELDS` 登记 → KeyError（强制新增字段先登记优先级）。
    """
    if field not in FIELDS:
        raise KeyError("未登记的数据字段：%s（请先在 src/data/source_priority.py: FIELDS 登记）" % field)
    spec = FIELDS[field]
    preferred = spec["prefer"][0]
    ok = (used == preferred) or (used in spec["allow"] and (reason or not spec["need_reason"]))
    _LEDGER.append({"field": field, "used": used, "preferred": preferred,
                    "reason": reason, "ok": bool(ok)})


def ledger() -> List[Dict]:
    return list(_LEDGER)


def clear() -> None:
    _LEDGER.clear()


def violations() -> List[Dict]:
    """非首选且理由缺失 / 源不在允许清单 → 违规条目。"""
    return [x for x in _LEDGER if not x["ok"]]


def format_ledger(only_fallback: bool = False) -> List[str]:
    """报告用：首选源合并成一行，降级逐条列出。"""
    ok_first, downgrade, bad = [], [], []
    for x in _LEDGER:
        if x["used"] == x["preferred"]:
            ok_first.append("%s=%s" % (x["field"], LABEL.get(x["used"], x["used"])))
        elif x["ok"]:
            downgrade.append("  · %s：%s（首选 %s；理由：%s）"
                             % (x["field"], LABEL.get(x["used"], x["used"]),
                                LABEL.get(x["preferred"], x["preferred"]), x["reason"] or "—"))
        else:
            bad.append("  ✗ %s：用了 %s（首选 %s，且未给理由/源不允许）"
                       % (x["field"], LABEL.get(x["used"], x["used"]),
                          LABEL.get(x["preferred"], x["preferred"])))
    out = []
    if ok_first and not only_fallback:
        out.append("  首选源：%s" % "、".join(ok_first))
    if downgrade:
        out.append("  降级（已注明理由）：")
        out += downgrade
    if bad:
        out.append("  ⚠️ 违规（§0.5 ⑦-1）：")
        out += bad
    return out


def describe(item: str, used: str) -> str:
    """给报告用的一句话说明：是否走了降级、为什么。"""
    preferred = FIELDS.get(item, {}).get("prefer", ("ths",))[0]
    if used == preferred:
        return "%s：%s（首选）" % (item, LABEL.get(used, used))
    return "%s：%s（首选 %s，降级；允许=%s）" % (
        item, LABEL.get(used, used), LABEL.get(preferred, preferred),
        LABEL.get(FALLBACK_OK.get(item, ""), "-"))
