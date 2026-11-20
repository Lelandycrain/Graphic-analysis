"""M1 全球流动性与风险偏好：特征、打分、四档开关、仓位乘数、证伪检验。

用法: py tests/test_macro.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.macro import (  # noqa: E402
    REGIME_MODES,
    apply_macro_cap,
    format_macro_line,
    macro_features,
    macro_playbook,
    macro_score,
    macro_snapshot,
    regime_stats,
)


def _panel(dxy_trend=0.0, bp=0.0, cny_trend=0.0, qvix_level=15.0, qvix_jump=0.0, n=40):
    """构造 M1 面板：dxy 每日按 (1+dxy_trend) 复利；us10y 从 4.0 每日 +bp/100；cny 每日按 (1+cny_trend)。"""
    dates = pd.bdate_range("2026-01-01", periods=n)
    dxy = 100.0 * np.cumprod(np.full(n, 1 + dxy_trend))
    us10y = 4.0 + np.arange(n) * (bp / 100.0)
    cny = 7.0 * np.cumprod(np.full(n, 1 + cny_trend))
    qvix = np.full(n, qvix_level, dtype=float)
    if qvix_jump:
        qvix[-1] = qvix_level + qvix_jump
    return pd.DataFrame({"dxy": dxy, "us10y": us10y, "cny": cny, "qvix_50": qvix}, index=dates)


def test_features_basic():
    f = macro_features(_panel(n=40))
    assert f["as_of"] is not None
    assert abs(f["dxy_chg_20d"]) < 1e-9           # 不变 = 0
    assert abs(f["us10y_bp_20d"]) < 1e-6
    assert abs(f["qvix_level"] - 15.0) < 1e-9
    # 空面板不报错
    empty = macro_features(pd.DataFrame())
    assert empty["dxy_chg_20d"] is None and empty["qvix_level"] is None


def test_risk_on_regime():
    s = macro_score(macro_features(_panel(n=40, dxy_trend=-0.002, bp=-1.5,
                                          cny_trend=-0.001, qvix_level=12.0)))
    assert s["regime"] == "risk_on"
    assert s["points"] == 0
    assert s["cap_mult"] == 1.0
    assert s["score"] is not None and s["score"] > 80


def test_caution_from_mild_tightening():
    # 美元 20 日约 +2%（2 分）+ QVIX 22（1 分）= 3 分 -> caution
    s = macro_score(macro_features(_panel(n=40, dxy_trend=0.001, qvix_level=22.0)))
    assert s["points"] == 3
    assert s["regime"] == "caution"
    # 实测（p=0.59）不支持该档缩减仓位 -> 乘数 1.0
    assert s["cap_mult"] == 1.0


def test_neutral_from_single_half_threshold():
    # 只有美元 20 日 +1%（阈值一半，1 分）-> neutral
    s = macro_score(macro_features(_panel(n=40, dxy_trend=0.0005)))
    assert s["points"] == 1
    assert s["regime"] == "neutral"
    assert s["cap_mult"] == 1.0


def test_risk_off_by_override():
    # QVIX 40 单独就足以 risk_off
    s1 = macro_score(macro_features(_panel(n=40, qvix_level=40.0)))
    assert s1["regime"] == "risk_off" and s1["cap_mult"] == 0.2
    assert any("QVIX" in x for x in s1["overrides"])

    # 人民币 20 日贬值 3%
    s2 = macro_score(macro_features(_panel(n=40, cny_trend=0.0015)))
    assert s2["regime"] == "risk_off"
    assert any("人民币" in x for x in s2["overrides"])

    # 美债 20 日 +60bp
    s3 = macro_score(macro_features(_panel(n=40, bp=3.0)))
    assert s3["regime"] == "risk_off"
    assert any("美债" in x for x in s3["overrides"])


def test_qvix_jump_downgrades():
    # 各项都在中性区，但 QVIX 5 日跳升 8 -> 不允许 risk_on
    s = macro_score(macro_features(_panel(n=40, qvix_level=15.0, qvix_jump=8.0)))
    assert s["regime"] in ("neutral", "caution", "risk_off")
    assert s["points"] <= 2


def test_missing_columns_renormalize():
    panel = _panel(n=40)[["us10y", "qvix_50"]]      # 缺 dxy / cny
    s = macro_score(macro_features(panel))
    assert s["score"] is not None
    assert any("DXY" in r for r in s["reasons"])


def test_all_missing_returns_unknown():
    s = macro_score(macro_features(pd.DataFrame()))
    assert s["regime"] == "unknown" and s["cap_mult"] == 1.0


def test_snapshot_and_cap():
    snap = macro_snapshot(panel=_panel(n=40, qvix_level=40.0))
    assert snap["regime"] == "risk_off"
    assert snap["modes"]["打板"] is False and snap["modes"]["低吸"] is True
    assert "禁止打板" in snap["text"]
    assert abs(apply_macro_cap(0.8, snap) - 0.16) < 1e-9
    assert apply_macro_cap(0.8, None) == 0.8


def test_playbook():
    pb = macro_playbook("caution")
    assert pb["cap_mult"] == 1.0                 # 实测不显著 -> 不缩减
    assert pb["modes"]["打板"] is True
    assert "隔夜" in pb["overnight"]
    pb_off = macro_playbook("risk_off")
    assert pb_off["cap_mult"] == 0.2
    assert pb_off["modes"]["打板"] is False and pb_off["modes"]["低吸"] is True
    assert "禁止隔夜" in pb_off["overnight"]
    assert macro_playbook("unknown")["regime"] == "neutral"


def test_regime_stats_falsification():
    dates = pd.bdate_range("2026-01-01", periods=20)
    ret = pd.Series(np.where(np.arange(20) < 10, -0.01, 0.01), index=dates)
    regime = pd.Series(["risk_off"] * 10 + ["risk_on"] * 10, index=dates)
    stats = regime_stats(ret, regime)
    assert list(stats.columns) == ["regime", "n_days", "mean_ret", "win_rate", "std"]
    # risk_off 段均值应为负、risk_on 段为正（M1 有效的理想情形）
    assert stats.set_index("regime").loc["risk_off", "mean_ret"] < 0
    assert stats.set_index("regime").loc["risk_on", "mean_ret"] > 0
    assert regime_stats(pd.Series(dtype=float), regime).empty


def test_format_line():
    line = format_macro_line({"regime": "caution", "score": 42.0, "cap_mult": 0.7,
                              "dxy_chg_20d": 0.021, "us10y_bp_20d": 32.0,
                              "cny_chg_20d": 0.016, "qvix_level": 26.5})
    assert "caution" in line and "0.7" in line and "32.0" in line and "26.5" in line


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
