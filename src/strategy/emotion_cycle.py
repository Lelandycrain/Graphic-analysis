"""情绪周期策略：阶段 -> 仓位上限 / 可参与模式 / 操作建议。"""
from __future__ import annotations

from typing import Dict, Optional

from src.config import CONFIG

CYCLE_LABELS: Dict[str, str] = {
    "ice": "冰点",
    "repair": "修复",
    "fermentation": "发酵",
    "climax": "高潮",
    "divergence": "分歧",
    "retreat": "退潮",
}

# 各阶段允许的参与模式
CYCLE_MODES: Dict[str, Dict[str, bool]] = {
    "ice":        {"try": True,  "low_suck": False, "chase": False, "daban": False, "empty": False},
    "repair":     {"try": True,  "low_suck": True,  "chase": False, "daban": False, "empty": False},
    "fermentation": {"try": False, "low_suck": True, "chase": True,  "daban": True,  "empty": False},
    "climax":     {"try": False, "low_suck": True,  "chase": True,  "daban": True,  "empty": False},
    "divergence": {"try": False, "low_suck": True,  "chase": False, "daban": False, "empty": False},
    "retreat":    {"try": False, "low_suck": False, "chase": False, "daban": False, "empty": True},
}

CYCLE_ADVICE: Dict[str, str] = {
    "ice": "轻仓试错，等修复，只做辨识度最高的先手。",
    "repair": "轻到中仓，做弱转强/低吸，确认修复。",
    "fermentation": "加仓主线核心，可打板/半路。",
    "climax": "积极参与但注意高位风险，主线龙头为主。",
    "divergence": "减仓，做高低切换/补涨，降低预期。",
    "retreat": "空仓或极轻仓，管住手，等冰点。",
}


def cycle_cap(cycle: str, config: Optional[Dict] = None) -> float:
    """阶段总仓位上限。"""
    cfg = (config or CONFIG)["position"]["cycle_cap"]
    return float(cfg.get(cycle, 0.0))


def is_tradable(cycle: str) -> bool:
    """该阶段是否允许开新仓。"""
    return cycle != "retreat" and cycle_cap(cycle) > 0


def allowed_modes(cycle: str) -> Dict[str, bool]:
    return CYCLE_MODES.get(cycle, CYCLE_MODES["ice"])


def advice(cycle: str) -> str:
    return CYCLE_ADVICE.get(cycle, "")


def trade_gate(
    cycle: str,
    temperature: Optional[float] = None,
    delta: Optional[float] = None,
    config: Optional[Dict] = None,
) -> Dict[str, object]:
    """每笔交易的前置闸门（F1 → 单笔执行的唯一入口）。

    返回:
        allow            是否允许开新仓
        cap              该阶段总仓位上限
        size_factor      额外仓位折扣（方向不明确时 0.5）
        modes            允许的买点模式
        max_new_positions 当日最多新开仓数
        note             操作提示

    ΔT 的“置信度折扣”：|ΔT|<3 时温度方向不明确，仓位减半。
    """
    cap = cycle_cap(cycle, config)
    gate: Dict[str, object] = {
        "cycle": cycle,
        "allow": cap > 0,
        "cap": cap,
        "size_factor": 1.0,
        "modes": allowed_modes(cycle),
        "max_new_positions": 0,
        "note": advice(cycle),
    }
    if not gate["allow"]:
        gate["note"] = "退潮/无仓位：禁止开新仓"
        return gate

    if temperature is not None and delta is not None:
        try:
            if abs(float(delta)) < 3:
                gate["size_factor"] = 0.5
                gate["note"] = f"{gate['note']}（ΔT={float(delta):+.1f}，方向不明，仓位减半）"
        except (TypeError, ValueError):
            pass

    gate["max_new_positions"] = 2 if cap >= 0.5 else 1
    return gate


def label(cycle: str) -> str:
    return CYCLE_LABELS.get(cycle, cycle)
