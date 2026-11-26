# -*- coding: utf-8 -*-
"""**数据源优先级（全局约定，唯一出处）**

规则（用户 2026-11-27 定，写入 §0.5）：
    **同花顺（THS） ＞ 东方财富（EM） ＞ 其他（新浪 / 腾讯 / baostock）**

例外（必须在报告里标注，且不得静默替换）：
    * 炸板池 / 跌停池：THS 无该接口（`type=broken/down` 返回 404）→ 用东财；
    * 板块基准指数日线：THS 的 v6 line 对指数返回 502 → 用腾讯；本地 `index_dev/*.csv` 只作补早段；
    * 全 A 名称清单（做「字辈」基准率）：新浪 `Market_Center`（THS 需登录）；
    * C1 财务：新浪 vFD（THS F10 无结构化接口）；C3 估值：腾讯批量。

新增取数代码时：先问「THS 有没有」；没有再问「东财有没有」；都没有才用其他，
并在报告/文档里写清用了哪家、为什么。
"""
from __future__ import annotations

SOURCE_ORDER = ("ths", "em", "sina", "tencent", "baostock", "other")

LABEL = {
    "ths": "同花顺",
    "em": "东方财富",
    "sina": "新浪",
    "tencent": "腾讯",
    "baostock": "baostock",
    "other": "其他",
}

# 已知「THS 无对应接口 / 不可用」的数据项 → 允许的降级源（必须标注）
FALLBACK_OK = {
    "炸板池": "em",
    "跌停池": "em",
    "板块基准指数日线": "tencent",
    "全A名称": "sina",
    "C1财务": "sina",
    "C3估值": "tencent",
    "外围指数": "tencent",
    "ETF行情": "tencent",
}


def rank(src: str) -> int:
    """数值越小优先级越高；未知源排最后。"""
    try:
        return SOURCE_ORDER.index(src)
    except ValueError:
        return len(SOURCE_ORDER)


def pick(*sources: str) -> str:
    """在给定候选源里取优先级最高的。"""
    return sorted(sources, key=rank)[0]


def describe(item: str, used: str) -> str:
    """给报告用的一句话说明：是否走了降级、为什么。"""
    best = pick("ths", used)
    if best == used:
        return "%s：%s（首选）" % (item, LABEL.get(used, used))
    return "%s：%s（THS 无该接口/不可用，降级；允许=%s）" % (
        item, LABEL.get(used, used), LABEL.get(FALLBACK_OK.get(item, ""), "-"))
