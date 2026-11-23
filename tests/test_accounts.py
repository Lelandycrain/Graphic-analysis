"""1.6.4 三账户隔离测试（**不联网**）。

用法: py tests/test_accounts.py   （也兼容 pytest）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.strategy.accounts import (  # noqa: E402
    BUCKETS,
    DEFAULT_SPLIT,
    AccountBook,
    check_transfer,
)


def test_default_split_60_30_10():
    book = AccountBook(1_000_000)
    assert book.value("core") == 600_000
    assert book.value("swing") == 300_000
    assert book.value("emotion") == 100_000
    assert book.total() == 1_000_000
    assert book.check()["ok"] is True
    assert abs(sum(DEFAULT_SPLIT.values()) - 1.0) < 1e-9
    assert tuple(DEFAULT_SPLIT) == BUCKETS


def test_transfer_is_forbidden_by_default():
    book = AccountBook(1_000_000)
    r = book.transfer("core", "emotion", 50_000)
    assert r["allow"] is False and "禁止" in r["reason"]
    # 账本未被改动
    assert book.value("core") == 600_000 and book.value("emotion") == 100_000


def test_transfer_allowed_only_when_explicit():
    book = AccountBook(1_000_000, allow_transfer=True)
    r = book.transfer("core", "emotion", 50_000)
    assert r["allow"] is True
    assert book.value("core") == 550_000 and book.value("emotion") == 150_000
    assert book.total() == 1_000_000          # 内部调拨不改总量


def test_cannot_spend_more_than_bucket_balance():
    book = AccountBook(1_000_000)
    bad = book.apply_fill("emotion", 200_000)  # 情绪账户只有 10 万
    assert bad["allow"] is False and "禁止跨账户补钱" in bad["reason"]
    ok = book.apply_fill("emotion", 80_000)
    assert ok["allow"] is True and book.value("emotion") == 20_000


def test_release_goes_back_to_same_bucket():
    book = AccountBook(1_000_000)
    book.apply_fill("swing", 100_000)
    book.release("swing", 120_000)
    assert book.value("swing") == 320_000
    assert book.value("core") == 600_000


def test_unknown_bucket_rejected():
    book = AccountBook(1_000_000)
    assert book.can_trade("unknown", 1)["allow"] is False
    assert book.release("unknown", 1)["allow"] is False


def test_check_transfer_does_not_mutate():
    book = AccountBook(1_000_000)
    before = dict(book.balances)
    r = check_transfer(book, "core", "emotion", 10_000)
    assert r["allow"] is False
    assert book.balances == before


def test_split_problem_detected():
    book = AccountBook(1_000_000, split={"core": 0.5, "swing": 0.3, "emotion": 0.1})
    rep = book.check()
    assert rep["ok"] is False and any("split" in p for p in rep["problems"])


def test_snapshot_and_line():
    book = AccountBook(1_000_000)
    book.apply_fill("emotion", 30_000)
    snap = book.snapshot()
    assert snap["accounts"]["emotion"]["balance"] == 70_000
    assert snap["accounts"]["emotion"]["used_ratio"] == 0.3
    line = book.format_line()
    assert "1.6.4" in line and "禁止调拨" in line


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"[PASS] {t.__name__}")
    print(f"\n{len(tests)}/{len(tests)} tests passed")


if __name__ == "__main__":
    _run_all()
