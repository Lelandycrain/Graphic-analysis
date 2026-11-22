"""X2 买点测试（**不联网**）：向量化四型与 entry_rules 判决一致 + 动作映射。

用法: py tests/test_entry_signals.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.entry_rules import classify_buy_point  # noqa: E402
from src.strategy.entry_signals import (  # noqa: E402
    KINDS,
    PLAYBOOK,
    entry_flags,
    entry_playbook,
    format_entry_line,
)


def _bars(n=80, base=10.0, drift=0.0, vol=1000.0, code="600000"):
    idx = pd.bdate_range("2024-01-02", periods=n)
    close = base * (1 + drift) ** np.arange(n)
    close = close * (1 + 0.002 * np.sin(np.arange(n)))     # 轻微波动，避免全等
    return pd.DataFrame({
        "date": idx, "open": close * 0.998, "high": close * 1.01,
        "low": close * 0.99, "close": close, "volume": np.full(n, vol),
        "pct_chg": pd.Series(close).pct_change().fillna(0.0).to_numpy() * 100,
    })


def _last_kind(df, code="600000"):
    fl = entry_flags(df, code)
    return None if fl.empty else fl["kind"].iloc[-1]


def test_flags_columns_and_kinds():
    fl = entry_flags(_bars(), "600000")
    assert not fl.empty
    for col in ("ma5", "ma20", "volume_ratio", "is_board", "is_half",
                "is_dip", "is_wts", "kind"):
        assert col in fl.columns
    # kind 只能是四型之一或 None
    assert set(fl["kind"].dropna().unique()) <= set(KINDS)


def test_board_detected_and_not_tradable():
    df = _bars(n=30)
    # 最后一天改成涨停（10%）
    prev = float(df["close"].iloc[-2])
    df.loc[df.index[-1], ["close", "high", "open"]] = prev * 1.10
    df.loc[df.index[-1], "pct_chg"] = 10.0
    assert _last_kind(df) == "打板"
    assert entry_playbook("打板")["tradable"] is False


def test_consistency_with_entry_rules_half():
    """向量化版与 entry_rules.classify_buy_point 在半路场景上应同判决。"""
    n = 40
    df = _bars(n=n, drift=0.001)
    # 造一个 3~7% 放量上涨的末日
    prev = float(df["close"].iloc[-2])
    df.loc[df.index[-1], ["close", "high", "open"]] = prev * 1.05
    df.loc[df.index[-1], "pct_chg"] = 5.0
    df.loc[df.index[-1], "volume"] = 3000.0      # 量比 >=1.5
    v = _last_kind(df)
    ref = classify_buy_point(df, "600000")["type"]
    assert v == "半路" and ref == "半路"


def test_playbook_and_mult():
    for k in KINDS:
        p = entry_playbook(k)
        assert p["cap_mult"] == 1.0             # 买点不改总仓位
        assert p["max_hold_days"] >= 1
    assert entry_playbook(None)["kind"] is None
    assert entry_playbook("乱写")["kind"] is None
    assert PLAYBOOK["低吸"]["max_hold_days"] > PLAYBOOK["半路"]["max_hold_days"]


def test_format_and_empty():
    assert "未触发四型" in format_entry_line(None)
    assert "打板" in format_entry_line("打板")
    assert entry_flags(pd.DataFrame()).empty
    assert entry_flags(_bars(n=5), "600000").empty     # 不足 25 根


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
