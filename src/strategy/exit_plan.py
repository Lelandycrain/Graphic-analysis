"""X3 卖出与持有：**实测校准**的退出参数（不是教科书数字）。

[实测来源] `run_exit_study.py`（92 只 / 1217 个打板样本 / 2024-2026）

A) 持有期曲线（无止损）：T+1 +1.86% → **T+2 +2.04%（最优）** → T+5 +1.47% → T+10 +0.54%
   → **越持越差**，20 日不适用（打板的溢价集中在 1~3 日）。

B) 固定止损 × 持有（期望 %）：
        止损     T+1     T+3     T+5     T+10
        3%     +1.84   **+2.49** **+2.53** +2.04
        5%     +1.83   +2.38   +2.41   +1.75
        7%     +1.78   +2.24   +2.10   +1.53
       10%     +1.78   +2.03   +1.87   +1.23
       无止损  +1.86   +1.85   +1.47   **+0.54**
   → **加止损显著提升期望**（3%+T+5 +2.53% vs 无止损 +1.47%）；**越紧越好**（3%>5%>7%>10%）
   → 最优组合 = **3~5% 止损 + 持有 3~5 日**

C) ATR 止损：固定 5%（期望 **+2.41%**，盈亏比 3.35）**优于** 2×ATR≈13.2%（+1.78%，1.72）
   → A 股打板后波动结构不平稳，**ATR 太宽**，用**固定百分比**更好。

D) 2R 止盈：纯止损 +2.41% → 加 2R 止盈降到 **+2.00%**（−0.41pct）
   → **固定止盈砍掉了大赢家** → 不设固定止盈，让盈利跑，用止损控风险。
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

# 实测最优（打板买点）
MEASURED: Dict[str, Dict[str, Any]] = {
    "打板": {"stop_pct": 0.03, "max_hold_days": 3, "take_profit": None,
             "expectancy": 2.49, "note": "3% 止损 + 持 3 日期望 +2.49%（实测最优）"},
    "半路": {"stop_pct": 0.03, "max_hold_days": 1, "take_profit": None,
             "expectancy": -0.28, "note": "半路本身负期望，止损再紧也没用 —— 不做"},
    "低吸": {"stop_pct": 0.05, "max_hold_days": 5, "take_profit": None,
             "expectancy": 0.13, "note": "低吸需叠加 C5（位置<20%+缩量）才有意义"},
    "弱转强": {"stop_pct": 0.05, "max_hold_days": 3, "take_profit": None,
               "expectancy": 0.29, "note": "弱转强期望≈0，只当'不亏'"},
}

DEFAULTS = {"stop_pct": 0.05, "max_hold_days": 3, "take_profit": None,
            "expectancy": None, "note": "未匹配买点，用保守默认（5% 止损 / 3 日）"}


def recommend_exit(kind: Optional[str] = None,
                   config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """按买点类型给**实测校准**的退出参数（止损 / 最长持有 / 是否止盈）。

    **不设固定止盈**：实测加 2R 止盈会把期望从 +2.41% 降到 +2.00%。
    """
    k = kind if kind in MEASURED else None
    base = dict(MEASURED.get(k, DEFAULTS))
    return {"kind": k, "cap_mult": 1.0, **base,
            "exit_rules": ["止损：固定百分比（不是 ATR）",
                           "到期：到 max_hold_days 收盘无条件离场",
                           "止盈：不设固定 R 倍数（会砍掉大赢家）"],
            "text": base.get("note", "未匹配买点，用保守默认（5% 止损 / 3 日）")}


def format_exit_line(kind: Optional[str] = None) -> str:
    r = recommend_exit(kind)
    tp = "不设" if r["take_profit"] is None else f"{r['take_profit']:.0%}"
    exp = r.get("expectancy")
    exp_txt = "n/a" if exp is None else f"{exp:+.2f}%"
    return (f"X3: {r['kind'] or '默认'}｜止损 {r['stop_pct']:.0%}｜最长持 "
            f"{r['max_hold_days']} 日｜止盈 {tp}｜期望 {exp_txt}")
