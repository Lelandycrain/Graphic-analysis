# -*- coding: utf-8 -*-
"""同花顺涨停池的**唯一实现**（v6.75）。

背景：此前 `run_review_ths` / `run_fin_metrics` / `run_pool_history` /
`run_intraday_board` / `run_intraday_main` 各写了一份抓取循环，
参数与字段集略有差异（有的只翻 2 页、有的不读官方聚合数），
已多次导致「涨停家数 100/405/413 三套数」这类事故。

本模块固定三件事：
    ① 分页：按 `page.total` 翻页，**上限 8 页**（极端行情 400+ 家）
    ② 聚合：同时返回官方 `limit_up_count.today.num` / `limit_down_count.today.num`
       （明细条数 ≠ 官方家数，2026-11-27 实测明细 405 / 官方 413）
    ③ 过滤：默认 `HS,GEM2STAR`（沪深主板+创业板+科创板）；**不含北交所**
       （THS 该接口不支持 BJ，北交所须另取，见 run_intraday_board）

用法：
    from src.data.ths_pool import fetch_limit_pool, limit_up_codes
    r = fetch_limit_pool("20261127")        # → dict
    r["rows"]        # 明细（含 name/high_days/order_amount/turnover_rate/open_num/reason_type…）
    r["up_count"]    # 官方涨停家数（int，取不到为 None）
    r["down_count"]  # 官方跌停家数
    r["total"]       # 明细条数（page.total）
    codes = limit_up_codes("20261127")      # → ["600000", ...]
"""
from __future__ import annotations

import time
from typing import Dict, List, Optional

import requests

UA = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    "Referer": "https://data.10jqka.com.cn/",
}

# 全字段（复盘/体检用：含涨停理由 reason_type、封单、换手、首封、开板次数）
FIELDS_FULL = ("199112,10,9001,330323,330324,330325,9002,330329,133971,133970,"
               "1968584,3475914,9004,9005")
# 精简字段（只算统计时用）
FIELDS_BASIC = "199112,10,9001,330323,330324,330325,9002,330329"

BASE = "https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool"
MAX_PAGES = 8


def _url(date: str, page: int, limit: int, fields: str, filter_: str,
         order_field: str) -> str:
    return ("%s?page=%d&limit=%d&field=%s&filter=%s&order_field=%s&order_type=0&date=%s"
            % (BASE, page, limit, fields, filter_, order_field, date))


def fetch_limit_pool(date: str,
                     fields: str = FIELDS_FULL,
                     filter_: str = "HS,GEM2STAR",
                     order_field: str = "330324",
                     max_pages: int = MAX_PAGES,
                     page_size: int = 100,
                     sleep: float = 0.15,
                     timeout: int = 12) -> Dict:
    """抓取某日涨停池，返回 {rows,total,up_count,down_count,payload,pages}。"""
    rows: List[Dict] = []
    payload: Dict = {}
    total = 0
    pages = 0
    for page in range(1, max_pages + 1):
        try:
            js = requests.get(_url(date, page, page_size, fields, filter_, order_field),
                              headers=UA, timeout=timeout).json() or {}
        except Exception:  # noqa: BLE001
            break
        data = js.get("data") or {}
        if not data:
            break
        pages = page
        # 合并 payload（后面的页可能把聚合字段覆盖成 null）
        for k, v in data.items():
            if v not in (None, "", [], {}) or k not in payload:
                payload[k] = v
        info = data.get("info") or []
        rows += info
        total = int((data.get("page") or {}).get("total") or total)
        if not info or (total and len(rows) >= total) or len(rows) >= page_size * max_pages:
            break
        if sleep:
            time.sleep(sleep)

    def _num(key: str) -> Optional[int]:
        v = payload.get(key) or {}
        if isinstance(v, dict):
            today = v.get("today") or {}
            if isinstance(today, dict) and today.get("num") is not None:
                return int(today["num"])
        return None

    return {"rows": rows, "total": total, "pages": pages, "payload": payload,
            "up_count": _num("limit_up_count"), "down_count": _num("limit_down_count")}


def limit_up_codes(date: str, limit: int = 0, **kw) -> List[str]:
    """只取代码（去重保序）；limit>0 时截断。"""
    r = fetch_limit_pool(date, **kw)
    out = list(dict.fromkeys(str(x.get("code")).zfill(6) for x in r["rows"] if x.get("code")))
    return out[:limit] if limit and limit > 0 else out


def aggregate_counts(date: str, timeout: int = 10) -> Dict[str, Optional[int]]:
    """只取官方聚合家数（limit=5 时接口才返回 limit_up_count/limit_down_count）。"""
    try:
        js = requests.get(_url(date, 1, 5, FIELDS_FULL, "HS,GEM2STAR", "330324"),
                          headers=UA, timeout=timeout).json() or {}
    except Exception:  # noqa: BLE001
        return {"up_count": None, "down_count": None}
    d = js.get("data") or {}

    def _n(k):
        v = d.get(k) or {}
        t = v.get("today") or {}
        return int(t["num"]) if isinstance(t, dict) and t.get("num") is not None else None

    return {"up_count": _n("limit_up_count"), "down_count": _n("limit_down_count")}
