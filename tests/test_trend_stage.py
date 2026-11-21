"""I2 产业趋势阶段测试：五阶段判定、拥挤度、playbook（不联网）。

用法: py tests/test_trend_stage.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.trend_stage import (  # noqa: E402
    STAGES,
    STAGE_PLAYBOOK,
    attention_level,
    attention_ratio,
    format_trend_line,
    penetration_stage,
)

_CFG = {"trend": {"threshold_s1": 0.05, "threshold_s2": 0.20, "threshold_s3": 0.50,
                  "attention_hot": 2.5, "attention_cold": 0.5}}


def test_stage_boundaries():
    # 导入期 <5%
    assert penetration_stage(0.03, slope=0.002, config=_CFG)["stage"] == "N0"
    # 加速期 5%~20%（1->10 黄金段）
    r = penetration_stage(0.12, slope=0.01, config=_CFG)
    assert r["stage"] == "S1" and r["overnight"] is True and r["max_hold_days"] == 20
    # 渗透中 20%~50%
    assert penetration_stage(0.35, slope=0.005, config=_CFG)["stage"] == "S2"
    # 成熟期 >50%
    assert penetration_stage(0.67, slope=0.001, config=_CFG)["stage"] == "S3"
    # 退坡期：已 >20% 且斜率 <0
    assert penetration_stage(0.30, slope=-0.01, config=_CFG)["stage"] == "D"


def test_percent_input_normalized():
    """传 67.4（百分数）与 0.674 应等价。"""
    a = penetration_stage(67.4, config=_CFG)
    b = penetration_stage(0.674, config=_CFG)
    assert a["stage"] == b["stage"] == "S3"
    assert abs(a["level"] - b["level"]) < 1e-9


def test_unknown_when_missing():
    r = penetration_stage(None, config=_CFG)
    assert r["stage"] == "unknown"
    assert r["overnight"] is False          # 未知一律保守
    assert r["cap_mult"] == 1.0


def test_stage_playbook_constraints():
    # N0/D 必须禁隔夜（只有叙事，无业绩）
    assert STAGE_PLAYBOOK["N0"]["overnight"] is False
    assert STAGE_PLAYBOOK["D"]["overnight"] is False
    # S1 是最宽松的（可持股过夜、20 日）
    assert STAGE_PLAYBOOK["S1"]["overnight"] is True
    assert STAGE_PLAYBOOK["S1"]["max_hold_days"] == 20
    for st in STAGES:
        assert st in STAGE_PLAYBOOK
        assert STAGE_PLAYBOOK[st].get("cap_mult", 1.0) == 1.0 or "cap_mult" not in STAGE_PLAYBOOK[st]


def test_attention_ratio():
    idx = pd.bdate_range("2024-01-01", periods=300)
    amt = pd.Series(100.0, index=idx)
    amt.iloc[-1] = 300.0                    # 最后一天 3 倍量
    r = attention_ratio(amount=amt, window=250)
    assert abs(r.iloc[-1] - 3.0) < 0.05
    # 阈值经敏感性检验后为 2.5（2.0 处无效，见 docs §10.9）
    assert attention_level(3.0, config=_CFG)["level"] == "hot"
    assert attention_level(2.2, config=_CFG)["level"] == "normal"
    assert attention_level(0.3, config=_CFG)["level"] == "cold"
    assert attention_level(1.0, config=_CFG)["level"] == "normal"
    assert attention_level(None, config=_CFG)["level"] == "unknown"
    # cold 的提示不得给出方向（实测不稳健）
    assert "无稳定证据" in attention_level(0.3, config=_CFG)["hint"]


def test_format_line():
    r = penetration_stage(0.12, slope=0.01, config=_CFG)
    r["name"] = "新能源车"
    line = format_trend_line(r)
    assert "I2:" in line and "S1" in line and "隔夜 允许" in line


def test_manual_history_merge():
    """手工层 + 接口层合并：接口优先、月度插值、来源标注（**不联网**）。"""
    import tempfile

    from src.factors.trend_stage import load_nev_history, merged_penetration

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "nev.csv"
        p.write_text(
            "month,nev_pct,source,note\n"
            "2020-12,5.8,manual,a\n"
            "2021-12,14.8,manual,b\n",
            encoding="utf-8")
        h = load_nev_history(p)
        assert len(h) == 2 and h["nev"].iloc[0] == 5.8
        assert h["month"].iloc[0] == pd.Timestamp("2020-12-01")
        # 预置"接口缓存"，避免联网；并验证同月接口值覆盖手工值
        api_seed = pd.DataFrame({
            "month": pd.to_datetime(["2021-12-01"]),
            "nev": [99.0],
            "ice": [1.0],
        })
        api_seed.to_pickle(Path(d) / "nev_penetration.pkl")
        cfg = {"trend": {"nev_history_path": str(p), "cache_dir": d}}
        m = merged_penetration(config=cfg)
        assert len(m) >= 12
        row = m.loc[m["month"] == pd.Timestamp("2021-12-01")].iloc[0]
        assert row["nev"] == 99.0 and row["source"] == "api"      # 接口优先
        assert set(m["source"]).issubset({"manual", "api", "interp"})
        assert (m["source"] == "interp").any()                    # 中间月份插值


def test_share_growth():
    from src.factors.trend_stage import share_growth

    idx = pd.date_range("2024-01-31", periods=4, freq="ME")
    s = pd.Series([100.0, 110.0, 99.0, 108.9], index=idx)
    g = share_growth(s, window=1)
    assert abs(g.iloc[1] - 0.10) < 1e-9
    assert abs(g.iloc[2] + 0.10) < 1e-9
    assert pd.isna(g.iloc[0])


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
