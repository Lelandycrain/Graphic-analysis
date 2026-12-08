# -*- coding: utf-8 -*-
"""库优先、接口兜底的统一取数入口 + 取数状态机 + 启动补齐（第 6/7 步）。

用法：
    from src.data import repo
    df, src = repo.get_data("limit_up_pool", "20261128")   # 库命中返回 ('db')
    repo.startup_backfill()                                 # 启动补齐 pending/missing
新增数据项：用 register(name, table, unique, fetch, transform) 注册即可。
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Any, Callable, Dict, List, Optional

import pandas as pd
from sqlalchemy import text

from . import db, store
from .hithink import pools, dragon_tiger, hot_anomaly, news as news_mod
from .hithink import prices, meta as meta_mod, index as index_mod
from .hithink import financials_batch, adjustment_factors
from .hithink import ipo_calendar as ipo_cal, application_list as hk_app_list, calendar_list as hk_cal_list
from .hithink import futures as fut, options as opt

DATA_ITEMS: Dict[str, dict] = {}


def register(name: str, table: str, unique: tuple, fetch: Callable,
             transform: Callable, realtime: bool = False) -> None:
    DATA_ITEMS[name] = dict(table=table, unique=tuple(unique), fetch=fetch,
                            transform=transform, realtime=realtime)


def _norm_date(d) -> dt.date:
    if isinstance(d, dt.datetime):
        return d.date()
    if isinstance(d, dt.date):
        return d
    s = str(d).replace("-", "")
    return dt.datetime.strptime(s[:8], "%Y%m%d").date()


def _code(r: dict) -> str:
    c = r.get("ticker") or r.get("thscode") or r.get("code") or ""
    return str(c).split(".")[0].zfill(6)


def _pick(r: dict, *keys):
    for k in keys:
        if r.get(k) is not None:
            return r.get(k)
    return None


# ================= 数据项注册（示例：涨停池 / 龙虎榜） =================
def _t_limit_up_pool(d, rows):
    out = []
    for r in rows:
        out.append({
            "trade_date": d, "code": _code(r), "name": r.get("name"),
            "limit_up_time": _pick(r, "limit_up_time", "first_limit_time"),
            "limit_up_reason": _pick(r, "limit_up_reason", "reason"),
            "continue_day_cnt": _pick(r, "continue_day_cnt"),
            "seal_money": _pick(r, "seal_money"), "max_seal_money": _pick(r, "max_seal_money"),
            "open_times": _pick(r, "open_times"),
            "is_st": 1 if r.get("is_st") else 0, "is_new": 1 if r.get("is_new") else 0,
            "turnover_pct": _pick(r, "turnover_ratio_pct", "turnover_pct", "turnover", "turnoverRate"), "source": "ths",
        })
    return pd.DataFrame(out)


register("limit_up_pool", "t_limit_up_pool", ("trade_date", "code"),
         lambda d: pools.limit_up_pool(d), _t_limit_up_pool)


def _t_dragon_tiger(d, data):
    items = (data or {}).get("stock_items") or []
    out = []
    for r in items:
        conc = r.get("concept_list") or []
        reason = "、".join(str(c.get("name") or "") for c in conc[:3]
                           if isinstance(c, dict) and c.get("name"))
        chg = r.get("change")
        try:
            chg = float(chg) * 100 if chg is not None else None   # 小数 → 百分数
        except (TypeError, ValueError):
            chg = None
        out.append({
            "trade_date": d, "code": _code(r), "name": r.get("name"), "board_type": "all",
            "change_pct": chg,
            "net_buy_amount": _pick(r, "net_value", "net_buy_amount", "net_amount"),
            "buy_amount": _pick(r, "buy_value", "buy_amount"),
            "sell_amount": _pick(r, "sell_value", "sell_amount"),
            "reason": (reason or "")[:128] or None, "source": "ths",
        })
    return pd.DataFrame(out)


register("dragon_tiger", "t_dragon_tiger", ("trade_date", "code", "board_type", "reason"),
         lambda d: dragon_tiger(d), _t_dragon_tiger)


def _t_limit_down_pool(d, rows):
    out = [{
        "trade_date": d, "code": _code(r), "name": r.get("name"),
        "first_limit_time": _pick(r, "first_limit_time"),
        "last_limit_time": _pick(r, "last_limit_time"),
        "turnover_pct": _pick(r, "turnover_ratio_pct", "turnover_pct"), "source": "ths",
    } for r in rows]
    return pd.DataFrame(out)


register("limit_down_pool", "t_limit_down_pool", ("trade_date", "code"),
         lambda d: pools.limit_down_pool(d), _t_limit_down_pool)


def _t_limit_break_pool(d, rows):
    out = [{
        "trade_date": d, "code": _code(r), "name": r.get("name"),
        "open_times": _pick(r, "open_times"),
        "first_seal_time": _pick(r, "first_seal_time"),
        "turnover_pct": _pick(r, "turnover_ratio_pct", "turnover_pct"), "source": "ths",
    } for r in rows]
    return pd.DataFrame(out)


register("limit_break_pool", "t_limit_break_pool", ("trade_date", "code"),
         lambda d: pools.limit_break_pool(d), _t_limit_break_pool)


def _t_limit_up_stat(d, data):
    data = data or {}
    # 官方 limit-up-statistics 返回嵌套字段：limit_up_stock_count / open_stock_count /
    # touched_limit_up_stock_count / exact_boards / page_boards（旧代码只认顶层 key → 全空）。
    exact = data.get("exact_boards") or []
    _lb = 0
    _mb = None
    for b in exact:
        try:
            bn = int(b.get("board_num") or 0)
            sc = int(b.get("stock_count") or 0)
        except (TypeError, ValueError):
            continue
        if bn >= 2:
            _lb += sc
        if _mb is None or bn > _mb:
            _mb = bn
    row = {
        "trade_date": d,
        "seal_rate": _pick(data, "seal_rate", "sealRatio"),
        "open_count": _pick(data, "open_stock_count", "open_count", "openNum"),
        "max_board": _pick(data, "max_board", "maxBoard") or _mb,
        "lianban_count": _pick(data, "lianban_count", "lianbanNum") or (_lb or None),
        "zt_count": _pick(data, "limit_up_stock_count", "limit_up_count", "zt_count"),
        "dt_count": _pick(data, "limit_down_stock_count", "limit_down_count", "dt_count"),
        "zb_count": _pick(data, "open_stock_count", "open_count", "zb_count"),
        "detail_json": json.dumps(data, ensure_ascii=False),
        "source": "ths",
    }
    return pd.DataFrame([row])


register("limit_up_stat", "t_limit_up_stat", ("trade_date",),
         lambda d: pools.limit_up_statistics(d), _t_limit_up_stat)


# ================= 行情 / 估值（全 A） =================
def _all_codes():
    try:
        df = store.load_df(_engine(), "t_sec_info")
        if not df.empty:
            return df["code"].tolist()
    except Exception:  # noqa: BLE001
        pass
    return [c.split(".")[0] for c in meta_mod.all_a_share_codes()]


def _t_daily_snapshot(d, items):
    out = [{
        "trade_date": d, "code": _code(r),
        "open": _pick(r, "open", "open_price"), "high": _pick(r, "high", "high_price"),
        "low": _pick(r, "low", "low_price"), "close": _pick(r, "close", "close_price"),
        "prev_close": _pick(r, "prev_close", "preClose"),
        "pct_chg": _pick(r, "pct_chg", "change_pct"),
        "volume": _pick(r, "volume"), "amount": _pick(r, "amount", "turnover"),
        "turnover_pct": _pick(r, "turnover_pct", "turnoverRatio"),
        "float_mktcap": _pick(r, "float_mktcap", "floatMarketValue"),
        "total_mktcap": _pick(r, "total_mktcap", "totalMarketValue"),
        "source": "ths",
    } for r in items]
    return pd.DataFrame(out)


def _fetch_snapshot(d):
    return list(prices.snapshot(_all_codes()).values())


register("daily_snapshot", "t_daily_snapshot", ("trade_date", "code"),
         _fetch_snapshot, _t_daily_snapshot)


def _t_valuation(d, items):
    out = [{
        "trade_date": d, "code": _code(r),
        "pe_ttm": _pick(r, "pe_ttm"), "pe_mrq": _pick(r, "pe_mrq"),
        "pb_mrq": _pick(r, "pb_mrq"), "ps_ttm": _pick(r, "ps_ttm"),
        "pcf_ttm": _pick(r, "pcf_ttm"), "source": "ths",
    } for r in items]
    return pd.DataFrame(out)


def _fetch_valuation(d):
    return list(prices.valuations(_all_codes()).values())


register("valuation_snapshot", "t_valuation_snapshot", ("trade_date", "code"),
         _fetch_valuation, _t_valuation)


# ================= 热榜 / 异动 / 监控 =================
def _t_hot_rank(d, rows):
    out = [{
        "trade_date": d, "code": _code(r), "name": r.get("name"), "rank_type": "hot",
        "rank_no": _pick(r, "rank", "rank_no", "rankNo"),
        "heat": _pick(r, "heat", "hot_value", "hotValue"), "source": "ths",
    } for r in rows]
    return pd.DataFrame(out)


register("hot_rank", "t_hot_rank", ("trade_date", "code", "rank_type"),
         lambda d: hot_anomaly.hot_stock_history(d), _t_hot_rank)


def _t_anomaly(d, rows):
    out = []
    for r in rows:
        kw = _pick(r, "keyword_list", "keywords")
        out.append({
            "trade_date": d, "code": _code(r), "name": r.get("name"),
            "tag_name": _pick(r, "tag_name", "tagName"),
            "analysis_content": _pick(r, "analysis_content", "content"),
            "keyword_list": json.dumps(kw, ensure_ascii=False) if kw else None,
            "source": "ths",
        })
    return pd.DataFrame(out)


register("anomaly", "t_anomaly", ("trade_date", "code", "tag_name"),
         lambda d: hot_anomaly.anomaly_analysis_list(), _t_anomaly, realtime=True)


def _t_abnormal_monitor(d, rows):
    out = [{
        "trade_date": d, "code": _code(r), "name": r.get("name"),
        "monitor_type": _pick(r, "monitor_type"), "monitor_label": _pick(r, "monitor_label"),
        "start_date": _pick(r, "start_date"), "end_date": _pick(r, "end_date"), "source": "ths",
    } for r in rows]
    return pd.DataFrame(out)


register("abnormal_monitor", "t_abnormal_monitor", ("trade_date", "code", "monitor_type"),
         lambda d: hot_anomaly.abnormal_monitor("current"), _t_abnormal_monitor)


# ================= 资讯（快讯，增量） =================
def _t_news_flash(d, items):
    out = []
    for r in items:
        nid = str(r.get("id") or r.get("seq") or "")
        if not nid:
            continue
        ts = r.get("create_time_ms")
        tags = r.get("tags") or []
        out.append({
            "news_id": nid,
            "tag_id": tags[0].get("id") if tags else None,
            "title": r.get("title"), "summary": r.get("summary"),
            "create_time_ms": ts,
            "create_time": dt.datetime.fromtimestamp(ts / 1000) if ts else None,
            "encoded_url": r.get("encoded_url"), "source": "ths",
        })
    return pd.DataFrame(out)


register("news_flash", "t_news_flash", ("news_id",),
         lambda d: news_mod.news_flash(21103, "0"), _t_news_flash)


# ================= 板块目录（全量） =================
def _fetch_sector_catalog(d):
    out = []
    for tag in ("cn_concept", "industry", "region", "tszs"):
        try:
            items = index_mod.index_catalog(tag)
        except Exception:  # noqa: BLE001
            continue
        for r in items:
            r["_tag"] = tag
        out += items
    return out


def _t_sector_catalog(d, rows):
    out = [{
        "sector_code": _pick(r, "thscode", "code", "index_code"),
        "name": r.get("name"), "tag": r.get("_tag"), "source": "ths",
    } for r in rows]
    return pd.DataFrame(out)


register("sector_catalog", "t_sector_catalog", ("sector_code", "tag"),
         _fetch_sector_catalog, _t_sector_catalog)


# ================= 基本面：财务报表三表（全 A，批量） =================
def _ms_to_date(v):
    if isinstance(v, (int, float)) and v and v > 1e12:
        return dt.datetime.fromtimestamp(v / 1000).date()
    return v


def _fetch_financial_statement(d):
    codes = _all_codes()
    out = []
    for kind in ("income", "balance", "cashflow"):
        try:
            batch = financials_batch(kind, codes, period="quarterly", limit=1)
        except Exception:  # noqa: BLE001
            continue
        for ticker, rows in batch.items():
            for r in rows:
                r = dict(r)
                r["_kind"] = kind
                r["_ticker"] = ticker
                out.append(r)
    return out


def _t_financial_statement(d, rows):
    out = []
    for r in rows:
        out.append({
            "code": r.get("_ticker") or _code(r),
            "report_date": _ms_to_date(_pick(r, "report_date_ms", "period_end_ms", "report_date")),
            "statement_type": r.get("_kind"),
            "fiscal_year": _pick(r, "fiscal_year"),
            "fiscal_period": _pick(r, "fiscal_period"),
            "operating_income": _pick(r, "operating_income"),
            "net_profit": _pick(r, "net_profit"),
            "parent_holder_net_profit": _pick(r, "parent_holder_net_profit"),
            "total_assets": _pick(r, "total_assets"),
            "total_liabilities": _pick(r, "total_liabilities"),
            "raw_json": json.dumps({k: v for k, v in r.items() if not k.startswith("_")},
                                   ensure_ascii=False),
            "source": "ths",
        })
    return pd.DataFrame(out)


register("financial_statement", "t_financial_statement",
         ("code", "report_date", "statement_type"),
         _fetch_financial_statement, _t_financial_statement)


# ================= 基本面：除复权事件流（逐股） =================
def _fetch_corporate_action(d):
    out = []
    for c in _all_codes():
        try:
            data = adjustment_factors(c)
        except Exception:  # noqa: BLE001
            continue
        for r in (data or {}).get("item") or []:
            r = dict(r)
            r["_code"] = c
            out.append(r)
    return out


def _t_corporate_action(d, rows):
    out = []
    for r in rows:
        div = _pick(r, "dividend_per_share")
        bonus = _pick(r, "per_share_bonus")
        atype = "分红" if div else ("送股" if bonus else "复权")
        out.append({
            "code": r.get("_code"), "ex_date": _ms_to_date(_pick(r, "ex_date_ms")),
            "action_type": atype,
            "detail_json": json.dumps({k: v for k, v in r.items() if not k.startswith("_")},
                                      ensure_ascii=False),
            "source": "ths",
        })
    return pd.DataFrame(out)


register("corporate_action", "t_corporate_action", ("code", "ex_date", "action_type"),
         _fetch_corporate_action, _t_corporate_action)


# ================= 基础字典：证券代码表 =================
def _fetch_all_tickers():
    out, off = [], 0
    while True:
        items = meta_mod.tickers_list("a-share", limit=10000, offset=off)
        if not items:
            break
        out += items
        if len(items) < 10000:
            break
        off += 10000
    return out


def _t_sec_info(d, rows):
    out = []
    for r in rows:
        code = _code(r)
        if not code:
            continue
        name = r.get("name") or ""
        thscode = r.get("thscode") or ""
        market = thscode.split(".")[-1] if "." in thscode else None
        out.append({"code": code, "name": name, "market": market, "board": None,
                    "list_date": None, "is_st": 1 if "ST" in name.upper() else 0,
                    "delisted": 0, "source": "ths"})
    return pd.DataFrame(out)


register("sec_info", "t_sec_info", ("code",), _fetch_all_tickers, _t_sec_info)


# ================= 基础字典：交易日历 =================
def _fetch_trade_calendar(d):
    rows = []
    for x in meta_mod.trading_days() or []:
        if not x:
            continue
        try:
            td = dt.datetime.strptime(str(x).replace("-", "")[:8], "%Y%m%d").date()
        except Exception:  # noqa: BLE001
            continue
        rows.append({"trade_date": td, "is_open": 1, "source": "ths"})
    return rows


register("trade_calendar", "t_trade_calendar", ("trade_date",),
         _fetch_trade_calendar, lambda d, rows: pd.DataFrame(rows))


# ================= 基础字典：板块成分（每日快照） =================
def _fetch_sector_constituent(d):
    sectors = []
    try:
        df = store.load_df(_engine(), "t_sector_catalog")
        if not df.empty:
            sectors = df["sector_code"].dropna().unique().tolist()
    except Exception:  # noqa: BLE001
        pass
    if not sectors:
        for tag in ("cn_concept", "industry", "region", "tszs"):
            try:
                sectors += [_pick(r, "thscode", "code", "index_code")
                            for r in index_mod.index_catalog(tag)]
            except Exception:  # noqa: BLE001
                continue
    out = []
    for sc in [s for s in sectors if s]:
        try:
            items = index_mod.index_constituents(sc)
        except Exception:  # noqa: BLE001
            continue
        for r in items:
            r = dict(r)
            r["_sector"] = sc
            out.append(r)
    return out


def _t_sector_constituent(d, rows):
    out = [{"trade_date": d, "sector_code": r.get("_sector"),
            "code": _code(r), "source": "ths"} for r in rows if _code(r)]
    return pd.DataFrame(out)


register("sector_constituent", "t_sector_constituent", ("trade_date", "sector_code", "code"),
         _fetch_sector_constituent, _t_sector_constituent)


# ================= 基础字典：个股板块反查 =================
def _fetch_stock_sector_map(d):
    memberships = index_mod.sector_memberships(_all_codes())
    out = []
    for ticker, idx_list in memberships.items():
        for it in idx_list:
            out.append({"code": ticker,
                        "sector_code": _pick(it, "thscode", "code"),
                        "type": it.get("type")})
    return out


def _t_stock_sector_map(d, rows):
    out = [{"code": r.get("code"), "sector_code": r.get("sector_code"),
            "type": r.get("type"), "source": "ths"} for r in rows if r.get("sector_code")]
    return pd.DataFrame(out)


register("stock_sector_map", "t_stock_sector_map", ("code", "sector_code", "type"),
         _fetch_stock_sector_map, _t_stock_sector_map)


# ================= 指数日K =================
# 注意：必须带交易所后缀——000001 作为「股票」是平安银行(.SZ)，作为「指数」是上证(.SH)
_INDEX_CODES = ("000001.SH", "399001.SZ", "399006.SZ", "000300.SH",
                "000002.SH", "399107.SZ", "899050.BJ", "399102.SZ", "000688.SH")


def _fetch_index_daily(d):
    out = []
    for code in _INDEX_CODES:
        try:
            rows = prices.index_history(code, d, d, adjust="none")
        except Exception:  # noqa: BLE001
            continue
        for r in rows:
            r = dict(r)
            r["_code"] = str(code).split(".")[0]
            out.append(r)
    return out


def _t_index_daily(d, rows):
    out = []
    for r in rows:
        ts = _pick(r, "timestamp", "date_ms")
        td = _ms_to_date(ts) if ts else d
        out.append({
            "trade_date": td, "index_code": r.get("_code"), "adjust": "none",
            "open": _pick(r, "open_price", "open"), "high": _pick(r, "high_price", "high"),
            "low": _pick(r, "low_price", "low"), "close": _pick(r, "close_price", "close"),
            "volume": _pick(r, "volume"), "amount": _pick(r, "turnover", "amount"),
            "source": "ths",
        })
    return pd.DataFrame(out)


register("index_daily", "t_index_daily", ("trade_date", "index_code", "adjust"),
         _fetch_index_daily, _t_index_daily)


# ================= 集合竞价快照（实时） =================
_IDX_ENSURE_DONE: set = set()


def ensure_index_day(d) -> int:
    """补某**日**的 9 个指数（库缺才取一次并入库）；返回入库行数（0=无需/失败）。

    同进程内同一天只尝试一次（避免历史报告重复打网络）。
    """
    key = str(d)
    if key in _IDX_ENSURE_DONE:
        return 0
    _IDX_ENSURE_DONE.add(key)
    try:
        day = _norm_date(d)
        df = store.load_df(_engine(), "t_index_daily", "trade_date = :d", {"d": day})
        if df is not None and not df.empty and len(df) >= len(_INDEX_CODES):
            return 0
    except Exception:  # noqa: BLE001
        day = _norm_date(d)
    try:
        rows = _fetch_index_daily(day)
        df = _t_index_daily(day, rows)
        if df is None or df.empty:
            return 0
        return int(store.upsert_df(_engine(), "t_index_daily", df,
                                   ("trade_date", "index_code", "adjust")) or 0)
    except Exception:  # noqa: BLE001
        return 0


# 仅「当日实时」可得、不能写入历史日期的数据项（防止把"今天"的数据记到历史日）
LIVE_ONLY = {"auction_snapshot", "anomaly", "skyrocket", "stock_fund", "sector_rank"}


def _auction_codes(d) -> List[str]:
    """竞价快照的观察集（有界）：当日涨停池∪热榜；为空则取上一交易日涨停池。"""
    codes = set()
    for tbl in ("t_limit_up_pool", "t_hot_rank"):
        try:
            df = store.load_df(_engine(), tbl, "trade_date = :d", {"d": d})
            if df is not None and not df.empty and "code" in df.columns:
                codes |= {str(c).zfill(6) for c in df["code"].tolist()}
        except Exception:  # noqa: BLE001
            continue
    if not codes:
        try:
            df = store.load_df(_engine(), "t_limit_up_pool")
            if df is not None and not df.empty:
                prev = max(df["trade_date"])
                sub = df[df["trade_date"] == prev]
                codes = {str(c).zfill(6) for c in sub["code"].tolist()}
        except Exception:  # noqa: BLE001
            pass
    return sorted(codes)[:200]


def _fetch_auction_snapshot(d):
    codes = _auction_codes(d)
    if not codes:
        return []
    return hot_anomaly.auction_snapshot(codes, stage="final")


def _t_auction_snapshot(d, rows):
    out = [{
        "trade_date": d, "code": _code(r), "stage": "final",
        "auction_price": _pick(r, "auction_price"), "auction_pct": _pick(r, "auction_pct"),
        "auction_volume": _pick(r, "auction_volume"), "auction_amount": _pick(r, "auction_amount"),
        "auction_unmatched": _pick(r, "auction_unmatched"),
        "auction_turnover_pct": _pick(r, "auction_turnover_pct"),
        "auction_volume_ratio": _pick(r, "auction_volume_ratio"),
        "float_mktcap": _pick(r, "float_market_cap", "float_mktcap"), "source": "ths",
    } for r in rows]
    return pd.DataFrame(out)


register("auction_snapshot", "t_auction_snapshot", ("trade_date", "code", "stage"),
         _fetch_auction_snapshot, _t_auction_snapshot, realtime=True)


# ================= A 股新股日历 =================
def _fetch_ipo_calendar(d):
    out = []
    for market in ("sh_sz", "bj"):
        for status in ("upcoming", "subscribable", "awaiting_listing"):
            try:
                items = ipo_cal(market, status)
            except Exception:  # noqa: BLE001
                continue
            for r in items:
                r = dict(r)
                r["_market"] = market
                r["_status"] = status
                out.append(r)
    return out


def _t_ipo_calendar(d, rows):
    out = []
    for r in rows:
        out.append({
            "code": _pick(r, "ticker", "code") or "",
            "name": r.get("name"), "subscription_code": _pick(r, "subscription_code"),
            "subscription_date": _ms_to_date(_pick(r, "subscription_date_ms", "subscription_date")),
            "listing_date": _ms_to_date(_pick(r, "listing_date_ms", "listing_date")),
            "issue_price": _pick(r, "issue_price"),
            "market": r.get("_market"), "status": r.get("_status"), "source": "ths",
        })
    return pd.DataFrame(out)


register("ipo_calendar", "t_ipo_calendar", ("code", "subscription_date", "status"),
         _fetch_ipo_calendar, _t_ipo_calendar)


# ================= 港股新股（递表 + 认购日历） =================
def _fetch_hk_ipo(d):
    out = []
    page = 1
    while page <= 20:
        try:
            data = hk_app_list(page)
        except Exception:  # noqa: BLE001
            break
        items = (data or {}).get("item") or []
        for r in items:
            r = dict(r)
            r["_type"] = "application"
            out.append(r)
        if not ((data or {}).get("pagination") or {}).get("has_next"):
            break
        page += 1
    for status in ("subscribable", "awaiting_listing"):
        try:
            data = hk_cal_list(status)
        except Exception:  # noqa: BLE001
            continue
        for r in (data or {}).get("item") or []:
            r = dict(r)
            r["_type"] = "calendar"
            r["_status"] = status
            out.append(r)
    return out


def _t_hk_ipo(d, rows):
    out = []
    for r in rows:
        out.append({
            "code": _pick(r, "issue_code", "thscode") or "",
            "name": r.get("name"),
            "application_date": _ms_to_date(_pick(r, "application_date")),
            "listing_date": _ms_to_date(_pick(r, "listing_date")),
            "issue_price": _pick(r, "issue_price"),
            "status": r.get("_status") or r.get("_type"),
            "detail_json": json.dumps({k: v for k, v in r.items() if not k.startswith("_")},
                                      ensure_ascii=False),
            "source": "ths",
        })
    return pd.DataFrame(out)


register("hk_ipo", "t_hk_ipo", ("code", "application_date"),
         _fetch_hk_ipo, _t_hk_ipo)


# ================= 衍生品：合约目录（全量分页） =================
def _paged_all(fn):
    out, off = [], 0
    while True:
        items = fn(limit=1000, offset=off)
        if not items:
            break
        out += items
        if len(items) < 1000:
            break
        off += 1000
    return out


def _t_futures_contract(d, rows):
    return pd.DataFrame([{
        "contract_code": _pick(r, "thscode", "ticker"), "variety": _pick(r, "variety_code"),
        "name": r.get("name"), "exchange": _pick(r, "exchange_code"),
        "multiplier": None, "trade_unit": None, "ctype": "contract", "source": "ths",
    } for r in rows if _pick(r, "thscode", "ticker")])


register("futures_contract", "t_futures_contract", ("contract_code", "ctype"),
         lambda d: _paged_all(fut.contracts_list), _t_futures_contract)


def _t_option_contract(d, rows):
    return pd.DataFrame([{
        "contract_code": _pick(r, "thscode", "ticker"), "variety": _pick(r, "variety_code"),
        "name": r.get("name"), "opt_type": None, "strike": None,
        "expiry": _ms_to_date(_pick(r, "end_date_ms", "end_date", "last_trade_date")),
        "source": "ths",
    } for r in rows if _pick(r, "thscode", "ticker")])


register("option_contract", "t_option_contract", ("contract_code",),
         lambda d: _paged_all(opt.contracts_list), _t_option_contract)


# ================= 衍生品：商品指数日K =================
def _fetch_futures_daily(d):
    out = []
    try:
        idxs = _paged_all(fut.contracts_commodity_index_list)
    except Exception:  # noqa: BLE001
        idxs = []
    for r in idxs:
        tc = _pick(r, "thscode", "ticker")
        if not tc:
            continue
        try:
            rows = fut.prices_daily(tc, d, d)
        except Exception:  # noqa: BLE001
            continue
        for x in rows:
            x = dict(x)
            x["_tc"] = tc
            out.append(x)
    return out


def _t_futures_daily(d, rows):
    return pd.DataFrame([{
        "trade_date": _ms_to_date(_pick(r, "timestamp", "date_ms")) or d,
        "contract_code": r.get("_tc"), "period": "1d",
        "open": _pick(r, "open_price", "open"), "high": _pick(r, "high_price", "high"),
        "low": _pick(r, "low_price", "low"), "close": _pick(r, "close_price", "close"),
        "volume": _pick(r, "volume"), "open_interest": _pick(r, "open_interest"), "source": "ths",
    } for r in rows])


register("futures_daily", "t_futures_daily", ("trade_date", "contract_code", "period"),
         _fetch_futures_daily, _t_futures_daily)


# ================= 衍生品：主连最新基差 =================
def _fetch_futures_basis(d):
    out = []
    try:
        vars_ = fut.varieties_list()
    except Exception:  # noqa: BLE001
        vars_ = []
    for r in vars_:
        vc = _pick(r, "variety_code")
        if not vc:
            continue
        try:
            data = fut.basis_main_continuous_latest(vc)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(data, dict) and data:
            data = dict(data)
            data["_variety"] = vc
            data["_tc"] = _pick(data, "thscode", "contract_code") or vc
            out.append(data)
    return out


def _t_futures_basis(d, rows):
    return pd.DataFrame([{
        "trade_date": d, "contract_code": r.get("_tc") or r.get("_variety"),
        "spot_price": _pick(r, "spot_price", "spotPrice"),
        "futures_price": _pick(r, "futures_price", "futuresPrice"),
        "basis": _pick(r, "basis"), "source": "ths",
    } for r in rows])


register("futures_basis", "t_futures_basis", ("trade_date", "contract_code"),
         _fetch_futures_basis, _t_futures_basis)


# ================= 宏观：QVIX 期权波动率（akshare） =================
def _call_with_timeout(fn, timeout: float = 8.0):
    """在 daemon 线程里调用 fn，最多等 timeout 秒（akshare 内部无超时，容易挂住）。"""
    import threading as _th

    box: Dict[str, Any] = {}

    def _run():
        try:
            box["v"] = fn()
        except Exception as e:  # noqa: BLE001
            box["e"] = e

    t = _th.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        return None                      # 超时：放弃这次（线程为 daemon，不阻塞退出）
    if "e" in box:
        raise box["e"]
    return box.get("v")


def _fetch_qvix(d):
    """QVIX 波动率（akshare）。按函数是否存在逐个尝试；缺函数/超时/上游 502 都跳过。"""
    try:
        import akshare as ak
    except Exception:  # noqa: BLE001
        return []
    out = []
    for name in ("index_option_50etf_qvix", "index_option_300etf_qvix",
                 "index_option_1000etf_qvix", "index_option_500etf_qvix"):
        fn = getattr(ak, name, None)
        if not callable(fn):
            continue                      # 当前 akshare 版本没这个函数（如 1000etf）
        etf = name.replace("index_option_", "").replace("_qvix", "")
        try:
            df = _call_with_timeout(fn, timeout=8.0)
        except Exception:  # noqa: BLE001  上游 502/超时：跳过，下次再试
            continue
        if df is None or len(df) == 0:
            continue
        cols = list(df.columns)
        c_date = ("date" if "date" in cols else cols[0])
        c_close = ("close" if "close" in cols else (cols[1] if len(cols) > 1 else None))
        for _, row in df.tail(5).iterrows():
            out.append({"trade_date": row.get(c_date), "etf_type": etf,
                        "close": row.get(c_close), "source": "akshare"})
    return out


def _t_qvix(d, rows):
    out = []
    for r in rows:
        td = r.get("trade_date")
        if hasattr(td, "date"):
            td = td.date()
        else:
            td = _ms_to_date(td)
        out.append({"trade_date": td, "etf_type": r.get("etf_type"),
                    "close": r.get("close"), "source": "akshare"})
    return pd.DataFrame(out)


register("qvix", "t_qvix", ("trade_date", "etf_type"), _fetch_qvix, _t_qvix)


# ================= 资金流每日快照（自建历史） =================
def _fetch_fund_flow(d):
    """行业/概念 × 即时/3/5/10/20 日 净额 Top20（同花顺资金流；只有实时，故每日落库自建历史）。"""
    from src.factors import ths_fund as TF

    out: List[Dict[str, Any]] = []
    for kind in ("industry", "concept"):
        for p in (0, 3, 5, 10, 20):
            for order in ("desc", "asc"):
                try:
                    rows = TF.fetch_fund_flow(kind, 1, order, "je", p) or []
                except Exception:  # noqa: BLE001
                    continue
                for x in rows[:20]:
                    nm, net = x.get("name"), x.get("net")
                    if not nm or net is None:
                        continue
                    try:
                        netv = float(net)
                    except (TypeError, ValueError):
                        continue
                    out.append({"trade_date": d, "kind": kind, "period": p,
                                "name": str(nm)[:64], "net": netv, "source": "ths"})
    return out


def _t_fund_flow(d, rows):
    out = []
    for r in rows:
        td = r.get("trade_date") or d
        if hasattr(td, "date"):
            td = td.date()
        out.append({"trade_date": td, "kind": r.get("kind"), "period": r.get("period"),
                    "name": r.get("name"), "net": r.get("net"), "source": r.get("source")})
    return pd.DataFrame(out)


register("fund_flow", "t_fund_flow_daily",
         ("trade_date", "kind", "period", "name"), _fetch_fund_flow, _t_fund_flow)


# ================= 自由流通股本（东财 F10 优先，Tushare 保留） =================
def _fetch_free_float(d):
    """当日「涨停池 ∪ 热榜」股票的自由流通股本（东财 F10 非限售口径；有界 ≤400 只）。"""
    from src.data import free_float as FF

    codes = set()
    for tbl in ("t_limit_up_pool", "t_hot_rank"):
        try:
            df = store.load_df(_engine(), tbl, "trade_date = :d", {"d": d})
            if df is not None and not df.empty and "code" in df.columns:
                codes |= {str(c).zfill(6) for c in df["code"].tolist()}
        except Exception:  # noqa: BLE001
            continue
    codes = sorted(c for c in codes if c)
    if not codes:
        return []
    out: List[Dict[str, Any]] = []

    def _one(c):
        shares, basis = FF.free_shares(c, prefer="em")   # 无 token → 自动降级东财
        if not shares:
            return None
        return {"trade_date": d, "code": c, "free_share": int(shares),
                "source": (basis or "em_free")}

    try:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as ex:
            for r in ex.map(_one, codes[:400]):
                if r:
                    out.append(r)
    except Exception:  # noqa: BLE001
        return out
    return out


def _t_free_float(d, rows):
    out = []
    for r in rows:
        out.append({"trade_date": r.get("trade_date") or d, "code": str(r.get("code")).zfill(6),
                    "free_share": r.get("free_share"), "source": r.get("source") or "em_free"})
    return pd.DataFrame(out)


register("free_float", "t_free_float", ("code", "trade_date"),
         _fetch_free_float, _t_free_float)


# ================= 个股资金流每日快照（Top/Bottom × 5 档） =================
def _fetch_stock_fund(d):
    from src.factors import ths_fund as TF

    out: List[Dict[str, Any]] = []
    for p in (0, 3, 5, 10, 20):
        for side, order in (("up", "desc"), ("down", "asc")):
            try:
                rows = TF.fetch_fund_flow("stock", 2, order, "je", p) or []
            except Exception:  # noqa: BLE001
                continue
            for x in rows[:100]:
                code = str(x.get("code") or "").strip()
                if len(code) != 6 or not code.isdigit():
                    continue
                net = x.get("net")
                if net is None:
                    continue
                try:
                    netv = float(net)
                except (TypeError, ValueError):
                    continue
                out.append({"trade_date": d, "period": p, "side": side,
                            "code": code, "name": (x.get("name") or "")[:64],
                            "net": netv, "source": "ths"})
    return out


def _t_stock_fund(d, rows):
    out = []
    for r in rows:
        out.append({"trade_date": r.get("trade_date") or d, "period": r.get("period"),
                    "side": r.get("side"), "code": str(r.get("code")).zfill(6),
                    "name": r.get("name"), "net": r.get("net"),
                    "source": r.get("source") or "ths"})
    return pd.DataFrame(out)


register("stock_fund", "t_stock_fund_daily", ("trade_date", "period", "code"),
         _fetch_stock_fund, _t_stock_fund, realtime=True)


# ================= 板块涨幅排名每日快照 =================
def _fetch_sector_rank(d):
    from src.factors import sector_rank as SR

    cat = store.load_df(_engine(), "t_sector_catalog")
    if cat is None or cat.empty:
        return []
    out: List[Dict[str, Any]] = []
    for tag in ("industry", "cn_concept", "tszs"):
        sub = cat[cat["tag"] == tag]
        if sub.empty:
            continue
        codes = [str(c) for c in sub["sector_code"].tolist() if c]
        names = dict(zip(sub["sector_code"].astype(str), sub["name"].astype(str)))
        try:
            pct = SR.day_pct(codes)
        except Exception:  # noqa: BLE001
            continue
        rows = sorted(({"sector_code": c, "name": names.get(c, ""), "pct": float(p)}
                       for c, p in (pct or {}).items()),
                      key=lambda r: -r["pct"])
        for i, r in enumerate(rows, 1):
            out.append({"trade_date": d, "tag": tag, "sector_code": r["sector_code"],
                        "name": r["name"], "pct": r["pct"], "rank_no": i,
                        "source": "ths"})
    return out


def _t_sector_rank(d, rows):
    out = []
    for r in rows:
        out.append({"trade_date": r.get("trade_date") or d, "tag": r.get("tag"),
                    "sector_code": r.get("sector_code"), "name": r.get("name"),
                    "pct": r.get("pct"), "rank_no": r.get("rank_no"),
                    "source": r.get("source") or "ths"})
    return pd.DataFrame(out)


register("sector_rank", "t_sector_rank_daily", ("trade_date", "tag", "sector_code"),
         _fetch_sector_rank, _t_sector_rank, realtime=True)


# ================= 飙升榜（当日实时；与 hot_rank 同表不同 rank_type） =================
def _t_skyrocket(d, rows):
    out = [{
        "trade_date": d, "code": _code(r), "name": r.get("name"),
        "rank_type": "skyrocket",
        "rank_no": _pick(r, "rank", "rank_no", "rankNo"),
        "heat": _pick(r, "heat", "hot_value", "hotValue"), "source": "ths",
    } for r in rows]
    return pd.DataFrame(out)


register("skyrocket", "t_hot_rank", ("trade_date", "code", "rank_type"),
         lambda d: hot_anomaly.skyrocket_list("day", 100), _t_skyrocket, realtime=True)


# ================= 限售解禁 / 股东增减持 =================
def _dstr(v):
    if hasattr(v, "date"):
        try:
            return v.date()
        except Exception:  # noqa: BLE001
            pass
    s = str(v or "")[:10].replace("/", "-")
    try:
        return dt.date.fromisoformat(s)
    except Exception:  # noqa: BLE001
        return None


def _fetch_unlock(d):
    """当日解禁明细（AKShare `stock_restricted_release_detail_em`）；不可用 → []（missing 退避）。"""
    try:
        import akshare as ak
    except Exception:  # noqa: BLE001
        return []
    fn = getattr(ak, "stock_restricted_release_detail_em", None)
    if not callable(fn):
        return []
    try:
        df = fn(start_date=str(d), end_date=str(d))
    except Exception:  # noqa: BLE001
        return []
    if df is None or len(df) == 0:
        return []
    out = []
    for _, r in df.iterrows():
        code = str(r.get("股票代码") or r.get("代码") or "").strip()
        if len(code) != 6:
            continue
        out.append({"code": code, "release_date": r.get("解禁时间") or d,
                    "shares": r.get("解禁数量"), "ratio": r.get("解禁股数占总股本比例"),
                    "type": str(r.get("限售股类型") or "")[:32], "source": "akshare"})
    return out


def _t_unlock(d, rows):
    out = []
    for r in rows:
        out.append({"code": str(r.get("code")).zfill(6),
                    "release_date": _dstr(r.get("release_date") or d),
                    "shares": r.get("shares"), "ratio": r.get("ratio"),
                    "type": r.get("type"), "source": r.get("source") or "akshare"})
    return pd.DataFrame(out)


register("unlock", "t_unlock", ("code", "release_date", "type"), _fetch_unlock, _t_unlock)


def _fetch_holder_change(d):
    """当日公告的股东增减持（AKShare）；接口不可用/被限流 → []（missing 退避）。"""
    try:
        import akshare as ak
    except Exception:  # noqa: BLE001
        return []
    fn = getattr(ak, "stock_hold_management_detail_em", None)
    if not callable(fn):
        return []
    try:
        df = fn()
    except Exception:  # noqa: BLE001
        return []
    if df is None or len(df) == 0:
        return []
    want = _dstr(d)
    out = []
    for _, r in df.iterrows():
        code = str(r.get("代码") or r.get("股票代码") or "").strip()
        if len(code) != 6:
            continue
        ann = _dstr(r.get("公告日期") or r.get("日期"))
        if want is not None and ann is not None and ann != want:
            continue
        out.append({"code": code, "ann_date": ann or want,
                    "holder": str(r.get("股东名称") or "")[:128],
                    "change_shares": r.get("变动股数"),
                    "change_ratio": r.get("变动占总股本比例"),
                    "change_type": str(r.get("变动类型") or "")[:16],
                    "source": "akshare"})
    return out


def _t_holder_change(d, rows):
    out = []
    for r in rows:
        out.append({"code": str(r.get("code")).zfill(6),
                    "ann_date": _dstr(r.get("ann_date") or d),
                    "holder": r.get("holder"), "change_shares": r.get("change_shares"),
                    "change_ratio": r.get("change_ratio"),
                    "change_type": r.get("change_type"),
                    "source": r.get("source") or "akshare"})
    return pd.DataFrame(out)


register("holder_change", "t_holder_change",
         ("code", "ann_date", "holder", "change_type"),
         _fetch_holder_change, _t_holder_change)


def fetch_and_save_live(item: str, trade_date) -> int:
    """**realtime 项**专用：取一次并入库（竞价快照 / 异动 / 飙升榜）；失败返回 0。"""
    spec = DATA_ITEMS.get(item)
    if not spec:
        return 0
    try:
        d = _norm_date(trade_date)
        rows = spec["fetch"](d)
        return save_live(item, rows, d)
    except Exception:  # noqa: BLE001
        return 0


# ================= 连板天梯（从当日涨停池派生） =================
def _fetch_lianban_ladder(d):
    df = store.load_df(_engine(), "t_limit_up_pool", "trade_date = :d", {"d": d})
    if df.empty:
        try:
            get_data("limit_up_pool", d)
        except Exception:  # noqa: BLE001
            pass
        df = store.load_df(_engine(), "t_limit_up_pool", "trade_date = :d", {"d": d})
    return df.to_dict("records") if not df.empty else []


def _t_lianban_ladder(d, rows):
    out = []
    for r in rows:
        cnt = r.get("continue_day_cnt") or 0
        if cnt and int(cnt) >= 2:
            out.append({"trade_date": d, "board_cnt": min(int(cnt), 6), "code": r.get("code"),
                        "name": r.get("name"), "reason": r.get("limit_up_reason"), "source": "ths"})
    return pd.DataFrame(out)


register("lianban_ladder", "t_lianban_ladder", ("trade_date", "board_cnt", "code"),
         _fetch_lianban_ladder, _t_lianban_ladder)


def _to_date(v):
    if v is None:
        return None
    if hasattr(v, "date"):
        return v.date()
    try:
        return dt.datetime.strptime(str(v).replace("-", "")[:8], "%Y%m%d").date()
    except Exception:  # noqa: BLE001
        return _ms_to_date(v)


# ================= 宏观：利率汇率（akshare） =================
def _fetch_rate_fx(d):
    try:
        import akshare as ak
    except Exception:  # noqa: BLE001
        return []
    out = []
    try:
        df = ak.bond_zh_us_rate(start_date="20220101")
        c10 = next((c for c in df.columns if "美国" in str(c) and "10" in str(c)), None)
        dcol = next((c for c in df.columns if "日期" in str(c) or str(c).lower() == "date"), None)
        if c10 and dcol:
            for _, row in df.tail(10).iterrows():
                out.append({"item": "us10y", "trade_date": row.get(dcol),
                            "value": row.get(c10), "unit": "%", "source": "akshare"})
    except Exception:  # noqa: BLE001
        pass
    return out


def _t_rate_fx(d, rows):
    return pd.DataFrame([{
        "item": r.get("item"), "trade_date": _to_date(r.get("trade_date")),
        "value": r.get("value"), "unit": r.get("unit"), "source": "akshare",
    } for r in rows if _to_date(r.get("trade_date"))])


register("rate_fx", "t_rate_fx", ("item", "trade_date"), _fetch_rate_fx, _t_rate_fx)


# ================= 宏观：融资融券（akshare） =================
def _fetch_margin(d):
    try:
        import akshare as ak
    except Exception:  # noqa: BLE001
        return []
    out = []
    for mkt, fn in (("sh", ak.macro_china_market_margin_sh),
                    ("sz", ak.macro_china_market_margin_sz)):
        try:
            df = fn()
        except Exception:  # noqa: BLE001
            continue
        dcol = next((c for c in df.columns if "日期" in str(c) or str(c).lower() == "date"), None)
        bcol = next((c for c in df.columns if "融资余额" in str(c)), None)
        for _, row in df.tail(10).iterrows():
            out.append({"trade_date": row.get(dcol), "market": mkt,
                        "balance": row.get(bcol), "source": "akshare"})
    return out


def _t_margin(d, rows):
    return pd.DataFrame([{
        "trade_date": _to_date(r.get("trade_date")), "market": r.get("market"),
        "balance": r.get("balance"), "source": "akshare",
    } for r in rows if _to_date(r.get("trade_date"))])


register("margin", "t_margin", ("trade_date", "market"), _fetch_margin, _t_margin)


# ================= 产业链（config/chains × 当日池子/行情） =================
def _fetch_chain_daily(d):
    from src.factors import chain as CH

    try:
        CH.sync_members()          # 知识资产（config）顺手入库，便于查询/回溯
    except Exception:  # noqa: BLE001
        pass
    keys = CH.list_chains() or ["huawei_compute"]
    rows = []
    for k in keys:
        try:
            rows += CH.snapshot_rows(k, str(d))
        except Exception:  # noqa: BLE001
            continue
    return rows


def _t_chain_daily(d, rows):
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows)


register("chain_daily", "t_chain_daily", ("trade_date", "chain", "code"),
         _fetch_chain_daily, _t_chain_daily)


# ================= 状态机 =================
def _engine():
    return db.get_engine()


def _task_get(d, item):
    with _engine().connect() as c:
        r = c.execute(text(
            "SELECT status FROM t_fetch_task WHERE trade_date=:d AND data_item=:i"),
            {"d": d, "i": item}).fetchone()
        return r[0] if r else None


def _task_set(d, item, status, source=None, error_code=None, next_probe_at=None):
    with _engine().begin() as c:
        c.execute(text(
            "INSERT INTO t_fetch_task (trade_date, data_item, status, source, error_code, "
            "fetched_at, next_probe_at) "
            "VALUES (:d,:i,:s,:src,:ec,:fa,:np) "
            "ON DUPLICATE KEY UPDATE status=:s, source=:src, error_code=:ec, "
            "fetched_at=VALUES(fetched_at), next_probe_at=VALUES(next_probe_at)"),
            {"d": d, "i": item, "s": status, "src": source, "ec": error_code,
             "fa": dt.datetime.now() if status == "fetched" else None,
             "np": next_probe_at})


# ================= 取数 + 入库 + 登记 =================
def _fetch_and_store(item, d, replace=False):
    spec = DATA_ITEMS[item]
    try:
        rows = spec["fetch"](d)
        df = spec["transform"](d, rows)
        n = 0 if df is None else len(df)
        if n:
            if replace:
                # 池口径整日替换：先删当日（含盘中快照），再写收盘定稿，
                # 否则「盘中涨停、收盘炸板」的票会残留在涨停池里
                with _engine().begin() as c:
                    c.execute(text("DELETE FROM %s WHERE trade_date=:d" % spec["table"]),
                              {"d": d})
            store.upsert_df(_engine(), spec["table"], df, spec["unique"])
            _task_set(d, item, "fetched", source="ths")
            return df, "fetched"
        # 空结果：多为「数据未就绪 / 上游暂不可用」——标 missing 并**退避 30 分钟**，
        # 避免每次启动都把这批空结果全重试一遍（曾经把"0 行"误标 fetched 掩盖了问题）
        _task_set(d, item, "missing",
                  next_probe_at=dt.datetime.now() + dt.timedelta(minutes=30))
        return (df if df is not None else pd.DataFrame()), "empty"
    except Exception as e:  # noqa: BLE001
        code = getattr(e, "code", None)
        status = "unavailable" if code in (3001, 1003) else "missing"
        try:
            _task_set(d, item, status, error_code=code,
                      next_probe_at=(None if status == "unavailable"
                                     else dt.datetime.now() + dt.timedelta(minutes=15)))
        except Exception:  # noqa: BLE001
            pass
        raise


def save_item_rows(item: str, rows, trade_date) -> int:
    """把**已取到**的 rows 按 item 的 transform 入库（供视图层顺手存快照，如自由流通股本）。"""
    spec = DATA_ITEMS.get(item)
    if not spec:
        return 0
    try:
        d = _norm_date(trade_date)
        df = spec["transform"](d, rows or [])
        n = 0 if df is None else len(df)
        if not n:
            return 0
        store.upsert_df(_engine(), spec["table"], df, spec["unique"])
        return n
    except Exception:  # noqa: BLE001
        return 0


def save_live(item: str, rows, trade_date) -> int:
    """把**实时**取到的数据顺手入库（realtime 项不参与预取，但看到就存一份）。

    返回入库行数；非 realtime 项 / 空数据 / 异常都返回 0（不影响调用方）。
    """
    spec = DATA_ITEMS.get(item)
    if not spec or not spec.get("realtime"):
        return 0
    try:
        d = _norm_date(trade_date)
        df = spec["transform"](d, rows or [])
        n = 0 if df is None else len(df)
        if not n:
            return 0
        store.upsert_df(_engine(), spec["table"], df, spec["unique"])
        _task_set(d, item, "fetched", source="live")
        return n
    except Exception:  # noqa: BLE001
        return 0


# ================= 统一取数入口 =================
def get_data(item: str, trade_date, realtime: bool = False):
    """库优先、接口兜底。返回 (DataFrame, 来源 'db'/'fetched'/'live')。"""
    spec = DATA_ITEMS.get(item)
    if not spec:
        raise KeyError("未注册的数据项：%s（用 repo.register 注册）" % item)
    d = _norm_date(trade_date)
    if realtime or spec["realtime"]:
        return spec["transform"](d, spec["fetch"](d)), "live"
    if _task_get(d, item) == "fetched":
        return store.load_df(_engine(), spec["table"], "trade_date = :d", {"d": d}), "db"
    return _fetch_and_store(item, d)


# ================= 启动补齐 =================
# 启动补齐跳过的「全A/逐股」重型项（由 query 库缺时现场补 _ensure / 定期任务跑）
# 池口径：盘中是「实时快照」，收盘必须**整日替换**（炸板/打开的票要从涨停池里消失）
POOL_ITEMS = {"limit_up_pool", "limit_down_pool", "limit_break_pool"}
# 这些段视为「已收盘/定稿」，池类要强制重取并整日替换
FINAL_SEGMENTS = {"close", "after", "overnight", "weekly"}
_HEAVY = {"daily_snapshot", "valuation_snapshot", "financial_statement", "corporate_action",
          "stock_sector_map", "sector_constituent"}

# ---- 原子层「预取就绪时段」规则（11 段）----
# 某项数据在哪些时段可预取；不在表里的项 = 全时段（含周末）。
# 功能层只负责「打开网页/App 时调用一次 startup_backfill()」，不需要判断该补什么。
_PREFETCH_SEGMENTS: Dict[str, tuple] = {
    # 竞价实时（realtime，通常不预取，这里仅表达"就绪于竞价两个时段"）
    "auction_snapshot": ("auction_live", "auction_final"),
    # 行情/特色数据：收盘定稿后才可靠
    "limit_up_pool": ("close", "after", "overnight", "weekly"),
    "limit_down_pool": ("close", "after", "overnight", "weekly"),
    "limit_break_pool": ("close", "after", "overnight", "weekly"),
    "limit_up_stat": ("close", "after", "overnight", "weekly"),
    "lianban_ladder": ("close", "after", "overnight", "weekly"),
    "index_daily": ("close", "after", "overnight", "weekly"),
    "chain_daily": ("close", "after", "overnight", "weekly"),
    # 陆续定稿（探测式）：盘后 / 隔夜 / 周末
    "dragon_tiger": ("after", "overnight", "weekly"),
    "hot_rank": ("after", "overnight", "weekly"),
    "abnormal_monitor": ("after", "overnight", "weekly"),
    # 盘前就要用的：日历 / 新股 / 静态字典
    "ipo_calendar": ("pre", "after", "overnight", "weekly"),
    "hk_ipo": ("pre", "after", "overnight", "weekly"),
    "trade_calendar": ("pre", "after", "overnight", "weekly"),
    "sec_info": ("pre", "after", "overnight", "weekly"),
    "sector_catalog": ("pre", "after", "overnight", "weekly"),
    # 隔夜宏观 / 衍生品定稿
    "rate_fx": ("overnight", "pre", "weekly"),
    "margin": ("overnight", "pre", "weekly"),
    "qvix": ("overnight", "pre", "weekly"),
    "futures_daily": ("overnight", "pre", "weekly"),
    "futures_basis": ("overnight", "pre", "weekly"),
    "futures_contract": ("overnight", "pre", "weekly"),
    "option_contract": ("overnight", "pre", "weekly"),
    # 自建快照：资金流（历史靠每日落库）、自由流通股本（换手率用）
    "fund_flow": ("close", "after", "overnight", "weekly"),
    "free_float": ("close", "after", "overnight", "weekly"),
    # 自建快照（本轮新增）：注意 stock_fund/sector_rank 是 realtime（只能当日取）
    "unlock": ("pre", "after", "overnight", "weekly"),
    "holder_change": ("pre", "after", "overnight", "weekly"),
    # 资讯（news_flash）等：不设限制 → 全时段（含周末）都可入库
}


def _recent_trade_days(n: int = 1) -> list:
    """最近 n 个交易日（来自 t_trade_calendar，<= 今天）；无则用今天。"""
    try:
        with _engine().connect() as c:
            rows = c.execute(text(
                "SELECT trade_date FROM t_trade_calendar WHERE trade_date <= :t "
                "ORDER BY trade_date DESC LIMIT :n"),
                {"t": dt.date.today(), "n": int(max(n, 1))}).fetchall()
        ds = [r[0] for r in rows]
        if ds:
            return ds
    except Exception:  # noqa: BLE001
        pass
    return [dt.date.today()]


def startup_backfill(max_items: int = 200, days: int = 1,
                     segment: Optional[str] = None,
                     force: bool = False, dry_run: bool = False) -> Dict[str, Any]:
    """启动补齐（**原子层预取规则在此判定**）：

    ① 按**当前时段**（11 段；周末=weekly）补最近 days 个交易日的可预取项；
    ② 再补 t_fetch_task 里 pending/missing（历史漏的，不受时段限制）。

    功能层只需在「打开网页 / 打开 App」时调用一次本函数，无需判断该补什么；
    手动补齐也复用它（`segment=...` / 前端按钮）。
    重型全A项（日快照/财报/除复权/成分）不进①，由 query 库缺时 _ensure 现场补。
    """
    from . import timeframe as tf

    seg = (segment or "").strip().lower() or tf.detect_segment()
    if seg not in tf.SEGMENTS:
        seg = tf.detect_segment()
    summary: Dict[str, Any] = {"segment": seg, "done": 0, "failed": 0,
                               "skipped": 0, "items": 0}
    for d in _recent_trade_days(days):
        for item, spec in DATA_ITEMS.items():
            if spec.get("realtime") or item in _HEAVY:
                continue
            allowed = _PREFETCH_SEGMENTS.get(item)
            if allowed is not None and seg not in allowed:
                summary["skipped"] += 1
                continue
            summary["items"] += 1
            # 池类在「收盘/盘后/隔夜/周末」段必须重取并整日替换：
            # 盘中写入的实时快照不能当作定稿（否则炸板股会留在涨停池）
            # force=True：无视 fetched 状态，**全部重取**（强制刷新整库当日数据）
            force_pool = item in POOL_ITEMS and seg in FINAL_SEGMENTS
            if not (force or force_pool) and _task_get(d, item) == "fetched":
                summary["skipped"] += 1
                continue
            if dry_run:
                summary["done"] += 1
                continue
            try:
                _fetch_and_store(item, d, replace=(force_pool or (force and item in POOL_ITEMS)))
                summary["done"] += 1
            except Exception:  # noqa: BLE001
                summary["failed"] += 1
    with _engine().connect() as c:
        rows = c.execute(text(
            "SELECT trade_date, data_item FROM t_fetch_task "
            "WHERE status IN ('pending','missing') "
            "AND (next_probe_at IS NULL OR next_probe_at <= NOW()) "
            "ORDER BY trade_date DESC LIMIT :n"),
            {"n": int(max_items)}).fetchall()
    for td, item in rows:
        if item not in DATA_ITEMS:
            summary["skipped"] += 1
            continue
        if dry_run:
            summary["done"] += 1
            continue
        try:
            _fetch_and_store(item, td, replace=(item in POOL_ITEMS and seg in FINAL_SEGMENTS))
            summary["done"] += 1
        except Exception:  # noqa: BLE001
            summary["failed"] += 1
    return summary
