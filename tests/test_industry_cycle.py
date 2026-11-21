"""I1 产业景气测试：指标构造、四象限、打分、playbook（不联网）。

用法: py tests/test_industry_cycle.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.industry_cycle import (  # noqa: E402
    CHAINS,
    chain_indicators,
    chain_playbook,
    chain_score,
    format_industry_line,
)

_CFG = {"industry": {"mom_short": 5, "mom_long": 10, "inv_window": 30,
                     "inv_chg_win": 5, "mom_thr": 0.05,
                     "inv_low": 0.30, "inv_mid": 0.50, "inv_high": 0.80}}


def _fut(n=40, drift=0.01):
    idx = pd.bdate_range("2026-01-01", periods=n)
    px = 1000.0 * np.cumprod(np.full(n, 1 + drift))
    return pd.DataFrame({"close": px, "volume": 1.0, "oi": 2.0}, index=idx)


def _inv(n=40, level=100.0, trend=0.0):
    """库存序列（与期货同频，全部"已发布"）。"""
    idx = pd.bdate_range("2026-01-01", periods=n)
    return pd.DataFrame({"price": 1000.0, "inv": level + trend * np.arange(n)}, index=idx)


def test_indicators_no_lookahead():
    fut, inv = _fut(), _inv()
    ind = chain_indicators(fut, inv, config=_CFG)
    assert {"price", "mom_20", "mom_60", "inv", "inv_pct", "inv_chg_4w"} <= set(ind.columns)
    # mom_5 = 窗口 5 的涨幅；最后一行的动量只用 <= 当日数据
    assert abs(ind["mom_20"].iloc[-1] - ((1.01 ** 5) - 1)) < 1e-6
    # 截断后（去掉最后一行）计算出的倒数第二行动量，应与完整数据同一行一致
    ind2 = chain_indicators(fut.iloc[:-1], inv.iloc[:-1], config=_CFG)
    assert abs(ind["mom_20"].iloc[-2] - ind2["mom_20"].iloc[-1]) < 1e-9


def test_four_quadrants():
    cfg = _CFG
    # 紧俏：价格涨 + 库存低位（库存持续下降）
    ind = chain_indicators(_fut(drift=0.01), _inv(level=200, trend=-3), config=cfg)
    r = chain_score(ind.iloc[-1], sign=1, config=cfg)
    assert r["price_up"] is True and r["inv_low"] is True and r["level"] == "tight"

    # 过剩：价格跌 + 库存高位
    ind2 = chain_indicators(_fut(drift=-0.01), _inv(level=50, trend=3), config=cfg)
    r2 = chain_score(ind2.iloc[-1], sign=1, config=cfg)
    assert r2["level"] == "glut" and r2["score"] < r["score"]

    # 补库：价格涨 + 库存高位
    ind3 = chain_indicators(_fut(drift=0.01), _inv(level=50, trend=3), config=cfg)
    assert chain_score(ind3.iloc[-1], config=cfg)["level"] == "rebuild"

    # 去库：价格跌 + 库存低位
    ind4 = chain_indicators(_fut(drift=-0.01), _inv(level=200, trend=-3), config=cfg)
    assert chain_score(ind4.iloc[-1], config=cfg)["level"] == "destock"


def test_sign_flip_for_cost_chain():
    """sign=-1（成本型链条）：价格跌 = 利好。"""
    ind = chain_indicators(_fut(drift=-0.01), _inv(level=200, trend=-3), config=_CFG)
    r = chain_score(ind.iloc[-1], sign=-1, config=_CFG)
    assert r["price_up"] is True          # 成本下降视为"好"
    assert r["level"] == "tight"


def test_playbook_and_line():
    ind = chain_indicators(_fut(drift=0.01), _inv(level=200, trend=-3), config=_CFG)
    r = chain_score(ind.iloc[-1], config=_CFG)
    plan = chain_playbook(r)
    assert plan["cap_mult"] == 1.0                 # 不改总仓位
    # 实测无预测力 -> 明确标注，禁止当信号用
    assert plan["signal_valid"] is False
    assert "无预测力" in plan["claim"]
    assert plan["bias"] == 1 and "过夜" in plan["overnight"]
    snap = pd.DataFrame([
        {"industry": "钢铁", "level": "tight", "score": 80},
        {"industry": "工业金属", "level": "rebuild", "score": 40},
        {"industry": "建筑材料", "level": "glut", "score": 20},
    ])
    line = format_industry_line(snap, top=2)
    assert "I1:" in line and "钢铁" in line and "最弱" in line


def test_missing_data():
    r = chain_score(pd.Series({"price": 1000.0}), config=_CFG)
    assert r["level"] == "unknown" and r["score"] is None
    assert format_industry_line(pd.DataFrame()) == "I1: 数据缺失"


def test_chains_mapping():
    for name, meta in CHAINS.items():
        assert {"ths", "futures", "inv99", "sign"} <= set(meta)
        assert meta["futures"].endswith("0")


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
