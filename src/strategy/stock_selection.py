"""选股策略：综合技术面 + 龙头 + 板块强度 + 排雷，输出候选打分。

不做网络请求，输入为标准化的日线/池数据，便于回测复用。
"""
from __future__ import annotations

import logging
from typing import Dict, List, Optional

import pandas as pd

from src.config import CONFIG
from src.factors.leader import leader_score, market_dragon, build_limit_up_ladder
from src.factors.risk_filter import check_severe_deviation
from src.factors.technical import is_strong_stock, technical_score
from src.utils import get_board

logger = logging.getLogger(__name__)


def score_stock(
    code: str,
    daily_df: pd.DataFrame,
    leader_row: Optional[pd.Series] = None,
    market_max_board: int = 0,
    sector_rs: Optional[float] = None,
    index_daily: Optional[pd.DataFrame] = None,
    index_map: Optional[Dict[str, pd.DataFrame]] = None,
    config: Optional[Dict] = None,
) -> Dict[str, object]:
    """对单只股票综合打分（0~100），并给出排雷结论。

    权重来自 `config["selection"]["weights"]`（默认 技术 0.5 / 龙头 0.3 / 板块 0.2），
    会自动归一化到和为 1；改动权重不需要改代码（对应框架文档 §6.2 #6）。
    """
    cfg = (config or CONFIG)
    comps: Dict[str, float] = {}
    reasons: List[str] = []

    sel = cfg.get("selection", {}) or {}
    raw_w = sel.get("weights", {}) or {}
    w_tech = float(raw_w.get("technical", 0.5))
    w_leader = float(raw_w.get("leader", 0.3))
    w_sector = float(raw_w.get("sector", 0.2))
    w_sum = w_tech + w_leader + w_sector
    if w_sum <= 0:
        w_tech, w_leader, w_sector, w_sum = 0.5, 0.3, 0.2, 1.0
    w_tech, w_leader, w_sector = w_tech / w_sum, w_leader / w_sum, w_sector / w_sum

    # 技术面 0~100
    tech = technical_score(daily_df)
    comps["technical"] = float(tech["score"]) * w_tech

    strong = is_strong_stock(daily_df, cfg)

    # 龙头 0~100
    lead = 0.0
    if leader_row is not None:
        lead = leader_score(leader_row, market_max_board)
    comps["leader"] = lead * w_leader

    # 板块 RS -> 归一化到 0~100
    rs_component = 0.0
    if sector_rs is not None and pd.notna(sector_rs):
        rs_component = max(0.0, min(1.0, (sector_rs + 0.05) / 0.20)) * 100.0
    comps["sector"] = rs_component * w_sector

    total = sum(comps.values())
    if not strong.get("is_strong", False):
        total *= 0.6
        reasons.extend(strong.get("reasons", []))

    # 排雷：严重异动（按板块取各自基准指数）
    risk_level = "unknown"
    bench = None
    if index_map is not None:
        bench = index_map.get(get_board(code))
    if bench is None:
        bench = index_daily
    if bench is not None and not bench.empty:
        dev = check_severe_deviation(code, daily_df, bench)
        risk_level = dev["level"]
        if dev["level"] == "severe" or dev.get("block_open"):
            total = 0.0
            reasons.extend(dev["reasons"])
        elif dev.get("deviation_level") == "YELLOW":
            total *= 0.5  # YELLOW：仓位减半（score 减半，等价于仓位减半）
            reasons.extend(dev["reasons"])

    return {
        "code": code,
        "score": round(total, 2),
        "technical": round(comps["technical"], 2),
        "leader": round(comps["leader"], 2),
        "sector": round(comps["sector"], 2),
        "risk_level": risk_level,
        "is_strong": bool(strong.get("is_strong", False)),
        "reasons": reasons,
    }


def select_candidates(
    daily_map: Dict[str, pd.DataFrame],
    zt_pool_df: Optional[pd.DataFrame] = None,
    index_daily: Optional[pd.DataFrame] = None,
    sector_map: Optional[Dict[str, str]] = None,
    sector_metrics: Optional[Dict[str, Dict]] = None,
    index_map: Optional[Dict[str, pd.DataFrame]] = None,
    top_n: int = 20,
    config: Optional[Dict] = None,
) -> pd.DataFrame:
    """从候选集合中选出打分最高的 top_n。"""
    ladder = build_limit_up_ladder(zt_pool_df) if zt_pool_df is not None else pd.DataFrame()
    max_board = int(ladder["board_count"].max()) if not ladder.empty else 0
    leader_by_code = {r["code"]: r for _, r in ladder.iterrows()} if not ladder.empty else {}

    rows: List[Dict[str, object]] = []
    for code, df in daily_map.items():
        try:
            sector = (sector_map or {}).get(code)
            sector_rs = None
            if sector and sector_metrics and sector in sector_metrics:
                sector_rs = sector_metrics[sector].get("rs_5d")
            res = score_stock(
                code=code,
                daily_df=df,
                leader_row=leader_by_code.get(code),
                market_max_board=max_board,
                sector_rs=sector_rs,
                index_daily=index_daily,
                index_map=index_map,
                config=config,
            )
            rows.append(res)
        except Exception as e:  # noqa: BLE001
            logger.warning("打分失败 %s: %s", code, e)

    if not rows:
        return pd.DataFrame()
    out = pd.DataFrame(rows).sort_values("score", ascending=False).reset_index(drop=True)
    return out.head(top_n)
