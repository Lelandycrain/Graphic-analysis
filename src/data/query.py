# -*- coding: utf-8 -*-
"""库优先查询层：功能函数统一从这里读数据（纯库，无文件兜底）。

替代 compat（compat 曾「库优先+旧文件兜底」，属过渡层）。query 只查表：
  · 旧消费结构（pool_history list / fin_metrics dict / pe DataFrame / 全A名称）——供现有逻辑复用；
  · 新 DataFrame 查询（按数据域）——供新代码直接消费。
"""
from __future__ import annotations

import pandas as pd

from . import db, store


def _eng():
    return db.get_engine()


def _ds(v) -> str:
    return v.strftime("%Y%m%d") if hasattr(v, "strftime") else str(v).replace("-", "")


def _iso(d) -> str:
    s = _ds(d)
    return "%s-%s-%s" % (s[:4], s[4:6], s[6:8])


# ==================== 旧消费结构（纯库） ====================
def pool_history_list(kind: str = "ths"):
    """池历史 list（date/zt/zb/dt/seal_rate/max_board/lianban/zt_codes…）——纯库，无文件兜底。"""
    stat = store.load_df(_eng(), "t_limit_up_stat")
    if stat.empty:
        return []
    pool = store.load_df(_eng(), "t_limit_up_pool")
    by_date = {}
    if not pool.empty:
        for code, td in zip(pool["code"], pool["trade_date"]):
            by_date.setdefault(_ds(td), []).append(code)
    out = []
    for _, r in stat.iterrows():
        ds = _ds(r["trade_date"])
        out.append({"date": ds, "zt": r.get("zt_count"), "zb": r.get("zb_count"),
                    "dt": r.get("dt_count"), "seal_rate": r.get("seal_rate"),
                    "zhaban_rate": None, "max_board": r.get("max_board"),
                    "lianban": r.get("lianban_count"), "zt_codes": by_date.get(ds, [])})
    return out


def fin_metrics_dict():
    """{code: {fin: {period, 指标…}}}——纯库（t_financial_indicator）。"""
    df = store.load_df(_eng(), "t_financial_indicator")
    if df.empty:
        return {}
    out = {}
    for _, r in df.iterrows():
        code = r["code"]
        fin = out.setdefault(code, {}).setdefault("fin", {})
        fin["period"] = r["report"]
        val = r.get("value_num")
        fin[r["indicator"]] = val if pd.notna(val) else r.get("value_str")
    return out


def pe_history_df() -> pd.DataFrame:
    """DataFrame(date, code, pe_ttm, pb)——纯库（t_valuation_snapshot）。"""
    df = store.load_df(_eng(), "t_valuation_snapshot")
    if df.empty:
        return pd.DataFrame(columns=["date", "code", "pe_ttm", "pb"])
    d = df.rename(columns={"trade_date": "date", "pb_mrq": "pb"})
    d = d[["date", "code", "pe_ttm", "pb"]].copy()
    d["date"] = d["date"].astype(str).str.replace("-", "")
    return d


def all_a_names_list():
    """[[code, name], ...]——纯库（t_sec_info）。"""
    df = store.load_df(_eng(), "t_sec_info")
    if df.empty:
        return []
    return [[r["code"], r["name"]] for _, r in df.iterrows() if r.get("name")]


# ==================== 新 DataFrame 查询（库优先 + interface 兜底） ====================
def _ensure(item: str, date) -> None:
    """库缺时用 repo.get_data 现场取数入库（库优先、接口兜底）。"""
    try:
        from . import repo
        if item in repo.DATA_ITEMS:
            repo.get_data(item, date)
    except Exception:  # noqa: BLE001
        pass


def _q(table: str, where: str, params: dict, item: str = "", date=None) -> pd.DataFrame:
    df = store.load_df(_eng(), table, where, params)
    if df.empty and item:
        _ensure(item, date if date is not None else params.get("d"))
        df = store.load_df(_eng(), table, where, params)
    return df


def limit_up_pool_df(date) -> pd.DataFrame:
    return _q("t_limit_up_pool", "trade_date = :d", {"d": _iso(date)}, "limit_up_pool", date)


def limit_down_pool_df(date) -> pd.DataFrame:
    return _q("t_limit_down_pool", "trade_date = :d", {"d": _iso(date)}, "limit_down_pool", date)


def limit_break_pool_df(date) -> pd.DataFrame:
    return _q("t_limit_break_pool", "trade_date = :d", {"d": _iso(date)}, "limit_break_pool", date)


def limit_up_stat_df(date="") -> pd.DataFrame:
    if date:
        return _q("t_limit_up_stat", "trade_date = :d", {"d": _iso(date)}, "limit_up_stat", date)
    return store.load_df(_eng(), "t_limit_up_stat")


def dragon_tiger_df(date) -> pd.DataFrame:
    return _q("t_dragon_tiger", "trade_date = :d", {"d": _iso(date)}, "dragon_tiger", date)


def daily_snapshot_df(date) -> pd.DataFrame:
    return _q("t_daily_snapshot", "trade_date = :d", {"d": _iso(date)}, "daily_snapshot", date)


def valuation_snapshot_df(date) -> pd.DataFrame:
    return _q("t_valuation_snapshot", "trade_date = :d", {"d": _iso(date)}, "valuation_snapshot", date)


def daily_bar_df(code: str, start: str = "", end: str = "", adjust: str = "forward") -> pd.DataFrame:
    where = "code = :c AND adjust = :a"
    p = {"c": str(code).zfill(6), "a": adjust}
    if start:
        where += " AND trade_date >= :s"
        p["s"] = _iso(start)
    if end:
        where += " AND trade_date <= :e"
        p["e"] = _iso(end)
    df = store.load_df(_eng(), "t_daily_bar", where, p)
    return df.sort_values("trade_date").reset_index(drop=True)


def sector_map_df(type_: str = "") -> pd.DataFrame:
    """个股→板块映射（type_ 留空=全部；industry/concept/region）。库：t_stock_sector_map。"""
    where = "type = :t" if type_ else ""
    return store.load_df(_eng(), "t_stock_sector_map", where, {"t": type_} if type_ else {})


def sector_constituent_df(sector_code: str = "") -> pd.DataFrame:
    """板块成分股（sector_code 留空=全部）。库：t_sector_constituent。"""
    where = "sector_code = :s" if sector_code else ""
    return store.load_df(_eng(), "t_sector_constituent", where, {"s": sector_code} if sector_code else {})


def news_flash_df(limit: int = 200, date=None) -> pd.DataFrame:
    df = store.load_df(_eng(), "t_news_flash")
    if df.empty:
        return df
    df = df.sort_values("create_time", ascending=False).reset_index(drop=True)
    if date is not None:
        d = _iso(date)
        df = df[df["create_time"].astype(str).str[:10] == d].reset_index(drop=True)
    return df.head(limit)
