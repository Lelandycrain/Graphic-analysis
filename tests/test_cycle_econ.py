"""M4 经济与盈利周期测试：公布滞后（防未来函数）、四象限、序列、日历。

用法: py tests/test_cycle_econ.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.cycle_econ import (  # noqa: E402
    _month_end,
    _quarter_end,
    _to_index,
    econ_features,
    econ_regime,
    econ_regime_series,
    econ_snapshot,
    format_econ_line,
    release_calendar,
)


def _panel(pmi=50.0, pmi_trend=0.0, ppi=0.0, ind=5.0, gdp=4.5, n=8):
    """构造月频面板。pmi = **最新一期**水平，pmi_trend = 每月的线性变化。"""
    dates = pd.date_range("2026-01-31", periods=n, freq="ME")
    vals = [pmi + pmi_trend * (i - (n - 1)) for i in range(n)]
    return pd.DataFrame({"pmi": vals, "ppi_yoy": ppi, "ind_yoy": ind, "gdp_yoy": gdp},
                        index=dates)


def test_period_parsing():
    assert _month_end("2026年10月份") == pd.Timestamp("2026-10-31")
    assert _month_end("202602") == pd.Timestamp("2026-02-28")
    assert _month_end("abc") is None
    assert _quarter_end("2026年第1季度") == pd.Timestamp("2026-03-31")
    assert _quarter_end("2026年第1-3季度") == pd.Timestamp("2026-09-30")
    assert _quarter_end("2026年第1-4季度") == pd.Timestamp("2026-12-31")
    assert _quarter_end("2026Q2") == pd.Timestamp("2026-06-30")


def test_release_lag_no_lookahead():
    """统计月 10 月的 PPI，必须等到 11-12 才能用（lag=12 天）。"""
    df = pd.DataFrame({"月份": ["2026年10月份"], "当月同比增长": [5.7]})
    s = _to_index(df, "月份", "month", lag_days=12)
    assert len(s) == 1
    assert s.index[0] == pd.Timestamp("2026-10-31") + pd.Timedelta(days=12)
    # 未加 lag 的口径是 10-31（那天还不知道 10 月 PPI）
    s0 = _to_index(df, "月份", "month", lag_days=0)
    assert s0.index[0] == pd.Timestamp("2026-10-31")


def test_features_and_quadrants():
    # 1) PMI ≥ 50 且上行 -> expansion
    f = econ_features(_panel(pmi=50.5, pmi_trend=0.3))
    r = econ_regime(f)
    assert f["pmi"] == 50.5
    assert r["regime"] == "expansion" and "顺周期" in r["style"]
    assert r["cap_mult"] == 1.0 and r["max_hold_days"] is None   # 不改仓位
    assert r["hold_hint"] == 3                                   # 扩张：中性 3 日

    # 2) PMI ≥ 50 但下行 -> slowdown
    r2 = econ_regime(econ_features(_panel(pmi=52.0, pmi_trend=-0.3)))
    assert r2["regime"] == "slowdown"

    # 3) PMI < 50 且上行 -> recovery
    r3 = econ_regime(econ_features(_panel(pmi=48.0, pmi_trend=0.3)))
    assert r3["regime"] == "recovery"
    assert r3["hold_hint"] == 5                       # 复苏：持有期提示放宽到 5 日

    # 4) PMI < 50 且下行 -> contraction
    r4 = econ_regime(econ_features(_panel(pmi=49.5, pmi_trend=-0.3)))
    assert r4["regime"] == "contraction" and "防御" in r4["style"]

    # 缺数据
    assert econ_regime({})["regime"] == "unknown"


def test_regime_series_and_snapshot():
    p = _panel(pmi=49.5, pmi_trend=-0.3)
    s = econ_regime_series(p)
    assert len(s) > len(p)                       # 已铺到工作日
    assert s.index.is_monotonic_increasing
    assert s.iloc[-1] == "contraction"
    snap = econ_snapshot(panel=p)
    assert snap["regime"] == "contraction" and snap["cap_mult"] == 1.0
    line = format_econ_line(snap)
    assert "M4" in line and "PMI" in line and "PPI" in line


def test_regime_fill_no_lookahead():
    """公布日之前的交易日，必须仍是**上一期**的 regime（不能提前知道新数据）。"""
    dates = pd.to_datetime(["2026-03-31", "2026-04-30", "2026-06-30"])
    p = pd.DataFrame({"pmi": [52.0, 52.0, 47.0]}, index=dates)
    s = econ_regime_series(p, config={"econ": {"trend_window": 1, "pmi_mid": 50.0}})
    # 6-30 才公布 47（收缩）：之前（含 6 月整月）都应还是上一期的 52
    assert s.loc[pd.Timestamp("2026-05-29")] in ("expansion", "slowdown")
    assert s.loc[pd.Timestamp("2026-06-29")] in ("expansion", "slowdown")
    assert s.loc[pd.Timestamp("2026-06-30")] == "contraction"   # 公布当日才切换


def test_release_calendar():
    rows = release_calendar(2026)
    assert len(rows) == 36                        # 12 个月 × 3 类
    assert all({"date", "type", "note"} <= set(r) for r in rows)
    dates = [r["date"] for r in rows]
    assert dates == sorted(dates)
    # PMI 在次月 1 日左右；PPI 在次月 12 天左右
    pmi_rows = [r for r in rows if r["type"] == "PMI"]
    assert pmi_rows[0]["date"].endswith("-02-01")


def test_report_wiring():
    """回归：日报 format_report 必须能渲染 M4 行（曾因函数在 generate() 内局部导入而 NameError）。"""
    from src.output.signal_report import DailySignalGenerator

    econ = econ_snapshot(panel=_panel(pmi=49.5, pmi_trend=-0.3, ppi=5.7, ind=4.8, gdp=4.6))
    txt = DailySignalGenerator.format_report({
        "date": "2026-11-21",
        "sentiment": {"zt_count": 40, "dt_count": 3, "zhaban_rate": 0.25,
                      "max_board": 4, "prev_zt_premium": 0.012},
        "cycle": "fenzhi", "cycle_label": "分歧", "advice": "低吸", "modes": {},
        "econ": econ,
    })
    assert "M4:" in txt and "contraction" in txt and "持有期提示" in txt


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
