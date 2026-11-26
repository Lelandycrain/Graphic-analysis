"""板块周期阶段识别（PL1~PL5）：启动 → 主升 → 高位振荡 → 轮动 → 退潮。

口径来源：docs/A股短线交易知识问答.md 第 4 章；阈值取自 config["sector_stage"]（[需回测校准]）。

判定顺序（先匹配先生效，doc 4.3.2）：
    PL5 退潮 → PL4 多题材轮动 → PL3 高位振荡 → PL2 主线主升 → PL1 启动 → PL0 无信号

用途：把"板块周期"从主观判断变成可回测的分档，输出仓位上限（cap）与操作细则。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from src.config import CONFIG

logger = logging.getLogger(__name__)

STAGES: Sequence[str] = ("PL0", "PL1", "PL2", "PL3", "PL4", "PL5")

STAGE_NAMES: Dict[str, str] = {
    "PL0": "无信号",
    "PL1": "启动/发酵",
    "PL2": "主线主升",
    "PL3": "高位振荡+补涨",
    "PL4": "多题材轮动",
    "PL5": "退潮",
}

# 各阶段应对细则（doc 4.4），cap 为相对总资金的仓位上限
STAGE_PLAN: Dict[str, Dict[str, Any]] = {
    "PL0": {"cap": 0.00, "pick": "不参与", "buy": "—", "sell": "—"},
    "PL1": {"cap": 0.20, "pick": "首板/二板龙头", "buy": "打板/半路", "sell": "次日不涨停即走"},
    "PL2": {"cap": 0.70, "pick": "龙头/中军", "buy": "回踩/半路", "sell": "龙头断板/放量滞涨"},
    "PL3": {"cap": 0.40, "pick": "低位补涨/支线", "buy": "低吸", "sell": "快进快出，1~2 日"},
    "PL4": {"cap": 0.20, "pick": "最强首板", "buy": "打板", "sell": "次日冲高即走"},
    "PL5": {"cap": 0.00, "pick": "不选股", "buy": "—", "sell": "空仓，等冰点"},
}


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("sector_stage") or {}))


def classify_sector_stage(
    pct_chg: float,
    limit_up_count: int,
    board_max: int,
    leader_pct: float = 0.0,
    leader_broken: bool = False,
    breadth: Optional[float] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> str:
    """判定板块所处阶段。

    参数（均为当日截面数据）：
        pct_chg        板块涨跌幅（小数，0.01 = 1%）
        limit_up_count 板块内涨停家数
        board_max      板块内最高连板数
        leader_pct     板块龙头当日涨跌幅
        leader_broken  龙头是否断板（昨日涨停今日未涨停）
        breadth        板块广度（上涨家数 / 总家数，0~1）
    """
    c = _cfg(config)
    pct = float(pct_chg or 0.0)
    zt = int(limit_up_count or 0)
    bmax = int(board_max or 0)
    lpct = float(leader_pct or 0.0)
    br = float(breadth) if breadth is not None else None

    # PL5 退潮：龙头断板 + 板块下跌 + 涨停骤降
    if leader_broken and pct < float(c.get("retreat_pct", -0.02)) and zt <= int(c.get("retreat_zt_max", 1)):
        return "PL5"

    # PL4 多题材轮动：无连板 + 涨幅小 + 涨停很少
    if (
        bmax <= int(c.get("rotation_board_max", 1))
        and abs(pct) < float(c.get("rotation_pct_abs", 0.01))
        and zt <= int(c.get("rotation_zt_max", 2))
    ):
        return "PL4"

    # PL3 高位振荡：龙头滞涨/断板，但板块仍有补涨（涨停 >= 3）
    if (
        (leader_broken or lpct < float(c.get("oscillation_leader_pct", 0.02)))
        and zt >= int(c.get("oscillation_zt_min", 3))
    ):
        return "PL3"

    # PL2 主升：龙头连板 >= 3 且涨停 >= 5 且广度 > 0.6
    if (
        bmax >= int(c.get("rise_board_min", 3))
        and zt >= int(c.get("rise_zt_min", 5))
        and (br is None or br > float(c.get("rise_breadth_min", 0.60)))
    ):
        return "PL2"

    # PL1 启动：涨停 1~3 家，最高连板 <= 2
    if int(c.get("start_zt_min", 1)) <= zt <= int(c.get("start_zt_max", 3)) and bmax <= int(
        c.get("start_board_max", 2)
    ):
        return "PL1"

    return "PL0"


def stage_plan(stage: str) -> Dict[str, Any]:
    """返回阶段的仓位上限与操作细则。"""
    key = stage if stage in STAGE_PLAN else "PL0"
    plan = dict(STAGE_PLAN[key])
    plan["stage"] = key
    plan["name"] = STAGE_NAMES[key]
    return plan


def confirm_stage(
    series: Sequence[str],
    min_days: Optional[int] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> str:
    """阶段确认（doc 4.3.3）：最近 N 日同阶段才算确认，否则 PL0。

    单日跳变（如 PL1 → PL5）应被标记为异常，由调用方人工复核。
    """
    c = _cfg(config)
    n = int(min_days if min_days is not None else c.get("confirm_days", 3))
    seq = [s for s in series if s][-n:]
    if not seq:
        return "PL0"
    return seq[0] if all(s == seq[0] for s in seq) else "PL0"


def stage_from_metrics(
    metrics: Mapping[str, Any],
    limit_up_count: int,
    board_max: int,
    leader_pct: float = 0.0,
    leader_broken: bool = False,
    breadth: Optional[float] = None,
    window: int = 3,
    config: Optional[Mapping[str, Any]] = None,
) -> str:
    """便捷入口：从 `sector_strength.compute_sector_metrics()` 的输出取区间涨幅再判定。

    metrics 需要包含 `pct_chg_{window}d`（小数）。
    """
    pct = metrics.get(f"pct_chg_{window}d")
    try:
        pct_val = float(pct)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        pct_val = 0.0
    return classify_sector_stage(
        pct_val,
        limit_up_count,
        board_max,
        leader_pct=leader_pct,
        leader_broken=leader_broken,
        breadth=breadth,
        config=config,
    )


def sector_stage_table(
    zt_pool: pd.DataFrame,
    daily_map: Optional[Mapping[str, pd.DataFrame]] = None,
    sector_map: Optional[Mapping[str, str]] = None,
    broken_sectors: Optional[Sequence[str]] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> pd.DataFrame:
    """从涨停池（+ 可选个股日线）聚合出各板块的阶段表。

    板块涨幅与广度优先用 `daily_map` 的真实日收益；缺失时退化为"涨停股平均涨幅"代理
    （会偏高，仅用于排序，不作为交易依据）。

    返回列：sector, limit_up_count, board_max, leader_pct, pct_chg, breadth,
            leader_broken, stage, stage_name, cap, pick, buy, sell
    """
    from src.factors.leader import build_limit_up_ladder

    ladder = build_limit_up_ladder(zt_pool) if zt_pool is not None else pd.DataFrame()
    if ladder is None or ladder.empty:
        return pd.DataFrame()

    ladder = ladder.copy()
    ladder["industry"] = ladder["industry"].fillna("").astype(str)
    ladder = ladder[ladder["industry"] != ""]
    if ladder.empty:
        return pd.DataFrame()
    ladder["pct_dec"] = pd.to_numeric(ladder["pct_chg"], errors="coerce") / 100.0

    broken = set(broken_sectors or [])

    def _last_ret(code: str) -> Optional[float]:
        if not daily_map:
            return None
        df = daily_map.get(code)
        if df is None or len(df) < 2:
            return None
        close = pd.to_numeric(df["close"], errors="coerce").dropna()
        if len(close) < 2 or not close.iloc[-2]:
            return None
        return float(close.iloc[-1] / close.iloc[-2] - 1.0)

    rows: List[Dict[str, Any]] = []
    for sector, grp in ladder.groupby("industry"):
        codes = grp["code"].astype(str).tolist()
        rets = [r for r in (_last_ret(c) for c in codes) if r is not None]
        if sector_map:
            extra = [c for c, s in sector_map.items() if s == sector and c not in codes]
            rets += [r for r in (_last_ret(c) for c in extra) if r is not None]

        if rets:
            pct = float(np.mean(rets))
            breadth = float(np.mean([1.0 if r > 0 else 0.0 for r in rets]))
        else:
            pct = float(grp["pct_dec"].mean())
            breadth = None

        leader_pct = float(grp["pct_dec"].max())
        zt_count = int(len(grp))
        board_max = int(grp["board_count"].max())
        stage = classify_sector_stage(
            pct,
            zt_count,
            board_max,
            leader_pct=leader_pct,
            leader_broken=sector in broken,
            breadth=breadth,
            config=config,
        )
        plan = stage_plan(stage)
        rows.append({
            "sector": sector,
            "limit_up_count": zt_count,
            "board_max": board_max,
            "leader_pct": round(leader_pct, 4),
            "pct_chg": round(pct, 4),
            "breadth": None if breadth is None else round(breadth, 4),
            "leader_broken": sector in broken,
            "stage": stage,
            "stage_name": plan["name"],
            "cap": plan["cap"],
            "pick": plan["pick"],
            "buy": plan["buy"],
            "sell": plan["sell"],
        })

    out = pd.DataFrame(rows)
    return out.sort_values(
        ["cap", "limit_up_count", "board_max"], ascending=[False, False, False]
    ).reset_index(drop=True)

