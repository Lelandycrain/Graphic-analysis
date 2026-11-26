"""新增因子与报表集成测试：筹码、风格、财务质量、因子方向体检、板块阶段表、日报渲染。

用法: py tests/test_factors_extra.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.chips import (  # noqa: E402
    avg_cost_gap,
    chips_snapshot,
    profit_ratio,
    trapped_ratio,
    trapped_ratio_series,
)
from src.factors.fundamental import (  # noqa: E402
    fundamental_metrics,
    parse_financials,
    quality_gate,
    to_pct,
)
from src.factors.style import (  # noqa: E402
    fetch_style_snapshot,
    style_ratio,
    style_snapshot,
    style_switch_hint,
)
from src.output.signal_report import DailySignalGenerator  # noqa: E402
from src.research.factor_sign import (  # noqa: E402
    action_of,
    direction_of,
    monotonic_score,
    sign_study,
    summarize_by_factor,
)
from src.strategy.sector_stage import sector_stage_table  # noqa: E402


def _bars(closes, volumes=None):
    closes = np.asarray(closes, dtype=float)
    n = len(closes)
    vols = np.full(n, 1e6) if volumes is None else np.asarray(volumes, dtype=float)
    opens = np.concatenate([[closes[0]], closes[:-1]])
    return pd.DataFrame({
        "date": pd.bdate_range("2024-01-01", periods=n),
        "open": opens, "high": np.maximum(opens, closes) * 1.001,
        "low": np.minimum(opens, closes) * 0.999, "close": closes,
        "volume": vols, "amount": closes * vols,
        "pct_chg": pd.Series(closes).pct_change().fillna(0).values * 100.0,
        "turnover": np.full(n, 0.05),
    })


# ---------------- 筹码 ----------------
def test_chips_trapped_ratio():
    # 前 30 天 12 元、后 30 天 10 元；当前 10 元 -> 上方筹码约占一半
    df = _bars([12.0] * 30 + [10.0] * 30)
    t = trapped_ratio(df, window=60)
    assert t is not None and 0.45 <= t <= 0.55
    assert abs(profit_ratio(df, window=60) - (1 - t)) < 1e-9
    up = _bars(np.linspace(8.0, 10.0, 60))       # 成交都在下方 -> 几乎无套牢
    assert trapped_ratio(up, window=60) < 0.05
    down = _bars(np.linspace(12.0, 10.0, 60))    # 成交都在上方 -> 几乎全套牢
    assert trapped_ratio(down, window=60) > 0.9
    assert len(trapped_ratio_series(df, window=60)) == 60


def test_chips_snapshot_and_cost_gap():
    df = _bars(np.linspace(8.0, 10.0, 60))
    snap = chips_snapshot(df, window=60)
    assert snap["window"] == 60 and snap["profit_ratio"] > 0.9
    gap = avg_cost_gap(df, window=60)
    assert gap is not None and gap > 0


# ---------------- 风格 ----------------
def test_style_ratio_and_snapshot():
    small = _bars(np.linspace(1000, 1200, 40))
    large = _bars(np.linspace(4000, 4100, 40))
    r = style_ratio(small, large, window=20)
    assert r is not None and r > 0
    snap = style_snapshot(small, large, windows=(5, 20))
    assert snap["available"] is True and snap["regime"] == "small_cap"
    assert "小盘" in style_switch_hint(snap)
    snap2 = style_snapshot(large, small, windows=(5, 20))
    assert snap2["regime"] == "large_cap" and "大盘" in style_switch_hint(snap2)
    assert style_snapshot(_bars([1.0]), _bars([1.0]))["regime"] == "unknown"
    assert style_switch_hint({"regime": "neutral"}).startswith("风格均衡")
    assert fetch_style_snapshot(object(), date_str="20240101")["available"] is False


# ---------------- 财务 ----------------
def _fin_frame(roe="18", cash="120", debt="45", rev_g="20", prof_g="25"):
    return pd.DataFrame([
        {
            "日期": f"{y}-12-31",
            "净资产收益率(%)": f"{roe}",
            "销售毛利率(%)": "35.5",
            "资产负债率(%)": f"{debt}",
            "主营业务收入增长率(%)": f"{rev_g}",
            "净利润增长率(%)": f"{prof_g}",
            "经营现金净流量与净利润的比率(%)": f"{cash}",
        }
        for y in (2024, 2023, 2022)
    ])


def test_to_pct_and_parse():
    assert abs(to_pct("15.2%") - 0.152) < 1e-9
    assert abs(to_pct("15.2") - 0.152) < 1e-9
    assert to_pct("--") is None and to_pct(None) is None
    f = parse_financials(_fin_frame())
    assert len(f) == 3 and abs(f["roe"].iloc[0] - 0.18) < 1e-9
    # 现金流/净利润：百分数列 120 -> 1.2 倍
    assert abs(f["cash_to_profit"].iloc[0] - 1.2) < 1e-9
    assert parse_financials(pd.DataFrame()).empty


def test_fundamental_quality_gate():
    good = fundamental_metrics(_fin_frame())
    assert good["available"] is True and abs(good["roe_avg"] - 0.18) < 1e-9
    gate = quality_gate(good)
    assert gate["passed"] is True and gate["score"] >= 90

    weak = fundamental_metrics(_fin_frame(roe="8", cash="40", debt="75", rev_g="5", prof_g="3"))
    gate2 = quality_gate(weak)
    assert gate2["passed"] is False
    assert any("ROE" in r for r in gate2["reasons"])
    assert quality_gate({"available": False})["passed"] is False


# ---------------- 因子方向 ----------------
def _panel(sign: float = 1.0, n_dates: int = 40, n_codes: int = 30) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    rows = []
    for d in pd.bdate_range("2024-01-01", periods=n_dates):
        f = rng.normal(0, 1, n_codes)
        rows.append(pd.DataFrame({
            "date": d, "code": [f"C{i:02d}" for i in range(n_codes)],
            "f": f, "fwd_1d": sign * 0.01 * f + rng.normal(0, 0.0005, n_codes),
        }))
    return pd.concat(rows, ignore_index=True)


def test_direction_rules():
    assert direction_of(0.10, 5.0, 1.0).startswith("正向")
    assert direction_of(-0.10, -5.0, -1.0).startswith("反向")
    assert direction_of(0.10, 5.0, -1.0).startswith("方向不稳")
    assert direction_of(0.005, 0.5, 0.1).startswith("无效")
    assert action_of("反向（均值回复/弱者反弹）").startswith("反向使用")
    assert action_of("无效（噪音）").startswith("剔除")


def test_sign_study_positive_and_negative():
    study = sign_study(_panel(sign=1.0), factors=["f"], horizons=(1,), min_n=10)
    assert len(study) == 1
    row = study.iloc[0]
    assert row["direction"].startswith("正向") and row["mean_ic"] > 0.1

    study_neg = sign_study(_panel(sign=-1.0), factors=["f"], horizons=(1,), min_n=10)
    assert study_neg.iloc[0]["direction"].startswith("反向")

    summary = summarize_by_factor(
        pd.concat([study.assign(horizon=1), study.assign(horizon=3)], ignore_index=True)
    )
    assert bool(summary.iloc[0]["consistent"]) is True


def test_monotonic_score():
    layer = pd.DataFrame({"quantile": [1, 2, 3], "mean_excess": [-0.01, 0.0, 0.01]})
    assert monotonic_score(layer) > 0.9
    flat = pd.DataFrame({"quantile": [1, 2], "mean_excess": [0.0, 0.0]})
    assert monotonic_score(flat) == 0.0


# ---------------- 板块阶段表 ----------------
def _zt_pool():
    energy = ["300750", "300751", "300752", "300753", "300754"]
    return pd.DataFrame({
        "代码": ["600000", "600001"] + energy + ["000001"],
        "名称": ["A", "B"] + [f"E{i}" for i in range(5)] + ["F"],
        "连板数": [3, 1] + [4, 2, 1, 1, 1] + [1],
        "封板资金": [1e8] * 8,
        "首次封板时间": ["092500"] * 8,
        "炸板次数": [0] * 8,
        "所属行业": ["银行", "银行"] + ["新能源"] * 5 + ["煤炭"],
        "涨跌幅": [10.0, 10.0] + [20.0] * 5 + [10.0],
    })


def test_sector_stage_table():
    table = sector_stage_table(_zt_pool())
    assert not table.empty
    assert {"sector", "stage", "cap", "stage_name"} <= set(table.columns)
    energy = table[table["sector"] == "新能源"].iloc[0]
    assert energy["limit_up_count"] == 5 and energy["board_max"] == 4
    assert energy["stage"] == "PL2" and energy["cap"] == 0.70
    coal = table[table["sector"] == "煤炭"].iloc[0]
    assert coal["stage"] == "PL1"
    assert sector_stage_table(pd.DataFrame()).empty


# ---------------- 日报渲染 ----------------
def test_report_renders_pattern_and_sectors():
    report = {
        "date": "20240101",
        "cycle": "fermentation",
        "cycle_label": "发酵",
        "advice": "加仓主线",
        "sentiment": {"zt_count": 50, "dt_count": 5, "zhaban_rate": 0.2,
                      "max_board": 4, "prev_zt_premium": 0.03},
        "market_pattern": {"pattern": "P1", "name": "放量上涨", "confirmed": True, "action": "进攻"},
        "sector_stage": pd.DataFrame([{
            "sector": "新能源", "stage": "PL2", "stage_name": "主线主升",
            "limit_up_count": 5, "board_max": 4, "cap": 0.7,
        }]),
    }
    text = DailySignalGenerator.format_report(report)
    assert "大盘形态" in text and "P1" in text
    assert "板块阶段" in text and "新能源" in text and "70%" in text


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()

