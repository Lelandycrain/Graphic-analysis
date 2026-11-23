"""排雷事件因子（12.1 / C4）：解禁 / 减持 / 质押 / 商誉 的**比例口径**与规则闸门。

[为什么单独一个模块]
    这四个量在文档里长期只以"设计名"存在（`risk_unlock_ratio_30d` 等），
    原因是**取数接口不稳定**（`stock_hold_management_detail_em` 挂起 >75s、
    `stock_gpzy_pledge_ratio_em` TypeError）。本模块只做**纯计算与判定**（不联网），
    取数由调用方负责——与 `fundamental.py` 的分层约定一致。

[口径]
    unlock_ratio_30d : 未来 30 个自然日内解禁股数 / 总股本（0~1）
    reduce_plan_ratio: 已披露减持计划的上限股数 / 总股本（0~1）
    pledge_ratio     : 质押股数 / 总股本（0~1）
    goodwill_ratio   : 商誉 / 净资产（0~1）

[阈值（config: risk.events，[需回测校准]；2.md R4~R6 与 C4 同源）]
    unlock_30d ≥ 0.10         → 否决开仓
    reduce_plan ≥ 0.02        → 否决开仓（C4：减持 ≥2% 一票否决）
    pledge ≥ 0.70             → 否决开仓；≥ 0.50 → 禁隔夜/禁接力
    goodwill ≥ 0.30           → 否决开仓
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Mapping, Optional, Sequence, Union

import pandas as pd

from src.config import CONFIG

logger = logging.getLogger(__name__)

DEFAULTS: Dict[str, float] = {
    "unlock_30d": 0.10,
    "reduce_plan": 0.02,
    "pledge": 0.70,
    "pledge_warn": 0.50,
    "goodwill": 0.30,
}

_CODE_COLS = ("code", "代码", "股票代码", "证券代码")
_DATE_COLS = ("date", "解禁日", "解禁日期", "公告日", "减持日期")
_SHARE_COLS = ("shares", "解禁股数", "解禁数量", "计划减持数量", "减持数量", "变动股数",
               "股数", "数量")


def _safe_div(a: Any, b: Any) -> Optional[float]:
    try:
        a, b = float(a), float(b)
    except (TypeError, ValueError):
        return None
    if b <= 0 or pd.isna(a) or pd.isna(b):
        return None
    return a / b


def _find_col(df: pd.DataFrame, candidates: Sequence[str]) -> Optional[str]:
    for c in candidates:
        if c in df.columns:
            return c
    return None


def _window_sum(data: Union[pd.DataFrame, float, int, None],
                total_shares: Optional[float],
                code: Optional[str] = None,
                asof: Optional[Any] = None,
                window_days: int = 30) -> Optional[float]:
    """把"股数或明细表"统一成 0~1 的比例；无法计算时返回 None。"""
    if data is None or total_shares is None:
        return None
    if isinstance(data, (int, float)) and not isinstance(data, bool):
        return _safe_div(data, total_shares)
    if not isinstance(data, pd.DataFrame) or data.empty:
        return None

    d = data.copy()
    share_col = _find_col(d, _SHARE_COLS)
    if share_col is None:
        return None
    date_col = _find_col(d, _DATE_COLS)
    if date_col is not None:
        d[date_col] = pd.to_datetime(d[date_col], errors="coerce")
        start = pd.Timestamp(asof) if asof is not None else pd.Timestamp.today().normalize()
        end = start + pd.Timedelta(days=int(window_days))
        d = d[(d[date_col] > start) & (d[date_col] <= end)]
    code_col = _find_col(d, _CODE_COLS)
    if code is not None and code_col is not None:
        d = d[d[code_col].astype(str).str.zfill(6) == str(code).zfill(6)]
    shares = pd.to_numeric(d[share_col], errors="coerce").dropna()
    if shares.empty:
        return 0.0
    return _safe_div(float(shares.sum()), total_shares)


def unlock_ratio_30d(release: Union[pd.DataFrame, float, None],
                     total_shares: Optional[float],
                     code: Optional[str] = None,
                     asof: Optional[Any] = None,
                     window_days: int = 30) -> Optional[float]:
    """未来 N 日解禁比例（0~1）。`release` 可为明细表（需含 日期 + 股数）或直接给股数。"""
    return _window_sum(release, total_shares, code=code, asof=asof, window_days=window_days)


def reduce_plan_ratio(plan: Union[pd.DataFrame, float, None],
                      total_shares: Optional[float],
                      code: Optional[str] = None,
                      asof: Optional[Any] = None,
                      window_days: int = 180) -> Optional[float]:
    """减持计划占股本比例（0~1）。默认看未来 180 天内已披露的计划。"""
    return _window_sum(plan, total_shares, code=code, asof=asof, window_days=window_days)


def pledge_ratio(pledged_shares: Optional[float],
                 total_shares: Optional[float]) -> Optional[float]:
    """质押比例（0~1）。"""
    return _safe_div(pledged_shares, total_shares)


def goodwill_ratio(goodwill: Optional[float],
                   net_assets: Optional[float]) -> Optional[float]:
    """商誉 / 净资产（0~1）。"""
    return _safe_div(goodwill, net_assets)


def _thresholds(config: Optional[Mapping[str, Any]] = None) -> Dict[str, float]:
    """阈值解析：减持/质押**沿用 `governance` 段**（单一来源），只在此处新增解禁与商誉。"""
    cfg = config or CONFIG
    ev = dict((cfg.get("risk") or {}).get("events") or {})
    gov = dict(cfg.get("governance") or {})
    return {
        "unlock_30d": float(ev.get("unlock_30d", DEFAULTS["unlock_30d"])),
        "reduce_plan": float(ev.get("reduce_plan", gov.get("reduction_big", DEFAULTS["reduce_plan"]))),
        "pledge": float(ev.get("pledge", gov.get("pledge_block", DEFAULTS["pledge"]))),
        "pledge_warn": float(ev.get("pledge_warn", gov.get("pledge_watch", DEFAULTS["pledge_warn"]))),
        "goodwill": float(ev.get("goodwill", DEFAULTS["goodwill"])),
    }


def risk_event_gate(unlock: Optional[float] = None,
                    reduce: Optional[float] = None,
                    pledge: Optional[float] = None,
                    goodwill: Optional[float] = None,
                    config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """四事件规则闸门：`block_open`（否决开仓）/ `block_overnight`（禁隔夜+禁接力）。"""
    th = _thresholds(config)

    reasons = []
    block_open = False
    block_overnight = False

    if unlock is not None and unlock >= th["unlock_30d"]:
        block_open = True
        reasons.append(f"未来30日解禁 {unlock:.1%} ≥ {th['unlock_30d']:.0%}")
    if reduce is not None and reduce >= th["reduce_plan"]:
        block_open = True
        reasons.append(f"减持计划 {reduce:.1%} ≥ {th['reduce_plan']:.0%}（C4 一票否决）")
    if pledge is not None and pledge >= th["pledge"]:
        block_open = True
        reasons.append(f"质押比例 {pledge:.0%} ≥ {th['pledge']:.0%}（C4 一票否决）")
    elif pledge is not None and pledge >= th["pledge_warn"]:
        block_overnight = True
        reasons.append(f"质押比例 {pledge:.0%} ≥ {th['pledge_warn']:.0%}（禁隔夜/禁接力）")
    if goodwill is not None and goodwill >= th["goodwill"]:
        block_open = True
        reasons.append(f"商誉/净资产 {goodwill:.0%} ≥ {th['goodwill']:.0%}")

    return {
        "block_open": bool(block_open),
        "block_overnight": bool(block_open or block_overnight),
        "thresholds": th,
        "values": {"unlock_30d": unlock, "reduce_plan": reduce,
                   "pledge": pledge, "goodwill": goodwill},
        "reasons": reasons,
        "text": "；".join(reasons) if reasons else "四事件均未触发",
    }


def format_event_line(res: Dict[str, Any]) -> str:
    if not res:
        return "12.1: 数据缺失"
    return (f"12.1: 开仓 {'❌' if res.get('block_open') else '✅'}"
            f"｜隔夜 {'❌' if res.get('block_overnight') else '✅'}｜{res.get('text')}")
