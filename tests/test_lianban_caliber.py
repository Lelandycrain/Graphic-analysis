# -*- coding: utf-8 -*-
"""连板口径（v7.03）：必须从 zt_codes 逐日回溯，不能解析 high_days。"""
from src.factors.pool_temp import recompute_lianban


def test_lianban_from_codes_not_high_days():
    """11-27 实测：官方 29 家 / 6 板；旧 high_days 口径给 38 / 7。"""
    hist = [
        {"date": "20261124", "zt": 3, "zt_codes": ["000001", "000002", "000003"],
         "lianban": 9, "max_board": 9},
        {"date": "20261125", "zt": 3, "zt_codes": ["000001", "000002", "000004"],
         "lianban": 9, "max_board": 9},
        {"date": "20261126", "zt": 3, "zt_codes": ["000001", "000005", "000006"],
         "lianban": 9, "max_board": 9},
        {"date": "20261127", "zt": 3, "zt_codes": ["000001", "000005", "000007"],
         "lianban": 9, "max_board": 9},
    ]
    out = recompute_lianban(hist, ["20261124", "20261125", "20261126", "20261127"])
    # 000001: 4 连板；000005: 2 连板；000007: 首板 → 连板家数 2，最高 4
    assert out[-1]["max_board"] == 4
    assert out[-1]["lianban"] == 2
    assert out[-1]["lianban_legacy"] == 9          # 旧值留档
    assert out[-1]["max_board_legacy"] == 9


def test_gap_day_breaks_streak():
    """日历是交易日但当日无数据 → 连板链断开，不虚增。"""
    hist = [
        {"date": "20261124", "zt": 1, "zt_codes": ["000001"], "lianban": 1, "max_board": 1},
        # 11-25 缺数据
        {"date": "20261126", "zt": 1, "zt_codes": ["000001"], "lianban": 1, "max_board": 1},
    ]
    out = recompute_lianban(hist, ["20261124", "20261125", "20261126"])
    assert out[-1]["max_board"] == 1               # 断链 → 重新从 1 算
    assert out[-1]["lianban"] == 0


def test_zero_board_day_resets():
    """某日涨停池里没有该股 → 连板从 0 重新算（次日回到 1 板）。"""
    hist = [
        {"date": "20261124", "zt": 1, "zt_codes": ["000001"], "lianban": 1, "max_board": 1},
        {"date": "20261125", "zt": 1, "zt_codes": ["000002"], "lianban": 1, "max_board": 1},
        {"date": "20261126", "zt": 1, "zt_codes": ["000001"], "lianban": 1, "max_board": 1},
    ]
    out = recompute_lianban(hist, ["20261124", "20261125", "20261126"])
    assert out[-1]["max_board"] == 1
    assert out[-1]["lianban"] == 0


def test_high_days_parse_is_documented_as_legacy():
    """parse_pool_stats 仍按 high_days 出值（供对照），但 recompute 会覆盖它。"""
    from src.factors.pool_temp import parse_pool_stats

    payload = {"limit_up_count": {"today": {"num": 2, "history_num": 3, "open_num": 1}},
               "limit_down_count": {"today": {"num": 0}}}
    rows = [{"high_days": "4天3板"}, {"high_days": "首板"}]
    st = parse_pool_stats(payload, rows)
    assert st["zt"] == 2 and st["zb"] == 1
    assert st["max_board"] == 3          # 旧口径（累计板数）
    assert st["lianban"] == 1
