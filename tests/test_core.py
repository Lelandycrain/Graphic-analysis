"""核心逻辑测试（可用 python tests/test_core.py 直接运行，也兼容 pytest）。"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import DEVIATION_BENCHMARK, BENCHMARK_EXCHANGE  # noqa: E402
from src.data.cleaner import cross_validate_lhb, standardize_daily  # noqa: E402
from src.factors.risk_filter import check_severe_deviation, compute_window_deviation  # noqa: E402
from src.strategy.position import PositionSizer  # noqa: E402
from src.utils import get_benchmark_index, get_board, get_limit_pct  # noqa: E402


def _daily(seed=0, n=40, drift=0.0, vol=0.01):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2024-01-01", periods=n)
    close = 10 * np.cumprod(1 + rng.normal(drift, vol, n))
    return pd.DataFrame({
        "date": dates, "open": close, "high": close * 1.01, "low": close * 0.99,
        "close": close, "volume": 1e6, "amount": 1e7, "pct_chg": 0.0, "turnover": 0.1,
    })


def test_benchmark_constants():
    assert DEVIATION_BENCHMARK["sh_main"] == "000002"
    assert DEVIATION_BENCHMARK["sz_main"] == "399107"
    assert DEVIATION_BENCHMARK["bse"] == "899050"
    assert DEVIATION_BENCHMARK["chinext"] == "399102"
    assert DEVIATION_BENCHMARK["star"] == "000688"


def test_board_mapping():
    assert get_board("600000") == "sh_main"
    assert get_board("000001") == "sz_main"
    assert get_board("300750") == "chinext"
    assert get_board("688981") == "star"
    assert get_benchmark_index("600000") == "000002"
    assert get_benchmark_index("300750") == "399102"
    assert get_benchmark_index("688981") == "000688"
    assert get_limit_pct("300750") == 0.20


def test_standardize_daily():
    raw = pd.DataFrame({
        "日期": ["2024-01-02", "2024-01-03"],
        "开盘": [10, 11], "收盘": [11, 12], "最高": [11.5, 12.5], "最低": [9.8, 10.5],
        "成交量": [100, 200], "成交额": [1000, 2000], "涨跌幅": [10, 9.09], "换手率": [0.05, 0.06],
    })
    out = standardize_daily(raw)
    assert list(out.columns) == ["date", "open", "high", "low", "close", "volume", "amount", "pct_chg", "turnover"]
    assert len(out) == 2


def test_deviation_severe():
    index = _daily(seed=9, n=40, drift=0.0, vol=0.005)
    # 个股 10 日翻倍
    stock = _daily(seed=1, n=40, drift=0.08, vol=0.01)
    r = check_severe_deviation("600000", stock, index)
    assert r["dev10"] is not None
    # 在极端上涨下应达到 severe 或至少偏离为正
    assert r["dev10"] > 0
    # 区间法（旧近似）保留对照：deviation 恰好等于 stock_ret - index_ret
    d = compute_window_deviation(stock, index, 10, method="interval")
    assert d["deviation"] == d["stock_ret"] - d["index_ret"]
    # 默认改为逐日差值累加（交易所口径），与区间法不再严格相等
    d_daily = compute_window_deviation(stock, index, 10, method="daily")
    assert d_daily["method"] == "daily"
    assert d_daily["deviation"] is not None


def test_position_sizing():
    sizer = PositionSizer()
    shares = sizer.size(1_000_000, 10.0, "climax")
    assert shares > 0 and shares % 100 == 0
    assert sizer.size(1_000_000, 10.0, "retreat") == 0


def test_lhb_cross_validate():
    ak = pd.DataFrame({
        "代码": ["600000"], "名称": ["X"], "上榜日": ["2024-01-02"],
        "龙虎榜净买额": [1000.0], "龙虎榜买入额": [2000.0], "龙虎榜卖出额": [1000.0],
        "龙虎榜成交额": [3000.0], "涨跌幅": [10.0], "换手率": [0.1], "流通市值": [1e9],
    })
    ts = pd.DataFrame({
        "trade_date": ["20240102"], "ts_code": ["600000.SH"], "name": ["X"],
        "net_amount": [900.0], "l_buy": [2000.0], "l_sell": [1100.0],
    })
    out = cross_validate_lhb(ak, ts, "20240102")
    assert len(out) == 1
    assert out.iloc[0]["flag"] == "both_agree"
    assert out.iloc[0]["net_direction_agree"]


def test_validate_compare():
    from src.data.validate import compare_stock, quality_verdict

    dates = pd.bdate_range("2024-01-01", periods=10)
    close = np.linspace(10, 11, 10)
    base = pd.DataFrame({
        "date": dates, "open": close, "high": close * 1.01, "low": close * 0.99,
        "close": close, "volume": 1e6, "amount": 1e7, "pct_chg": 0.0, "turnover": 0.1,
    })
    # 完全一致 -> 通过
    res = compare_stock("600000", base, base.copy())
    assert res["status"] == "ok"
    v = quality_verdict(pd.DataFrame([res]))
    assert v["passed"] is True

    # 成交量单位差 100 倍 -> 不通过
    bad = base.copy()
    bad["volume"] = bad["volume"] / 100.0
    res2 = compare_stock("600000", base, bad)
    v2 = quality_verdict(pd.DataFrame([res2]))
    assert v2["passed"] is False
    assert v2["volume_ratio_ok"] is False


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    passed = 0
    for t in tests:
        t()
        passed += 1
        print(f"[PASS] {t.__name__}")
    print(f"\n{passed}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
