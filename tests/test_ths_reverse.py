# -*- coding: utf-8 -*-
"""THS 概念反查（逐股 → 概念）测试：解析、反推、分批缓存结构。"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("rtc", ROOT / "run_ths_concepts.py")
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


def test_cache_roundtrip(tmp_path, monkeypatch):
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
    rtc.write_members(rtc.build_members(sc))
    out = json.loads(mem_path.read_text(encoding="utf-8"))
    assert out["source"] == "ths_rev"
    assert "浙江" in out["regions"]                       # regions 不被覆盖
    assert out["members"]["THSR_PCB概念"]["codes"] == ["002579"]
