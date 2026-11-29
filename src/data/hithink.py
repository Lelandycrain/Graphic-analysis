# -*- coding: utf-8 -*-
"""同花顺官方金融数据服务客户端（fuyao.aicubes.cn）。

契约：
    Base URL : https://fuyao.aicubes.cn
    Auth     : Header  X-api-key: <API_KEY>（环境变量 HITHINK_FINANCE_API_KEY）
    成功判断 : HTTP 200 **且** 响应体 code == 0
    代码格式 : 带交易所后缀 thscode，如 600519.SH（用 to_thscode() 映射）

设计：**只做取数与字段归一**，不改现有 pipeline。
    未配置 Key 时抛 HithinkUnavailable，调用方回退抓取源（§0.5 ⑦-1 台账照旧）。
"""
from __future__ import annotations

import datetime as dt
import os
from typing import Any, Dict, Iterable, List, Optional

import requests

BASE = os.environ.get("HITHINK_BASE", "https://fuyao.aicubes.cn")
KEY_ENV = "HITHINK_FINANCE_API_KEY"
UA = {"User-Agent": "Graphic-analysis/1.0"}

_SH = ("600", "601", "603", "605", "688", "689")
_SZ = ("000", "001", "002", "003", "300", "301")
_BJ = ("43", "83", "87", "88", "92")


class HithinkUnavailable(RuntimeError):
    """未配置 Key（调用方应回退抓取）。"""


class HithinkError(RuntimeError):
    """业务错误（code != 0）。"""

    def __init__(self, code: int, message: str, request_id: str = ""):
        super().__init__("hithink code=%s message=%s request_id=%s" % (code, message, request_id))
        self.code, self.message, self.request_id = code, message, request_id


def api_key() -> str:
    return (os.environ.get(KEY_ENV) or "").strip()


def enabled() -> bool:
    return bool(api_key())


def to_thscode(code: str) -> str:
    """6 位代码 → thscode；已带后缀原样返回。"""
    c = str(code).strip().upper()
    if "." in c:
        return c
    c = c.zfill(6)
    if c.startswith(_SH):
        return c + ".SH"
    if c.startswith(_BJ):
        return c + ".BJ"
    if c.startswith(_SZ):
        return c + ".SZ"
    return c + ".SZ"


def to_ticker(thscode: str) -> str:
    return str(thscode).split(".")[0]


def _ms(date: str, end: bool = False) -> int:
    """'20261129' → 当日 0 点（东八区）毫秒；end=True 取次日。"""
    s = str(date).replace("-", "")
    t = dt.datetime.strptime(s, "%Y%m%d")
    if end:
        t += dt.timedelta(days=1)
    tz = dt.timezone(dt.timedelta(hours=8))
    return int(t.replace(tzinfo=tz).timestamp() * 1000)


def get(path: str, params: Optional[Dict[str, Any]] = None, timeout: int = 20) -> Dict[str, Any]:
    """统一 GET：校验 HTTP 200 + code==0，返回 data。"""
    k = api_key()
    if not k:
        raise HithinkUnavailable("未设置环境变量 %s" % KEY_ENV)
    r = requests.get(BASE + path, params=params,
                     headers={**UA, "X-api-key": k}, timeout=timeout)
    if r.status_code != 200:
        raise HithinkError(-r.status_code, "HTTP %s" % r.status_code)
    try:
        js = r.json() or {}
    except Exception:  # noqa: BLE001
        raise HithinkError(-1, "非 JSON 响应")
    if js.get("code") != 0:
        raise HithinkError(int(js.get("code") or -1), js.get("message") or "",
                           js.get("request_id") or "")
    return js.get("data") or {}


def snapshot(codes: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """行情快照（批量）→ {ticker: item}。"""
    cs = [to_thscode(c) for c in codes]
    out: Dict[str, Dict[str, Any]] = {}
    for i in range(0, len(cs), 50):
        d = get("/api/a-share/prices/snapshot", {"thscodes": ",".join(cs[i:i + 50])})
        for it in d.get("item") or []:
            out[to_ticker(it.get("thscode"))] = it
    return out


def history(code: str, start: str, end: str, adjust: str = "forward") -> List[Dict[str, Any]]:
    """单只日 K（窗口 ≤10 年）。"""
    d = get("/api/a-share/prices/historical",
            {"thscode": to_thscode(code), "interval": "1d",
             "start": _ms(start), "end": _ms(end, end=True), "adjust": adjust})
    return d.get("item") or []


def history_batch(codes: Iterable[str], start: str, end: str,
                  adjust: str = "forward") -> Dict[str, List[Dict]]:
    """批量日 K（单次 ≤10 只）。"""
    cs = [to_thscode(c) for c in codes]
    out: Dict[str, List[Dict]] = {}
    for i in range(0, len(cs), 10):
        d = get("/api/a-share/prices/historical-batch",
                {"thscodes": ",".join(cs[i:i + 10]), "interval": "1d",
                 "start": _ms(start), "end": _ms(end, end=True), "adjust": adjust})
        for grp in d.get("item") or []:
            out[to_ticker(grp.get("thscode"))] = grp.get("item") or []
    return out




# ---------------- 特色数据（我们最缺的部分） ----------------
def _paged(path: str, date: str = "", size: int = 200, max_pages: int = 8,
           sort_field: str = "", sort_dir: str = "desc") -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        p: Dict[str, Any] = {"page": page, "size": size}
        if date:
            p["date_ms"] = _ms(date)
        if sort_field:
            p["sort_field"] = sort_field
            p["sort_dir"] = sort_dir
        d = get(path, p)
        item = d.get("item") or []
        rows += item
        pg = d.get("pagination") or {}
        if not item or len(rows) >= int(pg.get("total") or 0):
            break
    return rows


def limit_up_pool(date: str) -> List[Dict[str, Any]]:
    """涨停池（连板数 / 封单额 / 首封时间 / 涨停原因）。"""
    return _paged("/api/a-share/special-data/limit-up-pool", date, sort_field="limit_up_time")


def limit_down_pool(date: str) -> List[Dict[str, Any]]:
    return _paged("/api/a-share/special-data/limit-down-pool", date)


def limit_break_pool(date: str) -> List[Dict[str, Any]]:
    """炸板池（**含开板次数/换手/成交额**，此前我们只能拿到家数）。"""
    return _paged("/api/a-share/special-data/limit-break-pool", date, sort_field="open_times")


def limit_up_ladder() -> Dict[str, Any]:
    """连板天梯（近 30 交易日 × 6 板位）。"""
    return get("/api/a-share/special-data/limit-up-ladder")


def dragon_tiger(date: str) -> List[Dict[str, Any]]:
    """龙虎榜（支持历史日期，替代抓页面）。"""
    return _paged("/api/a-share/special-data/dragon-tiger-list", date)


def hot_stock_list(date: str = "") -> List[Dict[str, Any]]:
    """热股榜（替代我们一直缺失的人气榜）。"""
    return _paged("/api/a-share/special-data/hot-stock-list", date)


# ---------------- 财务 / 估值 / 指数板块 ----------------
def financial_indicators(code: str, limit: int = 8) -> List[Dict[str, Any]]:
    return get("/api/a-share/financials/indicators",
               {"thscode": to_thscode(code), "limit": limit}).get("item") or []


def valuation_snapshot(codes: Iterable[str]) -> List[Dict[str, Any]]:
    return get("/api/a-share/valuations/snapshot",
               {"thscodes": ",".join(to_thscode(c) for c in codes)}).get("item") or []


def index_list() -> List[Dict[str, Any]]:
    """同花顺指数/板块目录（概念、行业都在这里）。"""
    return get("/api/a-share-index/catalog/ths-index-list").get("item") or []


def index_constituents(index_code: str) -> List[Dict[str, Any]]:
    """板块/指数成分（**可直接替代 5657 只逐股反查**）。"""
    return get("/api/a-share-index/constituents/ths-stock-list",
               {"index_code": index_code}).get("item") or []


# ---------------- 全市场 dump ----------------
def dump_url(kind: str = "daily-k") -> str:
    """全市场 Parquet 预签名 URL（5 分钟有效，勿落盘/勿打印）。"""
    allowed = ("daily-k", "daily-k-10d", "adjustment-factors")
    if kind not in allowed:
        raise ValueError("kind ∈ %s" % (allowed,))
    return (get("/api/dump/market-dumps/%s/download-url" % kind) or {}).get("presigned_url") or ""
