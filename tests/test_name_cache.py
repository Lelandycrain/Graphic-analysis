# -*- coding: utf-8 -*-
"""名称缓存与 ST 名单（零网络）测试。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data import name_cache as NC  # noqa: E402


def _write(tmp_path, obj):
    p = tmp_path / "names.json"
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return str(p)


def test_list_format(tmp_path):
    p = _write(tmp_path, [["600519", "贵州茅台"], ["000001", "平安银行"]])
    nm = NC.load_names(p)
    assert nm["600519"] == "贵州茅台" and nm["000001"] == "平安银行"


def test_dict_formats(tmp_path):
    p = _write(tmp_path, {"600519": "贵州茅台", "000001": ["000001", "平安银行"]})
    nm = NC.load_names(p)
    assert nm["600519"] == "贵州茅台" and nm["000001"] == "平安银行"


def test_missing_file_returns_empty(tmp_path):
    assert NC.load_names(str(tmp_path / "nope.json")) == {}


def test_st_codes_detects_st_and_excludes_delisting():
    names = {"600001": "ST某某", "600002": "*ST某某", "600003": " st 某某",
             "600004": "退市某某", "600005": "贵州茅台"}
    assert NC.st_codes(names) == {"600001", "600002", "600003"}


def test_is_st_code_normalizes():
    names = {"600001": "ST某某"}
    assert NC.is_st_code("600001", names) is True
    assert NC.is_st_code("600005", names) is False
