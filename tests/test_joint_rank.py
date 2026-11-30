"""联合排序（joint_rank）测试：反向分×回踩合成、权重、回踩过滤、缺数据退化。

用法: py tests/test_joint_rank.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.signal.joint_rank import format_joint_line, joint_rank  # noqa: E402


def _bars(n=120, start=10.0, drift=0.0, last_pullback=False, seed=0):
    """造一段日线：可选最后一日缩量回踩 MA5。"""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2026-06-01", periods=n)
    close = start * np.cumprod(1 + np.full(n, drift) + rng.normal(0, 0.004, n))
    vol = np.full(n, 1e7)
    low = close * 0.99
    high = close * 1.01
    if last_pullback:                       # 最后一天：贴 MA5、缩量、收盘不破
        ma5 = float(np.mean(close[-5:]))
        close[-1] = ma5 * 1.002
        low[-1] = ma5 * 0.995
        high[-1] = ma5 * 1.01
        vol[-1] = 3e6                       # 量比 < 0.8
    return pd.DataFrame({"date": dates, "open": close, "high": high, "low": low,
                         "close": close, "volume": vol, "amount": close * vol,
                         "pct_chg": np.r_[0.0, np.diff(close) / close[:-1] * 100],
                         "turnover": 0.05})


def test_empty_and_short_input():
    assert joint_rank({}) == []
    assert joint_rank({"600000": _bars(n=10)}) == []       # 数据不足 30 根


def test_rank_order_and_fields():
    bars = {"600000": _bars(n=120, drift=0.001, seed=1),
            "000001": _bars(n=120, drift=0.010, seed=2)}   # 后者涨得更多 → 反向分更低
    rows = joint_rank(bars, config={"signal": {"joint_rank": {"direction": "reverse"}}})
    assert len(rows) == 2
    assert rows[0]["rank"] == 1 and rows[0]["score"] >= rows[1]["score"]
    assert rows[0]["code"] == "600000"                     # 涨得少的反向分更高 → 排第一
    assert rows[0]["strong_used"] > rows[1]["strong_used"]
    for k in ("code", "score", "strong_used", "strong_raw", "pullback", "rank"):
        assert k in rows[0]


def test_pullback_boosts_score_with_weight():
    bars = {"600000": _bars(n=120, drift=0.001, last_pullback=True, seed=3),
            "000001": _bars(n=120, drift=0.001, last_pullback=False, seed=3)}
    base = {k: dict(signal={"joint_rank": {"weights": {"strong": 1.0, "pullback": 0.0}}})
            for k in ()}
    w0 = joint_rank(bars, config={"signal": {"joint_rank":
                                             {"weights": {"strong": 1.0, "pullback": 0.0}}}})
    w1 = joint_rank(bars, config={"signal": {"joint_rank":
                                             {"weights": {"strong": 0.0, "pullback": 1.0}}}})
    pb0 = [r["pullback"] for r in w0]
    assert any(pb0) and not all(pb0)                    # 只有一只构成回踩
    top_w1 = [r for r in w1 if r["rank"] == 1][0]
    assert top_w1["pullback"] is True                   # 只按回踩排 → 回踩的排第一


def test_require_pullback_filter():
    bars = {"600000": _bars(n=120, drift=0.001, last_pullback=True, seed=4),
            "000001": _bars(n=120, drift=0.001, last_pullback=False, seed=5)}
    rows = joint_rank(bars, require_pullback=True,
                      config={"signal": {"joint_rank": {"direction": "reverse"}}})
    assert len(rows) == 1 and rows[0]["code"] == "600000"


def test_min_score_filter_and_extra_passthrough():
    bars = {"600000": _bars(n=120, drift=0.001, seed=6),
            "000001": _bars(n=120, drift=0.001, seed=7)}
    rows = joint_rank(bars, min_strong_used=101.0,
                      config={"signal": {"joint_rank": {"direction": "reverse"}}})
    assert rows == []                                  # 反向分上限 100 → 全被剔除
    rows2 = joint_rank(bars, extra={"600000": {"name": "浦发银行", "h3": "银行"}},
                       config={"signal": {"joint_rank": {"direction": "reverse"}}})
    hit = [r for r in rows2 if r["code"] == "600000"][0]
    assert hit["name"] == "浦发银行" and hit["h3"] == "银行"


def test_format_line():
    rows = [{"rank": 1, "code": "600000", "score": 1.23, "strong_used": 78.0, "pullback": True},
            {"rank": 2, "code": "000001", "score": 0.5, "strong_used": 60.0, "pullback": False}]
    s = format_joint_line(rows)
    assert "1.600000(1.23｜反向78｜回踩)" in s and "2.000001" in s
    assert format_joint_line([]).startswith("无")


def _run_all():
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    ok = 0
    for fn in fns:
        try:
            fn()
            print(f"[PASS] {fn.__name__}")
            ok += 1
        except AssertionError as e:  # noqa: PERF203
            print(f"[FAIL] {fn.__name__}: {e}")
    print(f"\n{ok}/{len(fns)} tests passed")
    return 0 if ok == len(fns) else 1


if __name__ == "__main__":
    raise SystemExit(_run_all())
