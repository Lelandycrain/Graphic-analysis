"""选股权重可配置性测试（对应框架文档 §6.2 #6）。

用法: py tests/test_selection_weights.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import CONFIG  # noqa: E402
from src.factors.technical import technical_score  # noqa: E402
from src.strategy.stock_selection import score_stock  # noqa: E402


def _daily(n: int = 90, drift: float = 0.8, vol: float = 0.01) -> pd.DataFrame:
    rng = np.random.default_rng(3)
    close = 10 * np.cumprod(1 + rng.normal(drift, vol, n))
    return pd.DataFrame({
        "date": pd.bdate_range("2024-01-01", periods=n),
        "open": close, "high": close * 1.01, "low": close * 0.99, "close": close,
        "volume": np.full(n, 2e6), "amount": close * 2e6,
        "pct_chg": pd.Series(close).pct_change().fillna(0).values * 100.0,
        "turnover": np.full(n, 0.08),
    })


def _cfg(weights: dict) -> dict:
    cfg = dict(CONFIG)
    sel = dict(CONFIG["selection"])
    sel["weights"] = weights
    cfg["selection"] = sel
    return cfg


def test_default_weights_unchanged():
    """默认权重 0.5/0.3/0.2 与原硬编码行为一致。"""
    df = _daily()
    res = score_stock(
        "600000", df, sector_rs=0.05,
        config=_cfg({"technical": 0.5, "leader": 0.3, "sector": 0.2}),
    )
    expected = round(float(technical_score(df)["score"]) * 0.5, 2)
    assert abs(res["technical"] - expected) < 0.02


def test_weights_are_normalized():
    """非归一化权重（1:1:0）应与等价的归一化权重（0.5:0.5:0）结果一致。"""
    df = _daily()
    a = score_stock("600000", df, sector_rs=0.10,
                    config=_cfg({"technical": 1.0, "leader": 1.0, "sector": 0.0}))
    b = score_stock("600000", df, sector_rs=0.10,
                    config=_cfg({"technical": 0.5, "leader": 0.5, "sector": 0.0}))
    assert abs(a["score"] - b["score"]) < 0.02


def test_sector_only_weight():
    """把权重全部给板块 RS：技术/龙头分量为 0，板块分量取归一化上限。"""
    df = _daily()
    res = score_stock("600000", df, sector_rs=0.20,
                      config=_cfg({"technical": 0.0, "leader": 0.0, "sector": 1.0}))
    assert res["sector"] == 100.0
    assert res["technical"] == 0.0
    assert res["leader"] == 0.0
    # 非强势股会被打 0.6 折，因此按 60 作为下界
    assert res["score"] >= 60.0


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
