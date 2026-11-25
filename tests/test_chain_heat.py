# -*- coding: utf-8 -*-
"""产业链传导定位测试（chain_heat）：环节强度、位置判断、标签匹配、缺口标注。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.factors.chain_heat import (  # noqa: E402
    chain_strength,
    format_chain_line,
    list_themes,
    load_chain_map,
    pick_active_theme,
)

CHAIN = {
    "T": {
        "downstream": [{"name": "整机", "tags": ["整机概念"]}],
        "midstream": [{"name": "零件", "tags": ["零件概念"]}],
        "upstream": [{"name": "材料", "tags": ["材料概念"]}],
        "supporting": [{"name": "配套X", "tags": ["不存在的概念"]}],
    }
}
MEMBERS = {
    "BK01": {"name": "整机概念", "codes": ["000001", "000002", "000003"]},
    "BK02": {"name": "零件概念", "codes": ["000004", "000005"]},
    "BK03": {"name": "材料概念", "codes": ["000006", "000007", "000008", "000009"]},
}


def test_chain_map_loaded_from_config():
    themes = list_themes()
    assert "机器人" in themes and "AI算力" in themes
    assert "upstream" in load_chain_map()["机器人"]


def test_downstream_ignition_position():
    zt = [{"code": "000001", "name": "整机A", "lbc": 1},
          {"code": "000002", "name": "整机B", "lbc": 2},
          {"code": "000006", "name": "材料A", "lbc": 1}]
    r = chain_strength("T", zt, MEMBERS, chain=CHAIN)
    assert r["n_chain_zt"] == 3
    assert r["rows"][0]["n_zt"] == 2 and r["rows"][0]["role"] == "downstream"
    assert r["rows"][0]["max_board"] == 2
    assert r["position"] == "downstream"      # 下游 2 家 ≥ 2× 其它
    assert r["ignition"] == "整机"


def test_upstream_bottleneck_flag_and_idle_segments():
    zt = [{"code": "000006", "name": "材料A", "lbc": 3},
          {"code": "000007", "name": "材料B", "lbc": 2}]
    r = chain_strength("T", zt, MEMBERS, chain=CHAIN)
    assert r["position"] == "upstream"
    assert r["bottleneck"] == ["材料"]         # 上游 ≥2 家 → 标瓶颈
    assert any("配套" in x for x in r["idle"])
    # 环节内命中率：2/4 = 50%
    assert abs(r["rows"][2]["ratio_of_member"] - 0.5) < 1e-9


def test_missing_tags_reported():
    r = chain_strength("T", [{"code": "000001", "name": "整机A"}], MEMBERS, chain=CHAIN)
    assert r["missing_tags"] == ["不存在的概念"]
    line = format_chain_line(r)
    assert "产业链" in line and "下游" in line


def test_unknown_theme_returns_error():
    r = chain_strength("不存在", [], MEMBERS, chain=CHAIN)
    assert r.get("error")
    assert "无此主题" in format_chain_line(r)


def test_pick_active_theme_and_empty():
    zt = [{"code": "000001", "name": "整机A"}]
    # 用真实 config 的链 + 空成员 → 仍能跑（无涨停则返回 None）
    assert pick_active_theme([], {}) is None
    assert pick_active_theme(zt, {}) is None


def test_name_contains_matching():
    """东财概念名常带后缀：标签「整机概念」应能匹配到「整机概念(东财)」。"""
    members = {"BK09": {"name": "整机概念(东财)", "codes": ["000001"]}}
    r = chain_strength("T", [{"code": "000001", "name": "整机A"}], members, chain=CHAIN)
    assert r["rows"][0]["n_zt"] == 1
    assert "→" in r["rows"][0]["matched"][0]


def test_cached_members_merge(tmp_path):
    """run_chain_fetch.py 的缓存能被读入并合并（同名以缓存为准）。"""
    import json

    from src.factors.chain_heat import load_cached_members, merge_members

    p = tmp_path / "chain_members.json"
    p.write_text(json.dumps({"fetched": "20261125",
                             "members": {"BK01": {"name": "整机概念", "codes": ["000001", "000009"]}},
                             "unresolved": ["不存在的概念"]}, ensure_ascii=False), encoding="utf-8")
    cached = load_cached_members(str(p))
    assert cached["_meta"]["fetched"] == "20261125"
    assert cached["_meta"]["unresolved"] == ["不存在的概念"]
    merged = merge_members(MEMBERS, cached)
    assert set(merged["BK01"]["codes"]) == {"000001", "000009"}   # 缓存优先
    assert "BK02" in merged and "_meta" in merged
    # 缓存存在时环节命中随之变化
    r = chain_strength("T", [{"code": "000009", "name": "整机C"}], merged, chain=CHAIN)
    assert r["rows"][0]["n_zt"] == 1 and r["rows"][0]["n_member"] == 2
