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


def cls_telegraph_df(limit: int = 2000, date=None) -> pd.DataFrame:
    """财联社电报（t_cls_telegraph）；date 给定时按 ts 当天过滤。"""
    try:
        df = store.load_df(_eng(), "t_cls_telegraph")
    except Exception:  # noqa: BLE001
        return pd.DataFrame()
    if df.empty:
        return df
    df = df.sort_values("ts", ascending=False).reset_index(drop=True)
    if date is not None:
        d = _iso(date)
        df = df[df["ts"].astype(str).str[:10] == d].reset_index(drop=True)
    return df.head(limit)


def index_daily_all() -> pd.DataFrame:
    """全部指数日K（t_index_daily），用于历史指数涨跌/基准。"""
    try:
        return store.load_df(_eng(), "t_index_daily")
    except Exception:  # noqa: BLE001
        return pd.DataFrame()


def amount_by_date(date):
    """全 A 当日成交额（元）：t_daily_bar(adjust=forward) 求和；库空返回 None。"""
    try:
        d = _iso(date)
        df = store.load_df(_eng(), "t_daily_bar",
                           "trade_date = :d AND adjust = 'forward'", {"d": d})
        if df is None or df.empty or "amount" not in df.columns:
            return None
        v = float(df["amount"].astype(float).sum())
        return v if v > 0 else None
    except Exception:  # noqa: BLE001
        return None


def fund_flow_df(date, kind: str = "", period=None) -> pd.DataFrame:
    """自建资金流快照（t_fund_flow_daily）；kind/period 留空=全部。"""
    try:
        d = _iso(date)
        where = "trade_date = :d"
        p = {"d": d}
        if kind:
            where += " AND kind = :k"
            p["k"] = kind
        if period is not None:
            where += " AND period = :p"
            p["p"] = int(period)
        return store.load_df(_eng(), "t_fund_flow_daily", where, p)
    except Exception:  # noqa: BLE001
        return pd.DataFrame()


def bars_recent(codes, end, n: int = 2, adjust: str = "forward") -> dict:
    """批量取多只股票「截至 end 的最后 n 根」日K → {code: [(date, high, close), …]}。

    用一条 `IN (...)` 查询完成（逐票查 1400 万行表会慢到爆）。
    """
    out: dict = {}
    cs = [str(c).zfill(6) for c in (codes or []) if str(c).strip()]
    if not cs:
        return out
    from sqlalchemy import text

    ph = ",".join(":c%d" % i for i in range(len(cs)))
    params = {("c%d" % i): c for i, c in enumerate(cs)}
    params["a"] = adjust
    params["e"] = _iso(end) if end else "2099-12-31"
    sql = text("SELECT code, trade_date, high, close FROM t_daily_bar "
               "WHERE code IN (%s) AND adjust = :a AND trade_date <= :e "
               "ORDER BY code, trade_date" % ph)
    try:
        with _eng().connect() as conn:
            rows = conn.execute(sql, params).fetchall()
    except Exception:  # noqa: BLE001
        return out
    for code, td, hi, cl in rows:
        try:
            out.setdefault(str(code).zfill(6), []).append(
                (td, None if hi is None else float(hi), None if cl is None else float(cl)))
        except (TypeError, ValueError):
            continue
    if n:
        out = {k: v[-n:] for k, v in out.items()}
    return out


def amount_map(codes, date) -> dict:
    """某日多只股票的成交额（元）→ {code: amount}（一条 IN 查询）。"""
    from sqlalchemy import text

    out: dict = {}
    cs = [str(c).zfill(6) for c in (codes or []) if str(c).strip()]
    if not cs:
        return out
    ph = ",".join(":c%d" % i for i in range(len(cs)))
    p = {("c%d" % i): c for i, c in enumerate(cs)}
    p["d"] = _iso(date)
    sql = text("SELECT code, amount FROM t_daily_bar "
               "WHERE trade_date = :d AND adjust = 'forward' AND code IN (%s)" % ph)
    try:
        with _eng().connect() as c:
            for code, amt in c.execute(sql, p).fetchall():
                try:
                    out[str(code).zfill(6)] = float(amt)
                except (TypeError, ValueError):
                    continue
    except Exception:  # noqa: BLE001
        return out
    return out


def prev_trade_date(date):
    """上一个交易日（t_trade_calendar）；无则 None。"""
    from sqlalchemy import text

    try:
        with _eng().connect() as c:
            r = c.execute(text("SELECT MAX(trade_date) FROM t_trade_calendar "
                               "WHERE trade_date < :d"), {"d": _iso(date)}).fetchone()
        return r[0] if r and r[0] else None
    except Exception:  # noqa: BLE001
        return None


def retrace_top(date, prev_date, top: int = 10) -> list:
    """**全市场**盘中回落 TopN：回落 = (最高 − 收盘) / 上一交易日收盘 × 100。

    一条 JOIN 覆盖全A（不局限主板/涨停池）；返回 [{代码, 最高涨幅%, 收盘涨幅%, 回落%}]。
    """
    from sqlalchemy import text

    if not date or not prev_date:
        return []
    sql = text(
        "SELECT a.code, b.close AS pc, a.high AS hi, a.close AS cl "
        "FROM t_daily_bar a "
        "JOIN t_daily_bar b ON b.code = a.code AND b.trade_date = :p AND b.adjust = 'forward' "
        "WHERE a.trade_date = :d AND a.adjust = 'forward' "
        "AND b.close > 0 AND a.high IS NOT NULL AND a.close IS NOT NULL")
    try:
        with _eng().connect() as c:
            rows = c.execute(sql, {"p": _iso(prev_date), "d": _iso(date)}).fetchall()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for code, pc, hi, cl in rows:
        try:
            pc, hi, cl = float(pc), float(hi), float(cl)
        except (TypeError, ValueError):
            continue
        if pc <= 0:
            continue
        mx = (hi / pc - 1) * 100
        cc2 = (cl / pc - 1) * 100
        out.append({"代码": str(code).zfill(6), "最大涨幅%": round(mx, 2),
                    "收盘涨幅%": round(cc2, 2), "回落%": round(mx - cc2, 2)})
    out.sort(key=lambda x: -x["回落%"])
    return out[:max(1, int(top))]


def sector_rank_rows(date, tag: str = "") -> pd.DataFrame:
    """某日板块涨幅排名（自建快照 t_sector_rank_daily）。"""
    try:
        d = _iso(date)
        where = "trade_date = :d"
        p = {"d": d}
        if tag:
            where += " AND tag = :t"
            p["t"] = tag
        return store.load_df(_eng(), "t_sector_rank_daily", where, p)
    except Exception:  # noqa: BLE001
        return pd.DataFrame()


def stock_fund_df(date, period=None, side: str = "") -> pd.DataFrame:
    """某日个股资金流快照（t_stock_fund_daily）。"""
    try:
        d = _iso(date)
        where = "trade_date = :d"
        p = {"d": d}
        if period is not None:
            where += " AND period = :p"
            p["p"] = int(period)
        if side:
            where += " AND side = :s"
            p["s"] = side
        return store.load_df(_eng(), "t_stock_fund_daily", where, p)
    except Exception:  # noqa: BLE001
        return pd.DataFrame()


def free_float_df(date) -> pd.DataFrame:
    """某日自由流通股本（t_free_float）。"""
    try:
        d = _iso(date)
        return store.load_df(_eng(), "t_free_float", "trade_date = :d", {"d": d})
    except Exception:  # noqa: BLE001
        return pd.DataFrame()
