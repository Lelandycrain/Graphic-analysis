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
        "downstream": [{"name": "整机", "tags": ["整机概念"], "ind_tags": ["整机行业"]}],
        "midstream": [{"name": "零件", "tags": ["零件概念"], "ind_tags": ["零件行业"]}],
        "upstream": [{"name": "材料", "tags": ["材料概念"], "ind_tags": ["材料行业"]}],
        "supporting": [{"name": "配套X", "tags": ["不存在的概念"], "ind_tags": []}],
    }
}
MEMBERS = {
    "BK01": {"name": "整机概念", "codes": ["000001", "000002", "000003"]},
    "BK02": {"name": "零件概念", "codes": ["000004", "000005"]},
    "BK03": {"name": "材料概念", "codes": ["000006", "000007", "000008", "000009"]},
}
IND = {
    "整机行业": {"name": "整机行业", "codes": ["000001", "000010"]},
    "零件行业": {"name": "零件行业", "codes": ["000004"]},
    "材料行业": {"name": "材料行业", "codes": ["000006"]},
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


def test_zb_metrics_and_wind_summary():
    """炸板口径：n_zb / zb_rate；风口强度 = 涨停 + 0.5×炸板。"""
    from src.factors.chain_heat import format_wind_line, wind_summary

    zt = [{"code": "000001", "name": "整机A", "lbc": 1},
          {"code": "000006", "name": "材料A", "lbc": 1}]
    zb = [{"code": "000002", "name": "整机B"}, {"code": "000003", "name": "整机C"},
          {"code": "000007", "name": "材料B"}]
    r = chain_strength("T", zt, MEMBERS, chain=CHAIN, zb_rows=zb)
    down = r["rows"][0]
    assert down["n_zt"] == 1 and down["n_zb"] == 2
    assert abs(down["zb_rate"] - 2 / 3) < 1e-9
    assert len(r["rows"][2]["zb_reps"]) == 1          # 材料 1 家炸板
    assert "炸板" in format_chain_line(r)
    # 风口：T 链强度 = 2 涨停 + 0.5*3 炸板 = 3.5
    w = wind_summary(zt, MEMBERS, config={"chain_map": CHAIN}, zb_rows=zb)
    assert w["leader"] == "T"
    assert abs(w["themes"][0]["intensity"] - 3.5) < 1e-9
    assert "T 强度" in format_wind_line(w)


def test_ind_tags_fallback_when_no_concept():
    """概念成分不可得时用 ind_tags（行业兜底），不用概念 tags。"""
    zt = [{"code": "000010", "name": "整机H", "lbc": 1}]
    r = chain_strength("T", zt, IND, chain=CHAIN, tag_field="ind_tags")
    assert r["rows"][0]["n_zt"] == 1
    assert r["rows"][0]["n_member"] == 2
    # 概念口径下 000010 不在任何概念里
    r2 = chain_strength("T", zt, IND, chain=CHAIN)
    assert r2["n_chain_zt"] == 0


def test_tag_coverage_and_sina_parse():
    """覆盖率决定口径；新浪 class 文本能解析成 {名称: 节点}。"""
    from src.factors.chain_heat import tag_coverage

    cfg = {"chain_map": CHAIN}
    assert abs(tag_coverage(MEMBERS, config=cfg) - 0.75) < 1e-9      # 3/4（含缺失标签）
    assert abs(tag_coverage(IND, config=cfg, tag_field="ind_tags") - 1.0) < 1e-9

    import importlib.util
    from pathlib import Path

    p = Path(__file__).resolve().parent.parent / "scripts" / "run_chain_fetch.py"
    spec = importlib.util.spec_from_file_location("rcf", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sample = ('var S_Finance_bankuai_class = {"gn_zjqrgn":"gn_zjqrgn,机器人概念,45,10.0,'
              '0.1,1.0,1,2,sh600000,1.1,10.0,0.1,某某"};\n')
    assert mod.parse_sina_class(sample) == {"机器人概念": "gn_zjqrgn"}
    assert mod.parse_sina_class("garbage") == {}


def test_board_heat_and_regions(tmp_path):
    """地域板块排序：按涨停家数→炸板→占比；缓存读取。"""
    import json

    from src.factors.chain_heat import board_heat, format_board_line, load_cached_regions

    regions = {"广东": {"name": "广东", "codes": ["000001", "000002", "000003", "000004", "000005"]},
               "江苏": {"name": "江苏", "codes": ["000006", "000007", "000008", "000009", "000010"]},
               "小板块": {"name": "小板块", "codes": ["000011"]}}
    zt = [{"code": "000001", "name": "A"}, {"code": "000002", "name": "B"},
          {"code": "000006", "name": "C"}]
    zb = [{"code": "000003", "name": "D"}]
    rows = board_heat(regions, zt, zb, top=3)
    assert rows[0]["name"] == "广东" and rows[0]["n_zt"] == 2 and rows[0]["n_zb"] == 1
    assert rows[1]["name"] == "江苏" and rows[1]["n_zt"] == 1
    assert "小板块" not in [r["name"] for r in rows]      # min_member 过滤
    line = format_board_line(rows)
    assert "广东" in line and "涨停 2" in line

    p = tmp_path / "chain_members.json"
    p.write_text(json.dumps({"regions": {"广东": {"name": "广东", "codes": ["000001"]}}},
                            ensure_ascii=False), encoding="utf-8")
    assert load_cached_regions(str(p))["广东"]["codes"] == ["000001"]


def test_auto_per_segment_fallback():
    """tag_field="auto"：概念命中用概念，概念缺失退该环节 ind_tags，并标注 source。"""
    zt = [{"code": "000010", "name": "整机H", "lbc": 2}]
    r = chain_strength("T", zt, IND, chain=CHAIN, tag_field="auto")
    assert r["rows"][0]["source"] == "industry" and r["rows"][0]["n_zt"] == 1
    assert r["n_ind_seg"] >= 1
    # 概念可用时优先概念
    r2 = chain_strength("T", [{"code": "000001", "name": "整机A"}], MEMBERS,
                        chain=CHAIN, tag_field="auto")
    assert r2["rows"][0]["source"] == "concept"
    # 两边都没有 → none
    r3 = chain_strength("T", [{"code": "000010"}], {}, chain=CHAIN, tag_field="auto")
    assert r3["n_none_seg"] == len(r3["rows"])


def test_industry_members_loader(tmp_path):
    """本地 code_industry.json → {行业名: codes}（三层行业都收录）。"""
    import json

    from src.factors.chain_heat import load_industry_members

    p = tmp_path / "code_industry.json"
    p.write_text(json.dumps({"000001": ["整机行业", "机械", "制造"],
                             "000002": ["整机行业", "机械", "制造"]},
                            ensure_ascii=False), encoding="utf-8")
    m = load_industry_members(str(p))
    assert m["整机行业"]["codes"] == ["000001", "000002"]
    assert "机械" in m and "制造" in m          # 三层都收录（粗粒度兜底）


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
