"""偏离值口径（逐日累加 vs 区间相减）、四级预警、3 日异动与次日跌停风险分测试。

用法: py tests/test_risk_deviation.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.risk_filter import (  # noqa: E402
    abnormal_3d_threshold,
    check_severe_deviation,
    classify_deviation_level,
    compute_daily_deviation,
    compute_window_deviation,
    next_day_limit_down_score,
)


def _bars(closes, start="2024-01-01"):
    closes = np.asarray(closes, dtype=float)
    n = len(closes)
    return pd.DataFrame({
        "date": pd.bdate_range(start, periods=n),
        "open": closes, "high": closes * 1.005, "low": closes * 0.995,
        "close": closes, "volume": np.full(n, 1e6), "amount": closes * 1e6,
        "pct_chg": pd.Series(closes).pct_change().fillna(0).values * 100.0,
        "turnover": np.full(n, 0.05),
    })


def _flat_index(n=40, level=3000.0):
    return _bars(np.full(n, level))


def _jump(n=20, k=10, rate=0.10, sign=1.0):
    """前 n-k 天横盘，最后 k 天每日按 (1+rate*sign) 变动。"""
    base = [10.0] * (n - k)
    tail = [10.0 * (1 + rate * sign) ** i for i in range(1, k + 1)]
    return _bars(np.array(base + tail))


def test_daily_sum_vs_interval():
    stock = _bars(10.0 * np.cumprod(np.full(20, 1.10)))
    index = _flat_index(40)
    daily = compute_window_deviation(stock, index, 10, method="daily")
    interval = compute_window_deviation(stock, index, 10, method="interval")
    assert daily is not None and interval is not None
    # 10 天每日 +10%：区间法 = 1.1^10 - 1 ≈ 159.4%（交易所口径）；逐日累加 = 100%（低估复利）
    assert abs(interval["deviation"] - (1.1 ** 10 - 1)) < 1e-9
    assert abs(daily["deviation"] - 1.0) < 1e-9
    assert interval["deviation"] - daily["deviation"] > 0.5
    # 默认口径必须是区间法（交易所公告口径，doc 12.3.1）
    assert compute_window_deviation(stock, index, 10)["method"] == "interval"
    assert interval["days"] == 10


def test_interval_contract_kept():
    stock = _jump(k=10)
    index = _flat_index(40)
    d = compute_window_deviation(stock, index, 10, method="interval")
    assert abs(d["deviation"] - (d["stock_ret"] - d["index_ret"])) < 1e-12


def test_deviation_levels():
    assert classify_deviation_level(1.00, None) == "RED"
    assert classify_deviation_level(0.85, None) == "ORANGE"
    assert classify_deviation_level(0.70, None) == "YELLOW"
    assert classify_deviation_level(0.50, None) == "GREEN"
    # 30 日口径参与（1.8 / 2.0 = 0.9 -> RED）
    assert classify_deviation_level(0.10, 1.80) == "RED"
    assert classify_deviation_level(None, None) == "GREEN"


def test_three_day_info_does_not_block():
    """3 日异动只提示不否决（doc 12.2.1）。"""
    closes = np.array([10.0] * 17 + [10.8, 11.664, 12.59712])
    stock = _bars(closes)
    index = _flat_index(40)
    r = check_severe_deviation("600000", stock, index)
    assert r["method"] == "interval"
    assert abs(r["dev3"] - (1.08 ** 3 - 1)) < 1e-9      # 区间口径 25.97%
    assert r["info_abnormal_3d"] is True
    assert r["block_open"] is False
    assert r["level"] in ("normal", "watch")
    # 创业板阈值 0.30 -> 同样的 24% 不构成异动
    assert abnormal_3d_threshold("300750") == 0.30
    assert abnormal_3d_threshold("600000") == 0.20
    # 2026 修订取消 ST 5% → ST 不再单列更低阈值
    assert abnormal_3d_threshold("600000", "*ST测试") == 0.20


def test_warning_levels_and_severe():
    index = _flat_index(40)
    # 创业板（3 日异动阈值 30%）：10 天 +6% -> 区间偏离 79.1% -> YELLOW，且无 3 次同向异动
    y = check_severe_deviation("300750", _jump(k=10, rate=0.06), index)
    assert y["deviation_level"] == "YELLOW"
    assert y["abn_up_count_10d"] == 0
    assert y["level"] == "watch" and y["block_open"] is False
    # 10 天 +6.5% -> 区间偏离 87.7% -> ORANGE：禁止开仓
    o = check_severe_deviation("300750", _jump(k=10, rate=0.065), index)
    assert o["deviation_level"] == "ORANGE"
    assert o["level"] == "warning" and o["block_open"] is True
    # 主板 10 天 +10% -> 区间偏离 159.4% -> 触发严重异动（累计偏离这条线）
    s = check_severe_deviation("600000", _jump(k=10), index)
    assert s["level"] == "severe" and s["triggered"] is True and s["block_open"] is True


def test_interval_handles_suspension_on_market_calendar():
    """停牌日按停牌前收盘填充、窗口按市场交易日（交易所处理，doc 12.3.1）。"""
    idx = _flat_index(40)                       # 40 个交易日，指数恒 3000
    dates = idx["date"].tolist()
    closes = [10.0] * 29 + [20.0] * 11          # 第 30 个交易日起翻倍
    d = pd.DataFrame({"date": dates, "close": closes}).drop(index=[34, 35, 36])
    r = compute_window_deviation(d, idx, 10, method="interval")
    assert r is not None and r["days"] == 10
    # 市场交易日口径：基期 = 倒数第 11 个交易日（已是 20 元）→ 个股 0%
    assert abs(r["stock_ret"]) < 1e-9
    assert abs(r["deviation"]) < 1e-9
    # 若按"个股自身交易日"对齐（旧逻辑），基期会落到 10 元 → 会算成 +100%（口径错误）
    daily_aligned = compute_window_deviation(d, idx, 10, method="daily")
    assert daily_aligned is None or abs(daily_aligned["deviation"]) > 0.5


def test_interval_trigger_without_daily_trigger():
    """北纬科技型：个股 +91%、指数 −9% → 区间偏离 +100.09%（触发），逐日累加仅 +77.55%（漏判）。"""
    # 10 天：个股每日 +6.7%（1.067^10 ≈ +91%），指数每日 −0.94%（0.9906^10 ≈ −9%）
    stock = _jump(k=10, rate=0.067)
    index = _bars(3000.0 * np.cumprod(np.full(20, 1 - 0.0094)))
    iv = compute_window_deviation(stock, index, 10, method="interval")
    dv = compute_window_deviation(stock, index, 10, method="daily")
    assert iv["deviation"] >= 1.0
    assert dv["deviation"] < 1.0
    assert check_severe_deviation("600000", stock, index)["triggered"] is True


def test_main_board_yellow_but_three_abnormals_is_severe():
    """主板 +7.5%×7：区间偏离 65.9%（YELLOW 区），且 10 日内已多次同向异动 → 升级严重异动（v6.18）。"""
    r = check_severe_deviation("600000", _jump(k=7, rate=0.075), _flat_index(40))
    assert r["deviation_level"] == "YELLOW"
    assert r["abn_up_count_10d"] >= 3 and r["abn_severe"] is True
    assert r["level"] == "severe" and r["block_open"] is True


def test_downside_severe():
    r = check_severe_deviation("600000", _jump(k=10, rate=0.07, sign=-1.0), _flat_index(40))
    assert r["dev10"] <= -0.50
    assert r["triggered"] is True and r["level"] == "severe"
    assert any("严重异常下跌" in x for x in r["reasons"])


def test_next_day_limit_down_score():
    assert next_day_limit_down_score(0.50, 1.00) == 0.0
    s1 = next_day_limit_down_score(0.90)
    assert abs(s1 - 0.40) < 1e-9
    s2 = next_day_limit_down_score(0.90, 1.80, severe_announcement=True)
    assert abs(s2 - 0.80) < 1e-9
    # 次日竞价属于未来数据，显式传入才计分
    s3 = next_day_limit_down_score(0.90, 1.80, severe_announcement=True, next_auction_gap=-0.05)
    assert s3 >= s2 and s3 <= 1.0


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()

