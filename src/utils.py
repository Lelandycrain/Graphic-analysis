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


def is_st(name: str) -> bool:
    """是否风险警示（ST / *ST）。

    ⚠️ 只认 ST/*ST；**不再把名称含「退」当作 ST**（原文：退市整理期股票不属于风险警示板 5% 口径，
    沪深交易所 2026 版《交易规则》均未对退市整理期股票单设 5%，其涨跌幅按板块 10%/20%，
    首日无涨跌幅限制 —— 见 `is_delisting()`）。
    """
    if not name:
        return False
    upper = str(name).upper().replace(" ", "")
    return "ST" in upper


def is_delisting(name: str) -> bool:
    """是否处于退市整理期（按名称含「退」粗判；首日需另传 `is_delisting_first_day`）。"""
    return bool(name) and ("退" in str(name))


def get_limit_pct(
    code: str,
    *,
    is_st: bool = False,
    listed_days: Optional[int] = None,
    name: str = "",
    is_delisting_first_day: bool = False,
    is_relisting_first_day: bool = False,
) -> float:
    """返回涨跌停幅度（小数；`nan` 表示**无涨跌幅限制**）。

    官方原文（docs/官方依据/原文/）：
      · 上交所 3.3.13：股票涨跌幅 10%；**无价格涨跌幅限制**的情形：
        (一) 首次公开发行上市后**前 5 个交易日**；(二) **进入退市整理期首个交易日**；
        (三) **退市后重新上市首个交易日**；(四) 本所认定的其他情形
      · 上交所 6.6：科创板 20%；深交所 3.3.x：主板 10%、创业板 20%；北交所 3.3.11：30%
      · 北交所 3.3.12：无限制情形 = 公开发行上市**首日**、退市整理期首日、其他

    ⚠️ 沪深主板 ST ±5% 出自《股票上市规则》/风险警示板管理办法，**不在交易规则原文**，
       故仍按 5% 处理（`is_st=True` 时），但依据待补（见 docs/官方依据/README.md）。
    """
    board = get_board(code)
    # ① 无涨跌幅限制（原文明确列举）
    if is_relisting_first_day or is_delisting_first_day:
        return float("nan")
    if listed_days is not None:
        free_days = {"star": 5, "chinext": 5, "sh_main": 5, "sz_main": 5, "bse": 1}.get(board, 0)
        if 0 <= listed_days < free_days:
            return float("nan")
    base = {
        "sh_main": 0.10,
        "sz_main": 0.10,
        "chinext": 0.20,
        "star": 0.20,
        "bse": 0.30,
    }.get(board, 0.10)
    # ② 风险警示（仅沪深主板 5%）；退市整理期不适用 ST 折扣
    st = bool(is_st)
    if not st and name:
        st = "ST" in str(name).upper().replace(" ", "")
    if st and board in ("sh_main", "sz_main") and not is_delisting(name):
        return 0.05
    return base
