# -*- coding: utf-8 -*-
"""「读法」规则（C 主线 / D 资金 / E 亏钱）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.output import commentary as CM  # noqa: E402

C_HUAWEI = {"概念": {"涨幅Top": [
    {"名称": "华为昇腾", "涨跌幅%": 6.56}, {"名称": "华为盘古", "涨跌幅%": 5.78},
    {"名称": "华为欧拉", "涨跌幅%": 5.75}, {"名称": "华为鲲鹏", "涨跌幅%": 5.41},
    {"名称": "信创", "涨跌幅%": 4.58}], "跌幅Top": []}}

C_SCATTER = {"概念": {"涨幅Top": [
    {"名称": "彩电", "涨跌幅%": 5.2}, {"名称": "IT服务", "涨跌幅%": 4.6},
    {"名称": "餐饮", "涨跌幅%": 4.1}], "跌幅Top": []}}

C_FLAT = {"概念": {"涨幅Top": [
    {"名称": "甲", "涨跌幅%": 1.2}, {"名称": "乙", "涨跌幅%": 0.9},
    {"名称": "丙", "涨跌幅%": 0.5}], "跌幅Top": []}}


def test_mainline_same_prefix_is_major():
    s = CM.comment_mainline(C_HUAWEI)
    assert "华为" in s and "主线级别" in s


def test_mainline_scattered_is_structural():
    s = CM.comment_mainline(C_SCATTER)
    assert "结构性" in s


def test_mainline_flat_is_none():
    assert "暂无明确主线" in CM.comment_mainline(C_FLAT)


def _funds(t3, t20, out5):
    def blk(up, dn=()):
        return {"净流入Top": [{"名称": n, "净额(亿)": 1.0} for n in up],
                "净流出Top": [{"名称": n, "净额(亿)": -1.0} for n in dn]}
    return {"行业-3日": blk([t3]), "行业-20日": blk([t20]),
            "行业-5日": blk(["其他"], out5)}


def test_funds_same_direction_with_pullback():
    s = CM.comment_funds(_funds("半导体", "半导体", ["半导体"]))
    assert "半导体" in s and "降杠杆" in s


def test_funds_same_direction_clean():
    s = CM.comment_funds(_funds("半导体", "半导体", []))
    assert "持续性" in s and "降杠杆" not in s


def test_funds_inconsistent():
    s = CM.comment_funds(_funds("半导体", "银行", []))
    assert "不一致" in s


def test_loss_levels():
    assert "退潮加速" in CM.comment_loss({"跌停": "35 只", "炸板": "5 只"})
    assert "分歧加剧" in CM.comment_loss({"跌停": "1 只", "炸板": "45 只"})
    assert "亏钱效应不重" in CM.comment_loss({"跌停": "1 只", "炸板": "29 只"})
    assert CM.comment_loss("（未取）") == ""
