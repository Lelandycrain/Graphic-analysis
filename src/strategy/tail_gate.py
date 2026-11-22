"""X7 排雷与尾部风险：把"左尾"量化，并用实测阈值做闸门。

[实测（`run_tail_study.py`，228 只 / 2630 个涨停样本，2024-2026）]
  T+1 收益：均值 +2.02%、5% 分位 −8.52%、**CVaR5% −10.98%**、最差 −56.76%
  持有 3 日最大回撤：**CVaR5% −20.73%**；3 日内跌停 **13.3%**

  按 **20 日累计偏离**（交易所「严重异动」口径）分档：
        <50%     n=2366  均值 +2.03%  CVaR −9.81%   跌停 **10.7%**
        50~100%  n= 241  均值 +2.05%  CVaR −12.15%  跌停 **37.3%**
        ≥100%    n=  23  均值 +1.23%  CVaR **−44.52%** 跌停 26.1%
    → **均值几乎不变，但左尾急剧恶化**：这就是"排雷不提高收益、只压缩左尾"

  按 **60 日位置**：低<50% 跌停 **3.6%** ｜ 中 6.2% ｜ 高>80% **17.1%**（4.7 倍）
  按 **连板数**：首板 8.0% ｜ 2 板 **25.5%** ｜ 3 板+ **42.5%**（高收益 = 高尾险）

  排雷规则（dev20<100 且 pos60<0.8）：
        全部     均值 +2.02%  CVaR −10.98%  跌停 13.3%
        排雷后   均值 +1.98%  CVaR **−7.52%** 跌停 **4.9%**（保留 31.6% 样本）
        → **均值 −0.04pct（几乎不变）、CVaR +3.46pct、跌停率 −63%**
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

from src.config import CONFIG

# 实测阈值（[需校准]，来自 run_tail_study.py）
DEV_WATCH = 50.0        # 20 日累计偏离 50%：跌停率 37.3%
DEV_BLOCK = 100.0       # 100%：CVaR −44.52%（交易所严重异动口径）
POS_HIGH = 0.80         # 60 日位置 >80%：跌停率 17.1%
BOARD_HOT = 3.0         # 连板 >=3：跌停率 42.5%


def _cfg(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return dict(((config or CONFIG).get("tail_gate") or {}))


def cvar(returns, q: float = 0.05) -> Optional[float]:
    """CVaR（最差 q 分位的均值）。样本 <20 返回 None。"""
    import numpy as np
    import pandas as pd

    v = pd.Series(returns).dropna().to_numpy(float)
    if len(v) < 20:
        return None
    thr = np.percentile(v, q * 100)
    tail = v[v <= thr]
    return float(tail.mean()) if len(tail) else None


def tail_gate(dev20: Optional[float] = None, pos60: Optional[float] = None,
              board: Optional[float] = None,
              config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """排雷闸门：输出 `block_open`（禁开仓）/ `block_overnight`（禁隔夜）/ 仓位折减。

    **不改总仓位**（`cap_mult ≡ 1.0`），只逐票处置。
    """
    c = _cfg(config)
    dev_watch = float(c.get("dev_watch", DEV_WATCH))
    dev_block = float(c.get("dev_block", DEV_BLOCK))
    pos_high = float(c.get("pos_high", POS_HIGH))
    board_hot = float(c.get("board_hot", BOARD_HOT))

    reasons = []
    block_open = False
    block_overnight = False
    pos_mult = 1.0

    if dev20 is not None and dev20 >= dev_block:
        block_open = True
        reasons.append(f"20 日累计偏离 {dev20:.0f}% ≥ {dev_block:.0f}%（严重异动）→ 禁开仓")
    elif dev20 is not None and dev20 >= dev_watch:
        block_overnight = True
        reasons.append(f"20 日累计偏离 {dev20:.0f}% ≥ {dev_watch:.0f}% → 禁隔夜")

    if pos60 is not None and pos60 >= pos_high:
        block_overnight = True
        reasons.append(f"60 日位置 {pos60:.0%} ≥ {pos_high:.0%} → 禁隔夜（跌停率 17.1%）")

    if board is not None and board >= board_hot:
        pos_mult = 0.5
        block_overnight = True
        reasons.append(f"连板 {board:.0f} ≥ {board_hot:.0f} → 仓位减半 + 禁隔夜（跌停率 42.5%）")

    lv = "block" if block_open else ("watch" if block_overnight else "clean")
    return {"level": lv, "block_open": block_open, "block_overnight": block_overnight,
            "position_mult": pos_mult, "cap_mult": 1.0,
            "reasons": reasons or ["无尾部红旗"],
            "text": {"block": "禁开仓（严重异动）", "watch": "降级：禁隔夜/减半",
                     "clean": "无尾部红旗"}[lv]}


def format_tail_line(res: Mapping[str, Any]) -> str:
    if not res:
        return "X7: 数据缺失"
    return (f"X7: {res.get('level')}（{res.get('text')}）｜仓位×{res.get('position_mult', 1.0):.1f}"
            f"｜{'；'.join(res.get('reasons') or [])}")
