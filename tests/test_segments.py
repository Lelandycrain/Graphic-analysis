# -*- coding: utf-8 -*-
"""时段模型（11 段）与统一入口分派：**纯离线**断言（不打网络 / 不连库）。"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data import timeframe as TF  # noqa: E402
from src.output import review_build as RB  # noqa: E402


# (HH, MM) → 期望段（用周四 2026-12-04 作为工作日样本）
BOUNDARIES = [
    ((0, 0), "overnight"), ((4, 59), "overnight"),
    ((5, 0), "pre"), ((9, 14), "pre"),
    ((9, 15), "auction_live"), ((9, 24), "auction_live"),
    ((9, 25), "auction_final"), ((9, 29), "auction_final"),
    ((9, 30), "am"), ((11, 29), "am"),
    ((11, 30), "midday"), ((12, 59), "midday"),
    ((13, 0), "pm"), ((14, 56), "pm"),
    ((14, 57), "tail"), ((14, 59), "tail"),
    ((15, 0), "close"), ((15, 29), "close"),
    ((15, 30), "after"), ((18, 59), "after"),
    ((19, 0), "overnight"), ((23, 59), "overnight"),
]


def test_segments_count_and_single_source():
    """11 段；视图层与原子层用同一份定义。"""
    assert len(TF.SEGMENTS) == 11
    assert TF.SEGMENTS[0] == "pre" and TF.SEGMENTS[-1] == "weekly"
    assert set(RB.SEGMENTS) == set(TF.SEGMENTS)
    assert RB.SEGMENTS is TF.SEGMENTS


@pytest.mark.parametrize("hm,expect", BOUNDARIES)
def test_detect_segment_boundaries(hm, expect):
    """每个边界点（含边界前一分钟）都落在正确时段；两层实现一致。"""
    t = dt.datetime(2026, 12, 4, hm[0], hm[1])     # 周四
    assert TF.detect_segment(t) == expect
    assert RB.detect_segment(t) == expect


def test_weekend_is_weekly():
    """周末（含凌晨）→ weekly（周末仍有资讯/静态字典可入库）。"""
    assert TF.detect_segment(dt.datetime(2026, 12, 5, 3, 0)) == "weekly"
    assert TF.detect_segment(dt.datetime(2026, 12, 6, 10, 0)) == "weekly"


def test_resolve_segment_auto_and_legacy_names():
    """auto 按时间判定；旧名 intra→am、post→close；非法值报错。"""
    t = dt.datetime(2026, 12, 4, 10, 0)
    assert RB.resolve_segment("auto", now=t) == "am"
    assert RB.resolve_segment("intra") == "am"
    assert RB.resolve_segment("post") == "close"
    assert RB.resolve_segment("") is not None
    for s in TF.SEGMENTS:
        assert RB.resolve_segment(s) == s
    with pytest.raises(ValueError):
        RB.resolve_segment("no-such-segment")


def test_segment_prefix_unique_and_close_compat():
    """每段前缀唯一；close 沿用 review_template（旧文件兼容）。"""
    prefixes = [RB.segment_prefix(s) for s in TF.SEGMENTS]
    assert len(set(prefixes)) == len(prefixes)
    assert RB.segment_prefix("close") == "review_template"
    assert RB.segment_prefix("am") == "review_am"


def test_segment_builders_cover_all_segments():
    assert set(RB.SEGMENT_BUILDERS) == set(TF.SEGMENTS)


def test_build_segment_dispatch_offline(monkeypatch):
    """build_segment 按段分派（离线 stub），并补齐 segment/segment_label/phase。"""
    calls = []

    def _mk(seg):
        def _f(date="", **kw):
            calls.append((seg, date, kw))
            return {"date": date, "key_info": ["stub"]}
        return _f

    fake = {s: _mk(s) for s in TF.SEGMENTS}
    monkeypatch.setattr(RB, "SEGMENT_BUILDERS", fake, raising=False)

    d = RB.build_segment("midday", "20261204")
    assert calls[-1][0] == "midday" and calls[-1][1] == "20261204"
    assert d["segment"] == "midday"
    assert d["phase"] == "intra"
    assert "午间" in d["segment_label"]
    assert d.get("generated_at")

    d2 = RB.build_segment("after", "20261204")
    assert d2["phase"] == "post"
    assert calls[-1][0] == "after"

    d3 = RB.build_segment("auto", "20261204")
    assert d3["segment"] == TF.detect_segment()
    assert d3["segment_label"]


def test_prefetch_segments_rule_offline():
    """原子层预取规则：按段筛出的项集合符合预期（不触发取数）。"""
    from src.data import repo

    # 资讯不设限制 → 不在表里 = 全时段（含周末）可入库
    assert "news_flash" not in repo._PREFETCH_SEGMENTS
    # 行情类只在收盘后/盘后/隔夜/周末可预取
    assert "am" not in repo._PREFETCH_SEGMENTS["limit_up_pool"]
    assert "close" in repo._PREFETCH_SEGMENTS["limit_up_pool"]
    # 龙虎榜属于「陆续定稿」：盘中不预取
    assert "after" in repo._PREFETCH_SEGMENTS["dragon_tiger"]
    assert "am" not in repo._PREFETCH_SEGMENTS["dragon_tiger"]
    # 规则里的段名必须合法
    for item, segs in repo._PREFETCH_SEGMENTS.items():
        for s in segs:
            assert s in TF.SEGMENTS, (item, s)
