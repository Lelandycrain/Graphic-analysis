"""通用工具：板块识别、基准指数映射、代码规范化。"""
from __future__ import annotations

from typing import Optional

from src.config import (
    BENCHMARK_EXCHANGE,
    BOARD_NAMES,
    DEVIATION_BENCHMARK,
)


def normalize_code(code: str) -> str:
    """把 '000002.SZ' / 'sh600000' / '600000' 统一为 6 位数字代码。"""
    if code is None:
        return ""
    s = str(code).strip().upper()
    if "." in s:  # 000002.SZ / 600000.SH
        s = s.split(".")[0]
    for prefix in ("SH", "SZ", "BJ"):
        if s.startswith(prefix):
            s = s[len(prefix):]
    s = "".join(ch for ch in s if ch.isdigit())
    if len(s) > 6:
        s = s[-6:]
    return s.zfill(6) if s else ""


def get_board(code: str) -> str:
    """根据股票代码判断所属板块。

    返回: sh_main / sz_main / chinext / star / bse / unknown
    """
    c = normalize_code(code)
    if not c:
        return "unknown"
    if c.startswith(("688", "689")):
        return "star"
    if c.startswith(("300", "301", "302")):
        return "chinext"
    # 北交所：43/83/87/88/92 开头
    if c.startswith(("43", "83", "87", "88", "92")):
        return "bse"
    # 沪市主板（含原中小板并入）
    if c.startswith(("600", "601", "603", "605")):
        return "sh_main"
    # 深市主板（000/001/002/003）
    if c.startswith(("000", "001", "002", "003")):
        return "sz_main"
    return "unknown"


def get_board_name(code: str) -> str:
    """返回板块中文名。"""
    return BOARD_NAMES.get(get_board(code), "未知")


def get_benchmark_index(code: str) -> str:
    """返回个股对应的偏离值基准指数（6 位代码）。"""
    return DEVIATION_BENCHMARK.get(get_board(code), "")


def get_benchmark_with_exchange(code: str) -> Optional[str]:
    """返回 akshare 风格指数代码，如 sh000002 / sz399107 / bj899050。"""
    board = get_board(code)
    idx = DEVIATION_BENCHMARK.get(board)
    if not idx:
        return None
    exchange = BENCHMARK_EXCHANGE.get(board, "")
    return f"{exchange}{idx}"


def to_sina_symbol(code: str) -> str:
    """转换为新浪风格代码，如 sh600000 / sz000001 / bj830799。"""
    c = normalize_code(code)
    board = get_board(c)
    if board in ("sh_main", "star"):
        return f"sh{c}"
    if board == "bse":
        return f"bj{c}"
    return f"sz{c}"


def get_limit_pct(code: str, *, is_st: bool = False, listed_days: Optional[int] = None) -> float:
    """返回涨跌停幅度。

    默认行为与旧版一致（不含 ST、不考虑新股）。
    可选口径（[硬约束]，以交易所最新规则为准）：
        is_st=True            : 沪深主板 ST/*ST -> 5%（创业板/科创板 ST 仍为 20%）
        listed_days=<int>     : 新股上市前 N 个交易日**无涨跌幅限制** -> 返回 nan
    """
    board = get_board(code)
    if listed_days is not None:
        free_days = {"star": 5, "chinext": 5, "sh_main": 5, "sz_main": 5, "bse": 1}.get(board, 0)
        if 0 <= listed_days < free_days:
            return float("nan")
    if is_st and board in ("sh_main", "sz_main"):
        return 0.05
    return {
        "sh_main": 0.10,
        "sz_main": 0.10,
        "chinext": 0.20,
        "star": 0.20,
        "bse": 0.30,
    }.get(board, 0.10)


def is_st(name: str) -> bool:
    """判断是否 ST/*ST 股票（按名称）。"""
    if not name:
        return False
    upper = str(name).upper().replace(" ", "")
    return ("ST" in upper) or ("退" in str(name))
