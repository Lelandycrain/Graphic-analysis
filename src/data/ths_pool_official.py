# -*- coding: utf-8 -*-
"""把官方 API 的涨跌停/炸板数据**适配成网页池的行结构**（v7.06）。

目的：`run_review_ths.py` 只认「网页池/东财池」的字段名，改用官方源时不想重写整个报告。
      适配器负责 **字段映射 + 缺失字段显式标 None**，绝不编造数值。

官方 → 网页池字段映射：
    涨停：ticker→code, name, continue_day_cnt/text→high_days（"N天N板"/"首板"）,
          limit_up_time("HH:MM")→first_limit_up_time, seal_money→order_amount,
          limit_up_reason→reason_type, open_times→open_num,
          **turnover_rate=None（官方池无此字段）**, limit_up_type="-"（官方无此字段）
    炸板：ticker→c, name→n, open_times→zbc, first_seal_time→fbt,
          **fund=None（官方无封单额）**, 另附 turnover 供展示
    跌停：ticker→c, name→n, turnover_ratio_pct→hs, first_limit_time→fbt
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple


def _hhmm(v: Any) -> Optional[str]:
    s = str(v or "").strip()
    return s if len(s) == 5 and s[2] == ":" else None


def zt_rows(date: str) -> Tuple[List[Dict[str, Any]], int, Dict[str, Any]]:
    """官方涨停池 → (网页池形状的行, 条数, 仿 payload 的聚合)。

    payload 用 `limit_up_statistics` 补齐（`num/history_num/open_num`），
    取不到就用池子条数兜底，并显式标注 `_agg="none"`。
    """
    from src.data import hithink as H

    up = H.limit_up_pool(date)
    rows: List[Dict[str, Any]] = []
    for x in up:
        cnt = x.get("continue_day_cnt")
        cnt = int(cnt) if str(cnt).isdigit() else 1
        hd = x.get("continue_day_text") or ("首板" if cnt <= 1 else "%d天%d板" % (cnt, cnt))
        rows.append({
            "code": str(x.get("ticker") or "").zfill(6),
            "name": x.get("name") or "",
            "high_days": hd,
            "limit_up_type": "-",                       # 官方无此字段
            "first_limit_up_time": _hhmm(x.get("limit_up_time")),
            "order_amount": float(x.get("seal_money") or 0.0),
            "turnover_rate": None,                      # 官方池无换手率
            "reason_type": x.get("limit_up_reason") or "",
            "open_num": int(x.get("open_times") or 0),
            "_is_st": bool(x.get("is_st")),
            "_cnt": cnt,
            "_max_seal": float(x.get("max_seal_money") or 0.0),
        })
    payload: Dict[str, Any] = {"_source": "hithink"}
    # ST 单列（历史口径：本项目涨停池不含 ST，与同花顺「涨停统计 413」一致）
    _st = [r for r in rows if r.get("_is_st")]
    rows = [r for r in rows if not r.get("_is_st")]
    payload["_st_n"] = len(_st)
    try:
        st = H.limit_up_statistics(date)
        payload["limit_up_count"] = {"today": {
            "num": st.get("limit_up_stock_count"),
            "history_num": st.get("touched_limit_up_stock_count"),
            "open_num": st.get("open_stock_count"),
        }}
        payload["limit_down_count"] = {}
        payload["_agg"] = "statistics"
        payload["_stat_num"] = st.get("limit_up_stock_count")
    except Exception:  # noqa: BLE001
        payload["_agg"] = "none"
    return rows, len(rows), payload


def zb_rows(date: str) -> Tuple[List[Dict[str, Any]], int]:
    """官方炸板池 → 东财池形状（`c/n/zbc/fbt`），另附 turnover。"""
    from src.data import hithink as H

    br = H.limit_break_pool(date)
    rows = [{
        "c": str(x.get("ticker") or "").zfill(6),
        "n": x.get("name") or "",
        "zbc": int(x.get("open_times") or 0),
        "fbt": _hhmm(x.get("first_seal_time")),
        "fund": None,                                   # 官方无封单额（不编造）
        "turnover": float(x.get("turnover") or 0.0),
        "hs": x.get("turnover_ratio_pct"),
        "pct": x.get("price_change_ratio_pct"),
    } for x in br]
    return rows, len(rows)


def dt_rows(date: str) -> Tuple[List[Dict[str, Any]], int]:
    """官方跌停池 → 东财池形状。"""
    from src.data import hithink as H

    dn = H.limit_down_pool(date)
    rows = [{
        "c": str(x.get("ticker") or "").zfill(6),
        "n": x.get("name") or "",
        "fbt": _hhmm(x.get("first_limit_time")),
        "hs": x.get("turnover_ratio_pct"),
        "pct": x.get("price_change_ratio_pct"),
    } for x in dn]
    return rows, len(rows)
