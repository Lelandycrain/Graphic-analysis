"""M2 国内货币与信用条件测试：月份解析、特征、0~9 计分、四档与仓位、日报格式。

用法: py tests/test_credit.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.credit import (  # noqa: E402
    _month_to_date,
    credit_features,
    credit_playbook,
    credit_score,
    credit_snapshot,
    format_credit_line,
)


def _panel(n=60, lpr=None, fr007=1.4, fr_jump=0.0, m2=9.0, m1=5.0, tsf=9.5, cn10=1.6):
    dates = pd.bdate_range("2026-01-01", periods=n)
    p = pd.DataFrame(index=dates)
    p["lpr1y"] = np.full(n, 3.0 if lpr is None else lpr)
    fr = np.full(n, fr007, dtype=float)
    fr[-1] = fr[-2] + fr_jump
    p["fr007"] = fr
    p["m2_yoy"] = m2
    p["m1_yoy"] = m1
    p["tsf_yoy"] = tsf
    p["cn10y"] = cn10
    return p


def test_month_to_date():
    assert _month_to_date("2008年01月份") == pd.Timestamp("2008-01-31")
    assert _month_to_date("202602") == pd.Timestamp("2026-02-28")
    assert _month_to_date("2026-03") == pd.Timestamp("2026-03-31")
    assert _month_to_date("abc") is None
    assert _month_to_date("1800年01月") is None


def test_features_basic():
    f = credit_features(_panel())
    assert f["lpr1y"] == 3.0
    assert f["fr007_level"] == 1.4
    assert f["m2_yoy"] == 9.0 and f["m1_yoy"] == 5.0
    assert f["m1_minus_m2"] == -4.0
    assert f["tsf_yoy"] == 9.5
    assert f["as_of"] is not None
    assert credit_features(pd.DataFrame())["lpr1y"] is None


def test_lpr_cut_detection():
    # 90 天内 LPR 从 3.1 降到 3.0
    p = _panel(n=40)
    p.loc[p.index[:10], "lpr1y"] = 3.1
    f = credit_features(p)
    assert f["lpr_cut_90d"] is True
    # 一路不变 -> 没降息
    assert credit_features(_panel())["lpr_cut_90d"] is False


def test_score_easy_and_crunch():
    # 全宽松：FR007 无跳升且水平低、M1−M2 仅 -1pct、M2 12%、社融 12% -> 0 分
    easy = credit_score(credit_features(_panel(fr007=1.4, fr_jump=0.0, m2=12.0, m1=11.0, tsf=12.0)))
    assert easy["regime"] == "easy" and easy["points"] == 0 and easy["cap_mult"] == 1.0

    # 收紧：FR007 +35bp 且水平 2.6%（3 分）+ 剪刀差 -6（2 分）+ M2 6%（2 分）+ 社融 6%（0 分）= 7
    crunch = credit_score(credit_features(_panel(fr007=2.6, fr_jump=0.35, m2=6.0, m1=0.0, tsf=6.0)))
    assert crunch["points"] == 7
    assert crunch["regime"] == "credit_crunch"
    assert crunch["cap_mult"] == 0.5


def test_score_tiers_and_lpr_discount():
    # 只有 M2 低（2 分）+ 剪刀差 -3（1 分）= 3 -> tight
    t = credit_score(credit_features(_panel(m2=7.0, m1=4.0, tsf=12.0)))
    assert t["points"] == 3 and t["regime"] == "tight" and t["cap_mult"] == 0.8

    # 加一条"LPR 下调" -> -1 分 -> 2 分 -> neutral
    p = _panel(m2=7.0, m1=4.0, tsf=12.0)
    p.loc[p.index[:10], "lpr1y"] = 3.2
    t2 = credit_score(credit_features(p))
    assert t2["points"] == 2 and t2["regime"] == "neutral"


def test_playbook_and_snapshot():
    pb = credit_playbook("credit_crunch")
    assert pb["cap_mult"] == 0.5 and "防御" in pb["style"]
    assert credit_playbook("unknown")["regime"] == "neutral"
    snap = credit_snapshot(panel=_panel())
    assert snap["regime"] in ("easy", "neutral", "tight", "credit_crunch")
    assert "style" in snap and "text" in snap


def test_format_line():
    line = format_credit_line(credit_snapshot(panel=_panel(fr007=2.6, fr_jump=0.35, m2=6.0, m1=0.0, tsf=6.0)))
    assert "credit_crunch" in line and "0.5" in line
    assert "2.95" in line                     # fr007_level = 2.6 + 0.35
    assert format_credit_line({}).startswith("M2")
    assert "n/a" in format_credit_line({"regime": "easy", "points": 0, "cap_mult": 1.0})


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
