# -*- coding: utf-8 -*-
"""THS 概念反查（逐股 → 概念）测试：解析、反推、分批缓存结构。"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("rtc", ROOT / "scripts" / "run_ths_concepts.py")
rtc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rtc)


def test_parse_gn_names():
    html = ('<tr><td>4</td><td class="gnName"  clid="885517">\n  机器人概念   \n</td></tr>'
            '<tr><td>5</td><td class="gnName" clid="300816">PCB概念</td></tr>')
    names = [m[1].strip() for m in rtc.GN_RE.findall(html)]
    assert names == ["机器人概念", "PCB概念"]


def test_build_members_inversion():
    sc = {"data": {
        "002548": ["机器人概念", "乡村振兴"],
        "002579": ["PCB概念", "人形机器人", "机器人概念"],
        "600000": ["银行"],
    }}
    m = rtc.build_members(sc)
    by_name = {v["name"]: set(v["codes"]) for v in m.values()}
    assert by_name["机器人概念"] == {"002548", "002579"}
    assert by_name["PCB概念"] == {"002579"}
    assert "银行" not in by_name          # 不在 chain_map 标签里 → 不写入


def test_parse_region_and_build_regions():
    """company.html 的「所属地域」解析 + 地域反推（全量，替代 5 页上限）。"""
    html = '<strong>惠州中京电子科技股份有限公司</strong> 所属地域： 广东省 英文名称： Huizhou'
    m = rtc.REGION_RE.search(html)
    assert m and m.group(1) == "广东省"

    sc = {"data": {
        "002579": {"c": ["PCB概念"], "r": "广东省"},
        "000001": {"c": ["银行"], "r": "广东省"},
        "600000": {"c": ["银行"], "r": "上海市"},
        "830799": ["旧格式只有概念"],          # 旧缓存：无地域
    }}
    regs = rtc.build_regions(sc)
    assert set(regs["广东省"]["codes"]) == {"002579", "000001"}
    assert regs["上海市"]["codes"] == ["600000"]
    assert all("旧格式" not in v["name"] for v in regs.values())


def test_build_members_supports_legacy_list():
    """反推概念时同时兼容 dict 新格式与 list 旧格式。"""
    sc = {"data": {"002579": {"c": ["PCB概念"], "r": "广东省"},
                   "002548": ["机器人概念"]}}
    m = rtc.build_members(sc)
    by = {v["name"]: set(v["codes"]) for v in m.values()}
    assert by["PCB概念"] == {"002579"}
    assert by["机器人概念"] == {"002548"}


def test_parse_industry_levels():
    """field.html 的「三级行业分类：电子 -- 元件 -- 印制电路板（共 49 家）」。"""
    html = ('<p class="threecate fl">三级行业分类：<span class="tip f14">'
            '电子 -- 元件 -- 印制电路板 （共<strong>49</strong>家）</span></p>')
    m = rtc.INDUSTRY_RE.search(html)
    assert m and m.group(1).strip() == "电子 -- 元件 -- 印制电路板" and m.group(2) == "49"
    parts = [x.strip() for x in m.group(1).split("--")]
    assert parts == ["电子", "元件", "印制电路板"]

    sc = {"data": {
        "002579": {"c": [], "r": "广东省", "h1": "电子", "h2": "元件", "h3": "印制电路板", "n3": 49},
        "600000": {"c": [], "r": "上海市", "h1": "银行", "h2": "股份制银行Ⅱ", "h3": "股份制银行Ⅲ", "n3": 9},
        "000001": {"c": [], "r": "广东省"},          # 缺行业
    }}
    inds = rtc.build_industries(sc)
    assert inds["电子"]["元件"]["印制电路板"] == ["002579"]
    assert inds["银行"]["股份制银行Ⅱ"]["股份制银行Ⅲ"] == ["600000"]
    assert "广东省" not in inds                       # 地区不是行业


def test_cache_roundtrip(tmp_path, monkeypatch):
    """缓存读写 + 写 members 时保留 regions。"""
    sc_path = tmp_path / "sc.json"
    mem_path = tmp_path / "members.json"
    monkeypatch.setattr(rtc, "SC_PATH", str(sc_path))
    monkeypatch.setattr(rtc, "MEM_PATH", str(mem_path))
    sc = {"data": {"002579": ["PCB概念"]}}
    rtc.save_sc(sc)
    loaded = rtc.load_sc()
    assert loaded["data"]["002579"] == ["PCB概念"] and loaded.get("updated")
    # 写 members 时保留旧的 regions
    mem_path.write_text(json.dumps({"regions": {"浙江": {"name": "浙江", "codes": ["002579"]}}},
                                   ensure_ascii=False), encoding="utf-8")
    rtc.write_members(rtc.build_members(sc), rtc.build_regions(sc))
    out = json.loads(mem_path.read_text(encoding="utf-8"))
    assert out["source"] == "ths_rev"
    assert "浙江" in out["regions"]                       # regions 不被覆盖
    assert out["members"]["THSR_PCB概念"]["codes"] == ["002579"]
