# -*- coding: utf-8 -*-
"""板块索引缓存测试（离线）。"""
import io
import json
import os

from src.data import sector_cache as S


def test_build_and_pickle_roundtrip(tmp_path):
    src = tmp_path / "sc.json"
    pkl = tmp_path / "sc.pkl"
    json.dump({"data": {
        "600519": {"c": ["白酒概念", "超级品牌"], "r": "贵州", "h1": "食品饮料",
                   "h2": "白酒Ⅱ", "h3": "白酒Ⅲ"},
        "000001": {"c": ["跨境支付(CIPS)"], "r": "深圳", "h1": "银行",
                   "h2": "股份制银行Ⅱ", "h3": "股份制银行Ⅲ"},
        "bad": "not-a-dict",
    }}, io.open(src, "w", encoding="utf-8"), ensure_ascii=False)

    SC, IND3, REG, CONC = S.load(str(src), str(pkl))
    assert set(SC) >= {"600519", "000001"}
    assert IND3["白酒Ⅲ"] == {"600519"}
    assert REG["贵州"] == {"600519"} and REG["深圳"] == {"000001"}
    assert CONC["白酒概念"] == {"600519"} and CONC["跨境支付(CIPS)"] == {"000001"}
    assert os.path.exists(pkl)

    # 二次加载命中 pickle（源未变）
    SC2, IND3b, _, _ = S.load(str(src), str(pkl))
    assert IND3b["白酒Ⅲ"] == {"600519"} and set(SC2) == set(SC)


def test_pickle_invalidated_when_source_newer(tmp_path):
    src = tmp_path / "sc.json"
    pkl = tmp_path / "sc.pkl"
    json.dump({"data": {"600519": {"c": [], "h3": "旧"}}},
              io.open(src, "w", encoding="utf-8"), ensure_ascii=False)
    S.load(str(src), str(pkl))
    # 源文件更新（mtime 推后 10 秒）→ 必须重建
    json.dump({"data": {"600519": {"c": [], "h3": "新"}}},
              io.open(src, "w", encoding="utf-8"), ensure_ascii=False)
    t = os.path.getmtime(src) + 10
    os.utime(src, (t, t))
    _, IND3, _, _ = S.load(str(src), str(pkl))
    assert "新" in IND3 and "旧" not in IND3
