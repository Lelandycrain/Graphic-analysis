"""盘中/持仓风控（in-trade）测试：浮亏底线 / 单日停机 / 连亏 / 流动性 / 负面消息。

用法: py tests/test_in_trade.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.risk import in_trade as R  # noqa: E402


def test_float_loss_exit_threshold():
    r = R.float_loss_exit(10.0, 9.2)          # -8%
    assert r["hit"] is False
    r2 = R.float_loss_exit(10.0, 8.9)         # -11%
    assert r2["hit"] is True and "浮亏" in r2["reason"]


def test_stop_hit():
    assert R.stop_hit(10.0, 9.0, 0.05) is True
    assert R.stop_hit(10.0, 9.8, 0.05) is False
    assert R.stop_hit(0.0, 9.0, 0.05) is False


def test_daily_halt():
    assert R.daily_halt(-0.10)["hit"] is False
    assert R.daily_halt(-0.20)["hit"] is True          # 恰好 -20% 触发
    assert R.daily_halt(-0.25)["hit"] is True


def test_consecutive_loss_only_tail():
    assert R.consecutive_loss([-1, -1, 5, -1, -1])["hit"] is False   # 尾部只连 2
    r = R.consecutive_loss([-1, -1, -1])
    assert r["hit"] is True and r["streak"] == 3 and r["pause_days"] == 1
    assert R.consecutive_loss([])["hit"] is False


def test_drawdown_state():
    assert R.drawdown_state(0.80, 1.00)["state"] == "halve"      # -20%
    assert R.drawdown_state(0.70, 1.00)["state"] == "halt"       # -30%
    assert R.drawdown_state(0.99, 1.00)["state"] == "normal"


def test_liquidity_check():
    ok = R.liquidity_check(100_000, 20_000_000)        # 0.5%
    assert ok["ok"] is True and abs(ok["participation"] - 0.005) < 1e-9
    bad = R.liquidity_check(500_000, 20_000_000)       # 2.5% > 1%
    assert bad["ok"] is False and "参与率" in bad["reason"]
    assert R.liquidity_check(1.0, 0)["ok"] is False    # 缺成交额


def test_negative_news():
    hits = R.negative_news(["公司收到立案告知书", "正常经营公告"])
    assert len(hits) == 1 and "立案" in hits[0]["keywords"]
    # 传 code/name 时只匹配该股
    assert R.negative_news(["其他公司被立案"], code="600000") == []
    assert len(R.negative_news(["600000 股东减持"], code="600000")) == 1


def test_evaluate_blocks_and_exits():
    cfg = {"risk": {"in_trade": {"float_loss_stop": 0.10, "daily_halt": -0.20,
                                 "consecutive_loss": {"n": 3, "pause_days": 1},
                                 "participation_cap": 0.01}}}
    r = R.evaluate(positions=[{"code": "600000", "cost": 10.0, "price": 8.8}],
                   equity=1_000_000, peak_equity=1_000_000,
                   day_return=-0.05, closed_pnls=[1.0, -1.0], config=cfg)
    assert r["block_open"] is False
    assert r["exits"] and r["exits"][0]["rule"] == "float_loss"

    r2 = R.evaluate(day_return=-0.21, config=cfg)
    assert r2["block_open"] is True and "停止开仓" in r2["notes"][0]

    r3 = R.evaluate(closed_pnls=[-1.0, -1.0, -1.0], config=cfg)
    assert r3["block_open"] is True and r3["streak"]["streak"] == 3

    r4 = R.evaluate(equity=800_000, peak_equity=1_000_000, config=cfg)
    assert r4["reduce"] is True and r4["block_open"] is False   # -20% → 减半（15% 线）

    r5 = R.evaluate(equity=700_000, peak_equity=1_000_000, config=cfg)
    assert r5["block_open"] is True                             # -30% → 停机（25% 线）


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
