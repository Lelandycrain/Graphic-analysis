"""C1 盈利质量/护城河测试（**不联网**）。

用法: py tests/test_quality.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.fundamental import (  # noqa: E402
    blowup_window,
    forecast_type_group,
    format_quality_line,
    moat_metrics,
    moat_score,
    parse_forecasts,
)


def _fin(roe, gm, cash, dates=None):
    n = len(roe)
    dates = dates or pd.date_range("2022-03-31", periods=n, freq="QE")
    return pd.DataFrame({
        "日期": dates,
        "净资产收益率(%)": [x * 100 for x in roe],
        "销售毛利率(%)": [x * 100 for x in gm],
        "经营现金净流量与净利润的比率(%)": [x * 100 for x in cash],
    })


def test_forecast_type_group():
    assert forecast_type_group("预增") == "good"
    assert forecast_type_group("略增") == "good"
    assert forecast_type_group("扭亏") == "good"
    assert forecast_type_group("续盈") == "good"
    assert forecast_type_group("预减") == "bad"
    assert forecast_type_group("首亏") == "bad"
    assert forecast_type_group("增亏") == "bad"
    assert forecast_type_group("续亏") == "bad"
    assert forecast_type_group("略减") == "bad"
    assert forecast_type_group("不确定") == "neutral"
    assert forecast_type_group(None) == "unknown"
    # 兜底：未在枚举里但含"亏/减"
    assert forecast_type_group("减亏") == "bad"


def test_parse_forecasts_dedup_pref():
    raw = pd.DataFrame({
        "股票代码": [1, 1, 600519],
        "股票简称": ["甲", "甲", "贵州茅台"],
        "公告日期": ["2026-01-20", "2026-01-20", "2026-01-21"],
        "预告类型": ["预增", "预增", "略增"],
        "预测指标": ["扣除非经常性损益后的净利润", "归属于上市公司股东的净利润",
                    "归属于上市公司股东的净利润"],
        "业绩变动幅度": [50.0, 52.0, 8.0],
    })
    d = parse_forecasts(raw)
    assert len(d) == 2                              # 同一(股票,公告日)只保留一条
    row = d[d["code"] == "000001"].iloc[0]
    assert abs(row["chg_pct"] - 52.0) < 1e-9        # 优先"归属于上市公司股东"
    assert row["group"] == "good"
    assert d[d["code"] == "600519"].iloc[0]["group"] == "good"
    assert set(d.columns) == {"code", "name", "date", "ftype", "group", "chg_pct"}
    assert parse_forecasts(None).empty
    assert parse_forecasts(pd.DataFrame({"x": [1]})).empty


def test_moat_metrics_cv_not_std():
    """稳定性必须是变异系数：同样 std=3%，均值 25% 与 5% 不能判成一样稳。"""
    hi = _fin([0.22, 0.25, 0.28], [0.5, 0.5, 0.5], [1.1, 1.2, 1.3])
    lo = _fin([0.02, 0.05, 0.08], [0.5, 0.5, 0.5], [1.1, 1.2, 1.3])
    mh, ml = moat_metrics(hi), moat_metrics(lo)
    assert mh["available"] and ml["available"]
    assert mh["roe_cv"] is not None and ml["roe_cv"] is not None
    # 两者 std 相同（0.03），但 CV 相差 5 倍
    assert ml["roe_cv"] > mh["roe_cv"] * 3
    assert abs(mh["roe_mean"] - 0.25) < 1e-6


def test_moat_score_levels():
    a = moat_score(moat_metrics(_fin([0.25] * 8, [0.6] * 8, [1.3] * 8)))
    assert a["level"] == "A" and a["hold_as_core"] is True
    assert a["cap_mult"] == 1.0                       # 永不改总仓位

    d = moat_score(moat_metrics(_fin([0.03] * 8, [0.10] * 8, [0.2] * 8)))
    assert d["level"] == "D"
    assert d["hold_as_core"] is False                 # D 档禁止做底仓
    assert d["overnight_ok"] is False

    unk = moat_score(None)
    assert unk["level"] == "unknown" and unk["hold_as_core"] is False
    assert unk["cap_mult"] == 1.0


def test_moat_no_lookahead():
    """只用最近 periods 期：把更早的糟糕数据加进去，结果不应改变。"""
    good = [0.22, 0.24, 0.26, 0.25]
    bad_old = [0.02, 0.02, 0.02, 0.02]
    f_new = _fin(good, [0.5] * 4, [1.2] * 4)
    f_all = _fin(bad_old + good, [0.5] * 8, [1.2] * 8)
    m_new = moat_metrics(f_new, periods=4)
    m_all = moat_metrics(f_all, periods=4)
    assert abs(m_new["roe_mean"] - m_all["roe_mean"]) < 1e-9
    assert abs(m_new["roe_cv"] - m_all["roe_cv"]) < 1e-9


def test_blowup_window():
    bad = blowup_window("bad")
    assert bad["block_overnight"] is True and bad["block_relay"] is True
    near = blowup_window("unknown", days_to_deadline=3)
    assert near["block_overnight"] is True and near["block_relay"] is False
    far = blowup_window("unknown", days_to_deadline=30)
    assert far["block_overnight"] is False
    good = blowup_window("good")
    assert good["block_overnight"] is False
    # 没有任何信息时不应凭空限制
    assert blowup_window(None)["block_overnight"] is False


def test_format_quality_line():
    r = moat_score(moat_metrics(_fin([0.25] * 8, [0.6] * 8, [1.3] * 8)))
    line = format_quality_line(r)
    assert line.startswith("C1: A") and "ROE" in line
    assert "unknown" in format_quality_line(moat_score(None))
    assert format_quality_line({}) == "C1: 数据缺失"


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
