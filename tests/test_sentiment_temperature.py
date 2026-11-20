"""F1 情绪温度与 F8 可成交约束测试。

用法: py tests/test_sentiment_temperature.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.backtest.engine import BacktestEngine  # noqa: E402
from src.backtest.replay import run_replay_compare  # noqa: E402
from src.factors.sentiment import (  # noqa: E402
    attach_temperature,
    classify_cycle,
    classify_cycle_temperature,
    compute_sentiment_from_pools,
)


def _sentiment_panel(n: int = 120) -> pd.DataFrame:
    """构造有周期性波动的情绪面板（避免单调序列无法检验方向）。"""
    dates = pd.bdate_range("2024-01-01", periods=n)
    i = np.arange(n, dtype=float)
    zt = 35 + 15 * np.sin(i / 6.0) + i * 0.08
    premium = 0.005 + 0.02 * np.sin(i / 6.0 + 0.5)
    return pd.DataFrame({
        "date": dates,
        "zt_count": zt.round(1),
        "dt_count": np.full(n, 4.0),
        "zhaban_count": 6.0,
        "zhaban_rate": (0.35 - 0.01 * np.sin(i / 6.0)).round(4),
        "max_board": (3 + 2 * np.sin(i / 8.0)).round(2),
        "limit_up_down_ratio": (zt / 4.0).round(4),
        "prev_zt_premium": premium.round(4),
        "breadth": (0.5 + 0.15 * np.sin(i / 5.0)).round(4),
        "damian_ratio": (0.03 - 0.01 * np.sin(i / 6.0)).clip(0.0, 1.0).round(4),
    })


def _limit_up_daily(n: int = 40, seed: int = 0, limit_days=(15, 16, 30)):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2024-01-01", periods=n)
    close = 10 * np.cumprod(1 + rng.normal(0, 0.008, n))
    for k in limit_days:
        if 0 < k < n:
            close[k] = round(close[k - 1] * 1.10, 2)
    high = close * 1.004
    low = close * 0.996
    for k in limit_days:
        if 0 < k < n:
            high[k] = close[k]      # 收盘封板 -> close == high
    return pd.DataFrame({
        "date": dates, "open": close * 0.998, "high": high, "low": low, "close": close,
        "volume": np.full(n, 1e6), "amount": close * 1e6,
        "pct_chg": pd.Series(close).pct_change().fillna(0).values * 100.0,
        "turnover": np.full(n, 0.1),
    })


# ----------------------------------------------------------------------
# F1: 情绪温度
# ----------------------------------------------------------------------
def test_temperature_range_and_direction():
    df = attach_temperature(_sentiment_panel())
    t = df["temperature"].dropna()
    assert len(t) > 50
    assert t.between(0, 100).all()
    # 温度应与涨停家数正相关（分位合成后仍保持方向）
    corr = df[["temperature", "zt_count"]].corr(method="spearman").iloc[0, 1]
    assert corr > 0.5, f"temperature 与 zt_count 的秩相关过低: {corr:.3f}"
    # ΔT 存在且有波动
    assert df["temperature_delta"].notna().sum() > 50


def test_temperature_no_lookahead():
    """截断未来数据后，历史某日的温度不能改变（无未来函数）。"""
    df = _sentiment_panel(100)
    full = attach_temperature(df)
    cut = attach_temperature(df.iloc[:70].copy())
    a = float(full["temperature"].iloc[69])
    b = float(cut["temperature"].iloc[69])
    assert abs(a - b) < 1e-9


def test_temperature_weights_renormalized():
    """缺失指标时自动剔除并重新归一化，不整体失效。"""
    df = _sentiment_panel(80).drop(columns=["damian_ratio"])
    out = attach_temperature(df)
    assert "p_damian_ratio" not in out.columns
    t = out["temperature"].dropna()
    assert len(t) > 30 and t.between(0, 100).all()
    assert out.attrs.get("temperature_components")


def test_classify_temperature_rules():
    def stage(**kw):
        return classify_cycle_temperature(kw)

    assert stage(temperature=95, temperature_delta=5, zhaban_rate=0.10,
                 prev_zt_premium=0.05) == "climax"
    assert stage(temperature=15, temperature_delta=0, zhaban_rate=0.30,
                 prev_zt_premium=-0.03) == "ice"
    assert stage(temperature=40, temperature_delta=-15, zhaban_rate=0.45,
                 prev_zt_premium=-0.04) == "retreat"
    assert stage(temperature=55, temperature_delta=8, zhaban_rate=0.20,
                 prev_zt_premium=0.02) == "fermentation"
    assert stage(temperature=65, temperature_delta=-5, zhaban_rate=0.25,
                 prev_zt_premium=0.01) == "divergence"
    assert stage(temperature=30, temperature_delta=6, zhaban_rate=0.20,
                 prev_zt_premium=0.01) == "repair"

    # 无温度数据时回退到固定阈值规则
    legacy_metrics = {
        "limit_up_down_ratio": 0.1, "max_board": 1, "zhaban_rate": 0.1,
        "prev_zt_premium": -0.03, "zt_count": 10,
    }
    assert classify_cycle_temperature(legacy_metrics) == classify_cycle(legacy_metrics)


def test_lianban_rate_board_aware():
    """连板率必须按板块涨停幅度判定：主板 +10% 算，创业板 +10% 不算。"""
    prev = pd.DataFrame({
        "代码": ["600000", "300750", "000001"],
        "涨跌幅": [10.0, 10.0, 10.0],
    })
    m = compute_sentiment_from_pools(pd.DataFrame(), prev, pd.DataFrame(), pd.DataFrame())
    # 返回值按 4 位小数取整
    assert abs(m["prev_zt_lianban_rate"] - round(2.0 / 3.0, 4)) < 1e-9
    assert abs(m["prev_zt_premium"] - 0.10) < 1e-9


# ----------------------------------------------------------------------
# F8: 可成交约束
# ----------------------------------------------------------------------
def test_engine_blocks_limit_up_close():
    df = _limit_up_daily(n=6, limit_days=(5,))
    sig = pd.DataFrame([{"date": df["date"].iloc[-1], "code": "600000", "action": "buy"}])
    blocked = BacktestEngine().run({"600000": df.copy()}, sig.copy(), block_limit_up_buy=True)
    allowed = BacktestEngine().run({"600000": df.copy()}, sig.copy(), block_limit_up_buy=False)
    assert len(blocked.trades) == 0, "收盘封涨停应买不进"
    assert len(allowed.trades) == 1 and allowed.trades.iloc[0]["action"] == "buy"


def test_replay_compare_smoke():
    data = {
        "600000": _limit_up_daily(seed=1),
        "000001": _limit_up_daily(seed=2, limit_days=(12, 20)),
        "300750": _limit_up_daily(seed=3, limit_days=(18,)),
    }
    res = run_replay_compare(
        data, top_k=2, min_board=1, max_hold_days=2, cycle_mode="legacy"
    )
    assert res is not None
    assert set(res["variants"]) == {"optimistic", "executable"}
    assert "execution_gap" in res
    assert "temperature" not in res["sentiment"].columns


def test_equal_weight_benchmark():
    from src.backtest.replay import equal_weight_benchmark

    def _two_day(closes):
        return pd.DataFrame({
            "date": pd.bdate_range("2024-01-01", periods=len(closes)),
            "open": closes, "high": closes, "low": closes, "close": closes,
            "volume": 1e6, "amount": 1e7, "pct_chg": 0.0, "turnover": 0.1,
        })

    bench = equal_weight_benchmark({
        "600000": _two_day([10.0, 11.0]),   # +10%
        "000001": _two_day([10.0, 9.0]),    # -10%
    })
    # 等权买入持有：均值 (1.1 + 0.9)/2 = 1.0
    assert abs(bench["total_return"]) < 1e-9
    assert bench["n_stocks"] == 2


def test_stage_performance_monotonic():
    """F1 验证：发酵 > 修复 > 冰点 > 退潮 的次日溢价应单调。"""
    from src.factors.sentiment import stage_performance

    cycles = ["ice", "ice", "repair", "repair", "fermentation", "fermentation", "retreat", "retreat"]
    premium = [None, -0.02, -0.02, 0.0, 0.0, 0.02, 0.02, -0.03]
    df = pd.DataFrame({
        "date": pd.bdate_range("2024-01-01", periods=8),
        "cycle": cycles,
        "temperature": [10, 10, 30, 30, 60, 60, 40, 40],
        "prev_zt_premium": premium,
        "zt_count": [20] * 8,
        "dt_count": [2] * 8,
        "breadth": [0.4] * 8,
    })
    out = stage_performance(df)
    assert out.attrs["monotonic_ok"] is True
    means = dict(zip(out["stage"], out["mean_premium_next"]))
    assert means["fermentation"] > means["repair"] > means["ice"] > means["retreat"]
    assert int(out.loc[out["stage"] == "fermentation", "n_days"].iloc[0]) == 2


def test_trade_gate():
    """F1 → 单笔：退潮禁开仓、发酵满额、ΔT 不明确时减半。"""
    from src.strategy.emotion_cycle import trade_gate

    retreat = trade_gate("retreat", temperature=10, delta=-20)
    assert retreat["allow"] is False and retreat["max_new_positions"] == 0

    ferm = trade_gate("fermentation", temperature=60, delta=8)
    assert ferm["allow"] is True and ferm["size_factor"] == 1.0
    assert ferm["max_new_positions"] == 2

    ice = trade_gate("ice", temperature=15, delta=1)
    assert ice["size_factor"] == 0.5 and ice["max_new_positions"] == 1


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()

