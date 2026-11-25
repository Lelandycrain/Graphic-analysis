"""M3 交易制度「硬约束」规则引擎（不是仓位乘数，是**否决与参数**）。

为什么单独成引擎：制度不预测收益，它决定"能不能做、以什么价格成交、成本多少"。
所以它不进打分、不进乘数，而是作为**闸门 0**（与 X7 排雷同级）与**价格/成本参数**。

[A 股硬约束清单]（**以交易所最新规则为准**，代码里全部走配置，不写死在逻辑里）：
    涨跌幅：主板 ±10%；创业板/科创板 ±20%；北交所 ±30%；沪深主板 ST ±5%
    新股：注册制下主板/创业板/科创板**上市前 5 个交易日无涨跌幅限制**；北交所首日无限制
    T+1：股票 T+1；ETF（部分跨境/债券/货币）与可转债 T+0
    最小单位：买入 100 股整数倍；卖出可含零股（一次性卖出）
    印花税：2023-08-28 起**卖出单边 0.05%**（此前 0.1%）
    权限：创业板（10 万+24 个月）、科创板（50 万+24 个月）、北交所（50 万+24 个月）
    ST：单日单只买入 ≤ 50 万股；需签风险揭示书
    停牌核查 / 严重异动：见 doc 第 12 章（X7）
    减持新规（2024-05）：破发/破净/分红不达标不得减持；大股东集中竞价 3 个月 ≤ 1%
    程序化交易（2025-07 实施细则）：高频需报告，策略需可说明
"""
from __future__ import annotations

import logging
import math
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from src.config import CONFIG
from src.utils import (
    get_board,
    get_board_name,
    get_limit_pct,
    is_delisting,
    is_st,
    normalize_code,
)

logger = logging.getLogger(__name__)

BOARD_PERMISSIONS: Dict[str, str] = {
    "chinext": "创业板权限（10 万+24 个月）",
    "star": "科创板权限（50 万+24 个月）",
    "bse": "北交所权限（50 万+24 个月）",
}

# 申报数量规则（官方原文见 docs/官方依据/README.md §2.7）
#   lot：最小申报数量；step：递增单位；None 表示无"整数倍"要求（只限下限）
QUANTITY_RULES: Dict[str, Dict[str, Optional[int]]] = {
    "sh_main": {"lot": 100, "step": 100},   # 上交所 3.3.8：100 股或其整数倍
    "sz_main": {"lot": 100, "step": 100},   # 深交所 3.3.8：100 股或其整数倍
    "chinext": {"lot": 100, "step": 100},   # 深交所 3.3.8；创业板无 200 股下限
    "star": {"lot": 200, "step": 1},        # 上交所 6.7：不小于 200 股（1 股递增）
    "bse": {"lot": 100, "step": 1},         # 北交所 3.3.8：不低于 100 股（1 股递增）
}
# 单笔申报上限（限价 / 市价）
MAX_QTY_RULES: Dict[str, Dict[str, int]] = {
    "sh_main": {"limit": 1_000_000, "market": 1_000_000},   # 上交所 3.3.9：≤100 万股
    "sz_main": {"limit": 1_000_000, "market": 1_000_000},   # 深交所 3.3.9：≤100 万股
    "chinext": {"limit": 300_000, "market": 150_000},       # 深交所 3.3.9：限价 30 万/市价 15 万
    "star": {"limit": 100_000, "market": 50_000},           # 上交所 6.7：限价 10 万/市价 5 万
    "bse": {"limit": 1_000_000, "market": 1_000_000},       # 北交所 3.3.9：≤100 万股
}
# 风险警示股当日累计买入上限（沪/深 50 万股；北交所 20 万股）
ST_BUY_LIMIT: Dict[str, int] = {"sh_main": 500_000, "sz_main": 500_000, "bse": 200_000}
# 有效申报价格范围（价格笼子）：相对基准价的百分比 + 十个最小变动单位兜底
PRICE_CAGE: Dict[str, Dict[str, float]] = {
    "sh_main": {"up": 1.02, "down": 0.98},   # 上交所 3.3.14
    "sz_main": {"up": 1.02, "down": 0.98},   # 深交所 3.3.18
    "chinext": {"up": 1.02, "down": 0.98},   # 深交所（创业板同口径）
    "star": {"up": 1.02, "down": 0.98},      # 上交所科创板
    "bse": {"up": 1.05, "down": 0.95},       # 北交所 3.3.13
}
TICK = 0.01          # A 股最小变动 0.01 元（上交所 3.3.11 / 深交所 3.3.11）
CAGE_TICKS = 10      # "十个申报价格最小变动单位"兜底


def _round_price(x: float) -> float:
    """四舍五入到 0.01 元（官方：按四舍五入取至申报价格最小变动单位）。

    不能用 Python 内置 round（银行家舍入 + 二进制误差，如 round(11.055, 2) = 11.05）。
    """
    return float(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


# 公开别名（供回测引擎等复用同一舍入口径）
round_price = _round_price


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("rules") or {}))


def is_fund_or_bond(code: str) -> str:
    """区分品种：stock / etf / cb（可转债）/ other。用于 T+0 与整手判断。"""
    c = normalize_code(code)
    if not c:
        return "other"
    if c.startswith(("11", "12")):
        return "cb"
    if c.startswith(("15", "16", "50", "51", "56", "58")):
        return "etf"
    return "stock"


def board_rules(
    code: str,
    name: str = "",
    listed_days: Optional[int] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """单只标的的制度参数快照。"""
    c = _cfg(config)
    board = get_board(code)
    kind = is_fund_or_bond(code)
    st = is_st(name)
    limit = (get_limit_pct(code, is_st=st, listed_days=listed_days, name=name)
             if kind == "stock" else float("nan"))
    free_days = dict(c.get("new_listing_free_days") or
                     {"star": 5, "chinext": 5, "sh_main": 5, "sz_main": 5, "bse": 1})
    no_limit = bool(kind == "stock" and listed_days is not None
                    and listed_days < int(free_days.get(board, 0)))
    q = QUANTITY_RULES.get(board, {"lot": 100, "step": 100})
    mx = MAX_QTY_RULES.get(board, {"limit": 1_000_000, "market": 1_000_000})
    return {
        "code": normalize_code(code),
        "board": board,
        "board_name": get_board_name(code),
        "kind": kind,
        "is_st": st,
        "is_delisting": is_delisting(name),
        "limit_pct": None if (math.isnan(limit) or math.isinf(limit)) else round(limit, 4),
        "no_price_limit": no_limit,
        "t_plus": 0 if kind in ("etf", "cb") else int(c.get("t_plus", 1)),
        "lot_size": int(q["lot"]),                      # 最小申报数量（科创板 200、北交所 100）
        "qty_step": int(q["step"]),                     # 递增单位（科创板/北交所 1 股）
        "max_qty_limit": int(mx["limit"]),
        "max_qty_market": int(mx["market"]),
        "price_cage": dict(PRICE_CAGE.get(board, {"up": 1.02, "down": 0.98})),
        "tick": TICK,
        "permission": BOARD_PERMISSIONS.get(board),
        "st_buy_daily_limit": int(ST_BUY_LIMIT.get(board, c.get("st_buy_daily_limit", 500_000)))
        if st else None,
        "stamp_duty": float(c.get("stamp_duty", 0.0005)),
        "listed_days": listed_days,
        "new_listing_free_days": int(free_days.get(board, 0)),
    }


def price_limits(
    prev_close: float,
    code: str,
    name: str = "",
    listed_days: Optional[int] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Optional[float]]:
    """涨停价 / 跌停价（四舍五入到分）。新股无涨跌幅限制时返回 None。"""
    r = board_rules(code, name=name, listed_days=listed_days, config=config)
    if r["kind"] != "stock" or r["limit_pct"] is None:
        return {"up": None, "down": None, "limit_pct": None}
    if not prev_close or prev_close <= 0:
        return {"up": None, "down": None, "limit_pct": r["limit_pct"]}
    pct = float(r["limit_pct"])
    return {
        "up": _round_price(prev_close * (1 + pct)),
        "down": _round_price(prev_close * (1 - pct)),
        "limit_pct": pct,
    }


def price_cage(
    code: str,
    price: float,
    *,
    prev_close: Optional[float] = None,
    best_ask: Optional[float] = None,
    best_bid: Optional[float] = None,
    last_price: Optional[float] = None,
    side: str = "buy",
) -> Dict[str, Any]:
    """有效申报价格范围（价格笼子）。

    官方原文：
      · 上交所 3.3.14 / 深交所 3.3.18：连续竞价限价申报
        买入不得高于「基准价×102%」与「基准价+10 个最小变动」的**孰高值**；
        卖出不得低于「基准价×98%」与「基准价−10 个最小变动」的**孰低值**
      · 北交所 3.3.13：同上，比例换成 **105% / 95%**
    基准价优先取对手方最优价（买看最低卖出、卖看最高买入），无则最新成交价，再无则前收盘价。
    """
    r = board_rules(code)
    cage = r["price_cage"]
    if side == "buy":
        base = best_ask or last_price or prev_close
    else:
        base = best_bid or last_price or prev_close
    if not base or base <= 0:
        return {"ok": None, "reason": "缺基准价（需 best_ask/best_bid/last/prev_close 之一）"}
    if side == "buy":
        cap = max(base * float(cage["up"]), base + CAGE_TICKS * TICK)
        _round = _round_price(cap)
        return {"ok": bool(price <= _round + 1e-9), "bound": _round, "base": base,
                "rule": f"买入 ≤ max(基准×{cage['up']:.0%}, 基准+{CAGE_TICKS}×{TICK})"}
    floor = min(base * float(cage["down"]), base - CAGE_TICKS * TICK)
    _round = _round_price(floor)
    return {"ok": bool(price >= _round - 1e-9), "bound": _round, "base": base,
            "rule": f"卖出 ≥ min(基准×{cage['down']:.0%}, 基准−{CAGE_TICKS}×{TICK})"}


def is_tradable(
    code: str,
    name: str = "",
    listed_days: Optional[int] = None,
    permissions: Iterable[str] = (),
    config: Optional[Mapping[str, Any]] = None,
) -> Tuple[bool, List[str]]:
    """能否交易（硬约束）。permissions 传已开通的板块，如 {"chinext","star"}。"""
    r = board_rules(code, name=name, listed_days=listed_days, config=config)
    reasons: List[str] = []
    if r["board"] == "unknown":
        reasons.append("板块无法识别（无法确定涨跌停与权限）")
    perm = r["permission"]
    if perm and r["board"] not in set(permissions):
        reasons.append(f"缺交易权限：{perm}")
    return (len(reasons) == 0), reasons


def validate_order(
    code: str,
    side: str,
    qty: int,
    price: float,
    prev_close: float,
    held_shares: int = 0,
    name: str = "",
    listed_days: Optional[int] = None,
    config: Optional[Mapping[str, Any]] = None,
    order_type: str = "limit",
    best_ask: Optional[float] = None,
    best_bid: Optional[float] = None,
    last_price: Optional[float] = None,
    check_cage: bool = True,
) -> Tuple[bool, List[str]]:
    """订单级校验（按官方原文逐条）：
      整手/最小申报数量、单笔申报上限、ST 单日买入上限、涨跌停价、
      最小变动单位、有效申报价格范围（价格笼子）。
    """
    r = board_rules(code, name=name, listed_days=listed_days, config=config)
    reasons: List[str] = []
    if qty <= 0:
        reasons.append("数量必须 > 0")
    lot, step = int(r["lot_size"]), int(r["qty_step"])
    if side == "buy" and qty > 0:
        if qty < lot:
            reasons.append(f"申报数量不得低于 {lot} 股（{r['board_name']}）")
        elif step > 1 and qty % step != 0:
            reasons.append(f"申报数量必须是 {step} 股的整数倍")
    mx = int(r["max_qty_limit"] if order_type == "limit" else r["max_qty_market"])
    if qty > mx:
        reasons.append(f"单笔申报不得超过 {mx:,} 股（{order_type}）")
    if side == "buy" and r["st_buy_daily_limit"] and qty > int(r["st_buy_daily_limit"]):
        reasons.append(f"风险警示股单日单只买入不得超过 {r['st_buy_daily_limit']:,} 股")
    if side == "sell" and qty > int(held_shares):
        reasons.append(f"T+1：可卖 {held_shares} 股，申报 {qty} 股")
    lim = price_limits(prev_close, code, name=name, listed_days=listed_days, config=config)
    if lim["up"] is not None and price:
        if price > lim["up"] + 1e-9:
            reasons.append(f"价格超过涨停价 {lim['up']}（限价 {lim['limit_pct']:.0%}）")
        if price < float(lim["down"]) - 1e-9:
            reasons.append(f"价格低于跌停价 {lim['down']}")
    if price:
        # 最小变动单位：A 股 0.01 元（基金 0.001）
        tick = 0.001 if r["kind"] == "etf" else TICK
        if abs(round(price / tick) * tick - price) > 1e-6:
            reasons.append(f"申报价格必须是最小变动单位 {tick} 的整数倍")
        # 价格笼子（仅连续竞价限价申报；无涨跌幅限制的集合竞价另有一套 900%/50% 规则，不在此处）
        if check_cage and order_type == "limit" and lim["up"] is not None:
            cg = price_cage(code, price, prev_close=prev_close, best_ask=best_ask,
                            best_bid=best_bid, last_price=last_price, side=side)
            if cg.get("ok") is False:
                reasons.append(f"超出有效申报价格范围（{cg['rule']}，上限/下限 {cg['bound']}）")
    return (len(reasons) == 0), reasons


def rule_summary(code: str, name: str = "", listed_days: Optional[int] = None,
                 config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """给日报/日志用的可读摘要。"""
    r = board_rules(code, name=name, listed_days=listed_days, config=config)
    lim = "无涨跌幅限制" if r["no_price_limit"] else (
        f"±{r['limit_pct']:.0%}" if r["limit_pct"] is not None else "不适用")
    return {
        "code": r["code"], "board": r["board_name"], "kind": r["kind"],
        "limit_text": lim, "t_plus": r["t_plus"], "lot_size": r["lot_size"],
        "permission": r["permission"], "is_st": r["is_st"],
        "stamp_duty": r["stamp_duty"],
        "text": f"{r['board_name']}·{r['kind']}·{lim}·T+{r['t_plus']}·最小 {r['lot_size']} 股"
                + (f"·{r['permission']}" if r["permission"] else "")
                + ("·ST（±5%、单日买入≤50 万股）" if r["is_st"] else ""),
    }

