"""I6 增量资金测试：滚动分位、四档、份额/发行特征（**不联网**）。

用法: py tests/test_capital_flow.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.capital_flow import (  # noqa: E402
    BROAD_ETF,
    LEVELS,
    PLAYBOOK,
    data_status,
    etf_broad_features,
    flow_features,
    flow_regime,
    format_flow_line,
    fund_issuance_features,
    northbound_flow,
)

_CFG = {"capital_flow": {"etf_in": 0.02, "etf_out": -0.02,
                         "fund_pct_high": 0.70, "fund_pct_low": 0.30}}


def test_northbound_flow_no_lookahead():
    """20 日累计与分位只用当期及以前的数据（截断后同一位置不变）。"""
    idx = pd.bdate_range("2015-01-05", periods=320)
    rng = np.random.default_rng(7)
    net = pd.Series(rng.normal(0, 30, len(idx)), index=idx)
    panel = pd.DataFrame({"net_buy": net})
    full = northbound_flow(panel, window=20, pct_window=250)
    cut = northbound_flow(panel.iloc[:300], window=20, pct_window=250)
    assert abs(full["cum"].iloc[299] - cut["cum"].iloc[299]) < 1e-9
    # 手工核对最后一个 cum = 最近 20 个 net 之和
    manual = net.iloc[300:320].sum()
    assert abs(full["cum"].iloc[-1] - manual) < 1e-9
    assert full["pct"].dropna().between(0, 1).all()


def test_flow_regime_four_levels():
    # ETF 一票流入 + 新发一票流入 -> inflow
    r = flow_regime({"etf_chg": 0.05, "issue_pct": 0.85}, config=_CFG)
    assert r["level"] == "inflow" and r["cap_mult"] == 1.0
    # 双双流出 -> outflow
    r = flow_regime({"etf_chg": -0.05, "issue_pct": 0.10}, config=_CFG)
    assert r["level"] == "outflow"
    assert r["relay"] is False and r["overnight"] is False
    # 一正一负 -> neutral（票数相抵）
    r = flow_regime({"etf_chg": 0.05, "issue_pct": 0.10}, config=_CFG)
    assert r["level"] == "neutral"
    # 都在中性带 -> neutral
    r = flow_regime({"etf_chg": 0.005, "issue_pct": 0.50}, config=_CFG)
    assert r["level"] == "neutral"
    # 全缺 -> unknown 且不得因缺数据而加仓
    r = flow_regime({}, config=_CFG)
    assert r["level"] == "unknown"
    assert r["live_available"] is False
    assert r["overnight"] is False and r["relay"] is False
    # 只有 ETF 也能出档
    r = flow_regime({"etf_chg": 0.03}, config=_CFG)
    assert r["level"] == "inflow" and r["live_available"] is True


def test_cap_mult_always_one():
    """I6 不产生仓位乘数（样本仅 2~4 年，不构成砍仓位证据）。"""
    for lv in LEVELS:
        assert PLAYBOOK[lv].get("cap_mult", 1.0) == 1.0
    for etf, fund in ((0.1, 0.9), (-0.1, 0.1), (0.0, 0.5)):
        r = flow_regime({"etf_chg": etf, "issue_pct": fund}, config=_CFG)
        assert r["cap_mult"] == 1.0


def test_fund_issuance_features():
    idx = pd.date_range("2022-10-31", periods=40, freq="ME")
    issue = pd.Series(np.linspace(100, 400, 40), index=idx)
    ff = fund_issuance_features(issue, window=3, pct_window=36)
    assert set(["issue_yi", "cum", "pct"]) <= set(ff.columns)
    # 3 月滚动合计（样本单调上升 -> 末值 > 单月值）
    assert ff["cum"].iloc[-1] > ff["issue_yi"].iloc[-1]
    assert abs(ff["cum"].iloc[-1] - issue.iloc[-3:].sum()) < 1e-9
    # 单调上升 -> 分位应为 1.0
    assert ff["pct"].dropna().iloc[-1] > 0.95


def test_etf_broad_features():
    idx = pd.date_range("2024-05-31", periods=24, freq="ME")
    share = pd.DataFrame({c: np.linspace(1e9, 2e9, 24) for c in BROAD_ETF}, index=idx)
    ef = etf_broad_features(share)
    assert set(["share", "chg_1m"]) <= set(ef.columns)
    # 合计 = 4 只之和
    assert abs(ef["share"].iloc[0] - share.iloc[0].sum()) < 1e-6
    assert ef["chg_1m"].iloc[-1] > 0
    # 份额下降 -> 负增速（保持时间递增，否则会被间隔闸门判为无效）
    down = pd.DataFrame({c: np.linspace(2e9, 1e9, 24) for c in BROAD_ETF}, index=idx)
    ef2 = etf_broad_features(down)
    assert ef2["chg_1m"].iloc[-1] < 0


def test_flow_features_and_line():
    idx = pd.bdate_range("2024-01-02", periods=260)
    north = pd.DataFrame({"net_buy": np.full(len(idx), 10.0)}, index=idx)
    m_idx = pd.date_range("2023-01-31", periods=24, freq="ME")
    issue = pd.Series(np.linspace(100, 300, 24), index=m_idx)
    e_idx = pd.date_range("2023-01-31", periods=24, freq="ME")
    etf_share = pd.DataFrame({c: np.linspace(1e9, 1.5e9, 24) for c in BROAD_ETF}, index=e_idx)

    f = flow_features(north, issue, etf_share)
    assert f["north_cum"] is not None
    assert abs(f["north_cum"] - 200.0) < 1e-6      # 20 日 × 10 亿
    assert f["issue_cum"] is not None and f["etf_chg"] is not None
    r = flow_regime(f, config=_CFG)
    assert r["level"] in LEVELS
    line = format_flow_line(r)
    assert "I6:" in line
    # 空字段不得崩溃
    assert "I6:" in format_flow_line({"level": "unknown"})
    assert format_flow_line({}) == "I6: 数据缺失"


def test_etf_stale_is_dropped():
    """ETF 采样点过期（>stale_days）时不得参与投票，否则会用一年前的数据做今天的决策。"""
    idx = pd.bdate_range("2026-01-05", periods=60)
    north = pd.DataFrame({"net_buy": np.full(len(idx), 5.0)}, index=idx)
    m_idx = pd.date_range("2025-01-31", periods=24, freq="ME")     # 新发：到 2026-12
    issue = pd.Series(np.linspace(100, 400, 24), index=m_idx)
    e_idx = pd.date_range("2023-01-31", periods=24, freq="ME")     # ETF：只到 2024-12（过期）
    etf_share = pd.DataFrame({c: np.linspace(1e9, 2e9, 24) for c in BROAD_ETF}, index=e_idx)

    f = flow_features(north, issue, etf_share)
    assert f["etf_stale"] is True
    r = flow_regime(f, config=_CFG)
    assert any("不计票" in x for x in r["reasons"])
    # 只剩新发一票：发行分位高 -> inflow；若 ETF 仍计票则会被"流入"叠加掩盖问题
    assert r["score"] is not None and r["level"] in LEVELS


def test_etf_gap_guard():
    """采样间隔过大（>45 天）不得当成"月度增速"。"""
    idx = pd.to_datetime(["2024-07-31", "2024-08-30", "2026-10-30", "2026-11-20"])
    share = pd.DataFrame({c: [1e9, 1.1e9, 1.5e9, 1.6e9] for c in BROAD_ETF}, index=idx)
    ef = etf_broad_features(share)
    assert not pd.isna(ef["chg_1m"].iloc[1])          # 2024-08: 间隔 30 天 -> 有值
    assert pd.isna(ef["chg_1m"].iloc[2])              # 2026-10: 间隔 ~2 年 -> 必须为空
    assert not pd.isna(ef["chg_1m"].iloc[3])          # 2026-11: 间隔 21 天 -> 有值


def test_data_status_honest():
    """北向必须显式标注不可实盘使用；两融必须标为归 I3。"""
    st = data_status()
    assert st["northbound"]["live"] is False
    assert "2024-08" in st["northbound"]["history"] or "2024-08" in st["northbound"]["note"]
    assert "假零" in st["northbound"]["note"]
    assert "I3" in st["margin"]["note"]


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
