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
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from src.config import CONFIG
from src.utils import get_board, get_board_name, get_limit_pct, is_st, normalize_code

logger = logging.getLogger(__name__)

BOARD_PERMISSIONS: Dict[str, str] = {
    "chinext": "创业板权限（10 万+24 个月）",
    "star": "科创板权限（50 万+24 个月）",
    "bse": "北交所权限（50 万+24 个月）",
}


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
    limit = get_limit_pct(code, is_st=st, listed_days=listed_days) if kind == "stock" else float("nan")
    free_days = dict(c.get("new_listing_free_days") or
                     {"star": 5, "chinext": 5, "sh_main": 5, "sz_main": 5, "bse": 1})
    no_limit = bool(kind == "stock" and listed_days is not None
                    and listed_days < int(free_days.get(board, 0)))
    return {
        "code": normalize_code(code),
        "board": board,
        "board_name": get_board_name(code),
        "kind": kind,
        "is_st": st,
        "limit_pct": None if (math.isnan(limit) or math.isinf(limit)) else round(limit, 4),
        "no_price_limit": no_limit,
        "t_plus": 0 if kind in ("etf", "cb") else int(c.get("t_plus", 1)),
        "lot_size": int(c.get("lot_size", 100)),
        "permission": BOARD_PERMISSIONS.get(board),
        "st_buy_daily_limit": int(c.get("st_buy_daily_limit", 500_000)) if st else None,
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
        "up": round(prev_close * (1 + pct), 2),
        "down": round(prev_close * (1 - pct), 2),
        "limit_pct": pct,
    }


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
) -> Tuple[bool, List[str]]:
    """订单级校验：整手、涨跌停价、T+1 可卖、ST 单日买入上限。"""
    r = board_rules(code, name=name, listed_days=listed_days, config=config)
    reasons: List[str] = []
    if qty <= 0:
        reasons.append("数量必须 > 0")
    lot = int(r["lot_size"])
    if side == "buy" and qty > 0 and qty % lot != 0:
        reasons.append(f"买入必须是 {lot} 股整数倍")
    if side == "buy" and r["st_buy_daily_limit"] and qty > int(r["st_buy_daily_limit"]):
        reasons.append(f"ST 单日单只买入不得超过 {r['st_buy_daily_limit']} 股")
    if side == "sell" and qty > int(held_shares):
        reasons.append(f"T+1：可卖 {held_shares} 股，申报 {qty} 股")
    lim = price_limits(prev_close, code, name=name, listed_days=listed_days, config=config)
    if lim["up"] is not None and price:
        if price > lim["up"] + 1e-9:
            reasons.append(f"价格超过涨停价 {lim['up']}（限价 {lim['limit_pct']:.0%}）")
        if price < float(lim["down"]) - 1e-9:
            reasons.append(f"价格低于跌停价 {lim['down']}")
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

