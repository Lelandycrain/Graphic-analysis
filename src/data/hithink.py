# -*- coding: utf-8 -*-
"""同花顺官方金融数据服务客户端（fuyao.aicubes.cn）。

契约（**逐条来自官方文档**，见 docs/同花顺金融数据 API 文档/llms-full.txt）：
    Base URL : https://fuyao.aicubes.cn
    Auth     : Header  X-api-key: <API_KEY>（环境变量 HITHINK_FINANCE_API_KEY）
    成功判断 : HTTP 200 **且** 响应体 code == 0（HTTP 200 不等于业务成功）
    限流     : HTTP 429 或 code=4001 → 降并发 + 退避，勿立即重试
    代码格式 : thscode 带后缀（600519.SH / 000001.SZ / 830799.BJ / 886042.TI）
               指数/板块用 .TI；纯 6 位 ticker 不被接受
    信封     : {code, message, request_id, data:{timestamp, item|items, pagination?}}

错误码：1001 缺参 / 1002 格式错 / 1003 越界 / 1004 参数冲突 /
        2001 未认证 / 2003 无权限 / 3001 标的不存在 / 3002 数据未就绪 /
        3004 标的类型不支持 / 4001 限流 / 5001~5003 服务端

设计：**只取数 + 字段归一**，不改现有 pipeline。
     未配置 Key → HithinkUnavailable，调用方回退抓取（§0.5 ⑦-1 台账照旧）。
     官方 API 与网页抓取同属「同花顺」源，优先级仍是 THS > EM > 其他。

v7.01 依据官方文档修正 5 处契约错误（旧版凭记忆写，已逐条比对）：
    1. index_constituents 参数是 `thscode`，不是 index_code，且不接受逗号
    2. financial_indicators 必填 `report`（如 "2025-1"），不是 `limit`
    3. hot_stock_list 只有 `period`/`limit`，**无日期、无分页**；历史用 hot_stock_history
    4. dragon_tiger 参数是 `date=yyyy-MM-dd` + `board_type`，返回 data.stock_items，**非分页**
    5. index_catalog 需要 `tag`（cn_concept/region/tszs/industry）
"""
from __future__ import annotations

import datetime as dt
import os
import time
from typing import Any, Dict, Iterable, List, Optional

import requests

BASE = os.environ.get("HITHINK_BASE", "https://fuyao.aicubes.cn")
KEY_ENV = "HITHINK_FINANCE_API_KEY"
UA = {"User-Agent": "Graphic-analysis/1.0"}
TZ = dt.timezone(dt.timedelta(hours=8))

_SH = ("600", "601", "603", "605", "688", "689",
       "50", "51", "52", "56", "58")          # 含沪市 ETF/LOF（510300 等）
_SZ = ("000", "001", "002", "003", "300", "301",
       "15", "16", "18")                      # 含深市 ETF/LOF
_BJ = ("43", "82", "83", "87", "88", "89", "92")


class HithinkUnavailable(RuntimeError):
    """未配置 Key（调用方应回退抓取）。"""


class HithinkError(RuntimeError):
    """业务错误（code != 0）。code 为负表示传输层错误（HTTP 非 200 / 非 JSON）。"""

    def __init__(self, code: int, message: str, request_id: str = ""):
        super().__init__("hithink code=%s message=%s request_id=%s" % (code, message, request_id))
        self.code, self.message, self.request_id = code, message, request_id

    @property
    def is_permission(self) -> bool:
        """2003：Key 有效但该 capability 未授权（端内专用）。"""
        return self.code == 2003

    @property
    def is_rate_limited(self) -> bool:
        return self.code == 4001


def _key_file() -> str:
    """Key 文件位置（按优先级）。用于「不想设环境变量」或服务/手机端场景。

    1) $HITHINK_FINANCE_API_KEY_FILE
    2) 项目根目录 .hithink_key（已 gitignore）
    3) ~/.hithink_finance_key
    用 utf-8-sig 读，容忍 PowerShell Set-Content 写入的 BOM。
    """
    cands = []
    envp = (os.environ.get("HITHINK_FINANCE_API_KEY_FILE") or "").strip()
    if envp:
        cands.append(envp)
    cands.append(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), ".hithink_key"))
    cands.append(os.path.join(os.path.expanduser("~"), ".hithink_finance_key"))
    for p in cands:
        try:
            if os.path.isfile(p):
                with open(p, "r", encoding="utf-8-sig") as f:
                    t = f.read().strip().strip('"').strip("'")
                if t:
                    return t
        except Exception:  # noqa: BLE001
            continue
    return ""


def api_key() -> str:
    """环境变量优先，其次 Key 文件（便于重装/服务端/手机端共用）。"""
    return (os.environ.get(KEY_ENV) or "").strip() or _key_file()


def enabled() -> bool:
    return bool(api_key())


def to_thscode(code: str) -> str:
    """6 位代码 → thscode；已带后缀（含 .TI）原样返回。"""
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
    """'20261129' / '2026-11-29' → 当日 0 点（东八区）毫秒；end=True 取次日。"""
    s = str(date).replace("-", "")
    t = dt.datetime.strptime(s[:8], "%Y%m%d")
    if end:
        t += dt.timedelta(days=1)
    return int(t.replace(tzinfo=TZ).timestamp() * 1000)


def _ymd(date: str) -> str:
    """任意日期写法 → 'yyyy-MM-dd'（官方 date 参数格式）。"""
    s = str(date).replace("-", "")
    return dt.datetime.strptime(s[:8], "%Y%m%d").strftime("%Y-%m-%d")
def get(path: str, params: Optional[Dict[str, Any]] = None,
        timeout: int = 20, retries: int = 2) -> Dict[str, Any]:
    """统一 GET：校验 HTTP 200 + code==0，返回 data。

    限流（429 / code=4001）按文档要求退避重试，不做立即连打。
    """
    k = api_key()
    if not k:
        raise HithinkUnavailable("未设置环境变量 %s" % KEY_ENV)
    last: Optional[HithinkError] = None
    for i in range(retries + 1):
        r = requests.get(BASE + path, params=params,
                         headers={**UA, "X-api-key": k}, timeout=timeout)
        if r.status_code == 429:
            last = HithinkError(4001, "HTTP 429 rate limited")
        elif r.status_code != 200:
            raise HithinkError(-r.status_code, "HTTP %s" % r.status_code)
        else:
            try:
                js = r.json() or {}
            except Exception:  # noqa: BLE001
                raise HithinkError(-1, "非 JSON 响应")
            code = int(js.get("code") if js.get("code") is not None else -1)
            if code == 0:
                return js.get("data") or {}
            last = HithinkError(code, js.get("message") or "", js.get("request_id") or "")
            if code != 4001:
                raise last
        if i < retries:
            time.sleep(1.5 * (i + 1))
    raise last or HithinkError(-1, "unknown")


def ping() -> Dict[str, Any]:
    """最小连通性检查：有 Key 就带上，返回业务码（0 正常 / 2001 未认证 / 2003 无权限）。"""
    h = dict(UA)
    k = api_key()
    if k:
        h["X-api-key"] = k
    r = requests.get(BASE + "/api/a-share/prices/snapshot",
                     params={"thscodes": "600519.SH"}, headers=h, timeout=10)
    try:
        body = r.json() or {}
    except Exception:  # noqa: BLE001
        body = {"code": None, "message": r.text[:120]}
    return {"http": r.status_code, "code": body.get("code"),
            "message": body.get("message"), "has_key": bool(k)}


# ============ 公共基础：标的 / 日历 ============
def ticker_search(q: str, limit: int = 20) -> List[Dict[str, Any]]:
    """按名称 / thscode / ticker 检索标的。"""
    return get("/api/meta/tickers/search", {"q": q, "limit": limit}).get("item") or []


def tickers_list(asset_type: str = "a-share", limit: int = 1000,
                 offset: int = 0) -> List[Dict[str, Any]]:
    """代码表（asset_type: a-share / a-share-index / fund-etf / fund-lof / futures / options）。"""
    return get("/api/meta/tickers/list",
               {"asset_type": asset_type, "limit": limit, "offset": offset}).get("item") or []


def all_a_share_codes(page: int = 10000) -> List[str]:
    """全 A thscode（分页拉完，约 5600 只）。"""
    out: List[str] = []
    off = 0
    while True:
        item = tickers_list("a-share", limit=page, offset=off)
        if not item:
            break
        out += [to_thscode(x.get("ticker") or x.get("thscode")) for x in item]
        if len(item) < page:
            break
        off += page
    return out


def trading_days(start: str = "", end: str = "") -> List[str]:
    """交易日序列（yyyyMMdd）。省略则取 [今日-1年, 今日]。

    实测：item 可能是 `"20261127"` 字符串，也可能是 `{date,date_ms}` 对象 —— 两种都兼容。
    """
    p: Dict[str, Any] = {}
    if start and end:
        p = {"start_date": str(start).replace("-", "")[:8],
             "end_date": str(end).replace("-", "")[:8]}
    d = get("/api/a-share/calendar/trading-days", p)
    out: List[str] = []
    for x in d.get("item") or []:
        if isinstance(x, dict):
            out.append(str(x.get("date") or ""))
        else:
            out.append(str(x))
    return [x for x in out if x]
# ============ 行情：个股 / 指数 ============
def snapshot(codes: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """个股行情快照（批量，按入参顺序，不分页）→ {ticker: item}。"""
    cs = [to_thscode(c) for c in codes]
    out: Dict[str, Dict[str, Any]] = {}
    for i in range(0, len(cs), 50):
        d = get("/api/a-share/prices/snapshot", {"thscodes": ",".join(cs[i:i + 50])})
        for it in d.get("item") or []:
            out[to_ticker(it.get("thscode"))] = it
    return out


def history(code: str, start: str, end: str, adjust: str = "forward") -> List[Dict[str, Any]]:
    """单只日 K（窗口 ≤10 年；interval 当前仅 1d）。"""
    d = get("/api/a-share/prices/historical",
            {"thscode": to_thscode(code), "interval": "1d",
             "start": _ms(start), "end": _ms(end, end=True), "adjust": adjust})
    return d.get("item") or []


def history_batch(codes: Iterable[str], start: str, end: str, adjust: str = "forward",
                  interval: str = "1d") -> Dict[str, List[Dict]]:
    """批量日 K（单次 ≤10 只；interval 支持 1d/1w/1mo）。"""
    cs = [to_thscode(c) for c in codes]
    out: Dict[str, List[Dict]] = {}
    for i in range(0, len(cs), 10):
        d = get("/api/a-share/prices/historical-batch",
                {"thscodes": ",".join(cs[i:i + 10]), "interval": interval,
                 "start": _ms(start), "end": _ms(end, end=True), "adjust": adjust})
        for grp in d.get("item") or []:
            out[to_ticker(grp.get("thscode"))] = grp.get("item") or []
    return out


def index_snapshot(codes: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """指数/板块行情快照（**必须传 thscodes**，不支持枚举全部）。

    codes 可为 000001.SH / 399001.SZ / 886042.TI（同花顺板块）；板块指数请显式传 .TI。
    """
    cs = [to_thscode(c) for c in codes]
    d = get("/api/a-share-index/prices/snapshot", {"thscodes": ",".join(cs)})
    return {it.get("thscode"): it for it in (d.get("item") or [])}


def index_history(code: str, start: str, end: str, adjust: str = "none",
                  interval: str = "1d") -> List[Dict[str, Any]]:
    """指数历史 K 线（默认不复权）。"""
    d = get("/api/a-share-index/prices/historical",
            {"thscode": to_thscode(code), "interval": interval,
             "start": _ms(start), "end": _ms(end, end=True), "adjust": adjust})
    return d.get("item") or []


def index_history_batch(codes: Iterable[str], start: str, end: str,
                        adjust: str = "none", interval: str = "1d") -> Dict[str, List[Dict]]:
    """指数批量历史 K 线（单次 ≤10 只）。"""
    cs = [to_thscode(c) for c in codes]
    out: Dict[str, List[Dict]] = {}
    for i in range(0, len(cs), 10):
        d = get("/api/a-share-index/prices/historical-batch",
                {"thscodes": ",".join(cs[i:i + 10]), "interval": interval,
                 "start": _ms(start), "end": _ms(end, end=True), "adjust": adjust})
        for grp in d.get("item") or []:
            out[to_ticker(grp.get("thscode"))] = grp.get("item") or []
    return out
# ============ 特色数据：涨跌停 / 连板 / 龙虎榜 / 热榜 / 异动 ============
def _paged(path: str, date: str = "", size: int = 200, max_pages: int = 8,
           sort_field: str = "", sort_dir: str = "desc") -> List[Dict[str, Any]]:
    """分页取全（size 上限 200；page 从 1 开始）。"""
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
    """涨停池：含 limit_up_time / limit_up_reason / continue_day_cnt /
    seal_money / max_seal_money / open_times / is_st / is_new。"""
    return _paged("/api/a-share/special-data/limit-up-pool", date, sort_field="limit_up_time")


def limit_down_pool(date: str) -> List[Dict[str, Any]]:
    """跌停池：first_limit_time / last_limit_time / turnover_ratio_pct ..."""
    return _paged("/api/a-share/special-data/limit-down-pool", date,
                  sort_field="last_limit_time")


def limit_break_pool(date: str) -> List[Dict[str, Any]]:
    """炸板池（**含 open_times / first_seal_time / turnover**，此前只有家数）。"""
    return _paged("/api/a-share/special-data/limit-break-pool", date, sort_field="open_times")


def limit_up_ladder() -> Dict[str, Any]:
    """连板天梯（近 30 交易日 × 6 板位；无入参）。"""
    return get("/api/a-share/special-data/limit-up-ladder")


def limit_up_statistics(date: str = "") -> Dict[str, Any]:
    """涨停市场统计：封板率 / 打开家数 / 档位晋级率 / 精确连板家数（一个接口顶 X1 六件套）。"""
    p: Dict[str, Any] = {"date": _ymd(date)} if date else {}
    return get("/api/a-share/special-data/limit-up-statistics", p)


def dragon_tiger(date: str = "", board_type: str = "all") -> Dict[str, Any]:
    """龙虎榜：返回整个 data（stock_items / hot_money_items），**非分页**。

    board_type: all / org（机构榜）/ hot_money（游资榜）；date 支持一年内历史。
    """
    p: Dict[str, Any] = {"board_type": board_type}
    if date:
        p["date"] = _ymd(date)
    return get("/api/a-share/special-data/dragon-tiger-list", p)


def dragon_tiger_institution(code: str, date: str) -> Dict[str, Any]:
    """个股机构交易详情（机构买入/卖出/净买入、机构数、营业部身份）。"""
    return get("/api/a-share/special-data/dragon-tiger-stock-institution",
               {"thscode": to_thscode(code), "date": _ymd(date)})


_MIN_NET_BUY = (5_000_000, 30_000_000, 50_000_000, 100_000_000)


def dragon_tiger_department(department_id: str) -> Dict[str, Any]:
    """营业部身份 + 一条代表战绩（`classic_record` 可能为 null）。

    `department_id` 来自龙虎榜席位的业务标识（如 Q1218139C1），**不是营业部名称**。
    """
    if not department_id:
        raise ValueError("department_id 不能为空")
    return get("/api/a-share/special-data/dragon-tiger-department-classic-record",
               {"department_id": str(department_id)})


def dragon_tiger_department_history(
    department_id: str,
    page: int = 1,
    size: int = 30,
    min_net_buy_amount: int = 0,
    sort_field: str = "trade_date",
    sort_dir: str = "desc",
    max_pages: int = 1,
) -> List[Dict[str, Any]]:
    """营业部历史上榜记录（分页；**size ≤ 30**，超出按 30 截断）。

    `min_net_buy_amount` 是**档位**，只接受 500万/3000万/5000万/1亿（0 = 不筛）；
    `sort_field` ∈ trade_date / change_ratio / net_buy_amount。
    同股不同上榜记录分别保留（不要去重）。
    """
    if not department_id:
        raise ValueError("department_id 不能为空")
    if int(min_net_buy_amount) not in (0,) + _MIN_NET_BUY:
        raise ValueError("min_net_buy_amount ∈ %s（0=不筛）" % (_MIN_NET_BUY,))
    size = max(1, min(int(size), 30))
    rows: List[Dict[str, Any]] = []
    cur = max(1, int(page))
    for _ in range(max(1, int(max_pages))):
        p: Dict[str, Any] = {"department_id": str(department_id), "page": cur,
                             "size": size, "sort_field": sort_field,
                             "sort_dir": sort_dir}
        if int(min_net_buy_amount):
            p["min_net_buy_amount"] = int(min_net_buy_amount)
        d = get("/api/a-share/special-data/dragon-tiger-department-history", p)
        item = d.get("item") or []
        rows += item
        pg = d.get("pagination") or {}
        if not item or not pg.get("has_next"):
            break
        cur += 1
    return rows


def hot_stock_list(period: str = "day", limit: int = 30) -> List[Dict[str, Any]]:
    """A股热股榜（period: day=24小时级 / hour=小时级；1~100 条；**无日期、无分页**）。"""
    return get("/api/a-share/special-data/hot-stock-list",
               {"period": period, "limit": limit}).get("item") or []


def skyrocket_list(period: str = "day", limit: int = 30) -> List[Dict[str, Any]]:
    """热度飙升榜（day / hour）。"""
    return get("/api/a-share/special-data/skyrocket-list",
               {"period": period, "limit": limit}).get("item") or []


def hot_stock_history(date: str) -> List[Dict[str, Any]]:
    """历史热股排行（date=yyyy-MM-dd，一年内，最多 30 条）。"""
    return get("/api/a-share/special-data/hot-stock-list-history",
               {"date": _ymd(date)}).get("item") or []


def hot_stock_rank_trend(code: str, start: str, end: str) -> List[Dict[str, Any]]:
    """个股热榜排名走势。"""
    return get("/api/a-share/special-data/hot-stock-rank-trend",
               {"thscode": to_thscode(code), "start_date": _ymd(start),
                "end_date": _ymd(end)}).get("item") or []
def anomaly_analysis_stock(codes: Iterable[str]) -> List[Dict[str, Any]]:
    """按股票批量查当日异动原因（≤50 个；含 analysis_content / keyword_list / tag_name）。"""
    cs = [to_thscode(c) for c in codes]
    out: List[Dict[str, Any]] = []
    for i in range(0, len(cs), 50):
        d = get("/api/a-share/special-data/anomaly-analysis-stock",
                {"thscodes": ",".join(cs[i:i + 50])})
        out += d.get("item") or []
    return out


def anomaly_analysis_list(tag_codes: str = "") -> List[Dict[str, Any]]:
    """当日个股异动原因列表（可按 tag_codes 过滤，如 LIMIT_UP,SHARP_FALL）。"""
    p: Dict[str, Any] = {"tag_codes": tag_codes} if tag_codes else {}
    return get("/api/a-share/special-data/anomaly-analysis-list", p).get("item") or []


def abnormal_monitor(state: str = "current", size: int = 30,
                     max_pages: int = 10) -> List[Dict[str, Any]]:
    """严重异动 / 重点监控名单（state: current / history）。

    字段：thscode/name/start_date_ms/end_date_ms/monitor_type（1、2=严重异动，其余=重点监控）/
    monitor_label —— 正好对应本项目 12.2「严重异常波动 → 重点监控」。
    """
    rows: List[Dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        d = get("/api/a-share/special-data/abnormal-monitor-list",
                {"state": state, "page": page, "size": size})
        item = d.get("item") or []
        rows += item
        if not item or not (d.get("pagination") or {}).get("has_next"):
            break
    return rows


def auction_snapshot(codes: Iterable[str], stage: str = "final") -> List[Dict[str, Any]]:
    """A股集合竞价快照（≤100 只；stage: live / final）。

    字段：auction_price/auction_pct/auction_volume/auction_amount/auction_unmatched/
    auction_turnover_pct/auction_yesterday_ratio_pct/auction_volume_ratio/float_market_cap
    """
    cs = [to_thscode(c) for c in codes]
    out: List[Dict[str, Any]] = []
    for i in range(0, len(cs), 100):
        d = get("/api/a-share/auction/snapshot",
                {"thscodes": ",".join(cs[i:i + 100]), "stage": stage})
        out += d.get("item") or []
    return out


def auction_benchmark() -> Dict[str, Any]:
    """短线风向标竞价基准。"""
    return get("/api/a-share/auction/short-term-benchmark")


def auction_opportunities(date: str = "", warn_types: str = "", market: str = "a_share",
                          exclude_st: bool = False, size: int = 20,
                          max_pages: int = 10) -> List[Dict[str, Any]]:
    """集合竞价机会筛选（每页 ≤20；warn_types 如 68710=涨停试盘）。"""
    rows: List[Dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        p: Dict[str, Any] = {"market": market, "exclude_st": str(bool(exclude_st)).lower(),
                             "page": page, "size": size}
        if date:
            p["date"] = _ymd(date)
        if warn_types:
            p["warn_types"] = warn_types
        d = get("/api/a-share/special-data/auction-stock-opportunities", p)
        item = d.get("item") or []
        rows += item
        if not item or not (d.get("pagination") or {}).get("has_next"):
            break
    return rows
# ============ 指数/板块目录与成分（替代 5657 只逐股反查） ============
def index_catalog(tag: str = "cn_concept") -> List[Dict[str, Any]]:
    """同花顺指数/板块目录（tag: cn_concept / region / tszs / industry，单次全量）。"""
    return get("/api/a-share-index/catalog/ths-index-list", {"tag": tag}).get("item") or []


def index_constituents(index_code: str) -> List[Dict[str, Any]]:
    """单个指数/板块成分股（参数名是 thscode，**不接受逗号**）。

    index_code 可传 886042.TI（同花顺板块）或 000300.SH（标准指数）。
    """
    return get("/api/a-share-index/constituents/ths-stock-list",
               {"thscode": str(index_code).strip().upper()}).get("item") or []


def sector_memberships(codes: Iterable[str], type_: str = "") -> Dict[str, List[Dict[str, Any]]]:
    """**个股 → 概念/行业/地域/特色**（批量 ≤100；一次调用替代 5657 次 F10 抓取）。

    type_: 留空=四类全取；或 cn_concept / industry / region / tszs。
    返回 {ticker: [{thscode, name, type}, ...]}
    """
    cs = [to_thscode(c) for c in codes]
    out: Dict[str, List[Dict[str, Any]]] = {}
    for i in range(0, len(cs), 100):
        p: Dict[str, Any] = {"thscode": ",".join(cs[i:i + 100])}
        if type_:
            p["type"] = type_
        d = get("/api/a-share-index/constituents/ths-index-list-by-stock", p)
        for grp in d.get("item") or []:
            out[to_ticker(grp.get("thscode"))] = grp.get("index_list") or []
    return out


# ============ 财务 / 估值 ============
_FIN_PATHS = {
    "income": "/api/a-share/financials/income-statements",
    "balance": "/api/a-share/financials/balance-sheets",
    "cashflow": "/api/a-share/financials/cash-flow-statements",
}


def financials(kind: str, code: str, period: str = "annual", limit: int = 4,
               start: str = "", end: str = "") -> List[Dict[str, Any]]:
    """三表之一（kind: income / balance / cashflow）。

    取数模式互斥：只给 limit（最近 N 期，1~20）**或** 同时给 start+end（毫秒区间）；
    同时给两者 → code=1004。
    """
    path = _FIN_PATHS.get(kind)
    if not path:
        raise ValueError("kind ∈ %s" % tuple(_FIN_PATHS))
    p: Dict[str, Any] = {"thscode": to_thscode(code), "period": period}
    if start and end:
        p["start"], p["end"] = _ms(start), _ms(end, end=True)
    else:
        p["limit"] = limit
    return get(path, p).get("item") or []


def financials_batch(kind: str, codes: Iterable[str], period: str = "annual",
                     limit: int = 4) -> Dict[str, List[Dict[str, Any]]]:
    """批量三表（单次 ≤10 只）。"""
    path = _FIN_PATHS.get(kind)
    if not path:
        raise ValueError("kind ∈ %s" % tuple(_FIN_PATHS))
    cs = [to_thscode(c) for c in codes]
    out: Dict[str, List[Dict[str, Any]]] = {}
    for i in range(0, len(cs), 10):
        d = get(path + "-batch",
                {"thscodes": ",".join(cs[i:i + 10]), "period": period, "limit": limit})
        for grp in d.get("item") or []:
            out[to_ticker(grp.get("thscode"))] = grp.get("item") or []
    return out


def financial_indicators(code: str, report: str) -> Dict[str, Any]:
    """财务指标（**必填 report，如 '2025-1'**；返回五类 abilities[{ability, indicators[]}]）。

    注意 value 是**字符串**（保留上游精度），百分比类按百分数原值。
    """
    return get("/api/a-share/financials/indicators",
               {"thscode": to_thscode(code), "report": report})


def valuations(codes: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """估值快照（pe_ttm / pe_mrq / pb_mrq / ps_ttm / pcf_ttm）→ {ticker: item}。"""
    cs = [to_thscode(c) for c in codes]
    out: Dict[str, Dict[str, Any]] = {}
    for i in range(0, len(cs), 50):
        d = get("/api/a-share/valuations/snapshot", {"thscodes": ",".join(cs[i:i + 50])})
        for it in d.get("item") or []:
            out[to_ticker(it.get("thscode"))] = it
    return out


# ============ 新股发行日历 ============
_IPO_MARKETS = ("sh_sz", "bj")
_IPO_STATUS = ("upcoming", "subscribable", "awaiting_listing")


def ipo_calendar(market: str = "sh_sz", status: str = "subscribable") -> List[Dict[str, Any]]:
    """新股/可转债申购日历（**market 与 status 都是必填**）。

    market : sh_sz（沪深）/ bj（北交所）
    status : upcoming（待申购）/ subscribable（可申购）/ awaiting_listing（待上市）

    返回 item[]：thscode / ticker / name / subscription_code /
    subscription_date / listing_date / issue_price（未确定时为 null，**不补零**）。
    """
    if market not in _IPO_MARKETS:
        raise ValueError("market ∈ %s" % (_IPO_MARKETS,))
    if status not in _IPO_STATUS:
        raise ValueError("status ∈ %s" % (_IPO_STATUS,))
    return get("/api/a-share/ipo/calendar-list",
               {"market": market, "status": status}).get("item") or []


# ============ 资讯（消息面） ============
def news_flash(tag_id: int, seq: str = "0") -> List[Dict[str, Any]]:
    """快讯列表（首屏 seq 传字符串 '0'；后续传返回的 seq）。"""
    return get("/api/news/flash/list",
               {"tag_id": int(tag_id), "seq": str(seq)}).get("items") or []


def news_seq_from_url(encoded_url: str) -> str:
    """从 `encoded_url` 取 `encoded_seq`（**URL 文件名主体，去掉扩展名**）。

    实测（2026-11-29）：
        encoded_url = https://news.10jqka.com.cn/20261129/683d16369137264068f.shtml
        → encoded_seq = 683d16369137264068f      ✅ 可用（client_type=WEB）
        而列表里的 `seq`(682330512) / `id`(5779451) 都会被拒：code=1002 Invalid parameter format
    """
    base = str(encoded_url).rstrip("/").rsplit("/", 1)[-1]
    return base.split(".")[0]


def news_detail_by_url(encoded_url: str, client_type: str = "WEB") -> Dict[str, Any]:
    """按列表返回的 `encoded_url` 直接取详情（内部换算 encoded_seq）。"""
    return news_article_detail(news_seq_from_url(encoded_url), client_type)


def news_article_detail(encoded_seq: str, client_type: str = "WEB") -> Dict[str, Any]:
    """资讯详情（必填 client_type=WEB/WEB_ENCRYPTED/PC/PC_LIST + encoded_seq）。

    `encoded_seq` 必须是 **URL 文件名主体**（见 `news_seq_from_url`），
    传列表里的 `seq`/`id` 会 1002。
    """
    return get("/api/news/article/detail",
               {"client_type": client_type, "encoded_seq": encoded_seq})


def news_anomaly_analysis(begin: str, end: str) -> List[Dict[str, Any]]:
    """日期范围异动解读（**日期用 yyyy-MM-dd 字符串**，不是毫秒；返回 data.items）。"""
    d = get("/api/news/anomaly/analysis",
            {"begin_date": _ymd(begin), "end_date": _ymd(end)})
    return d.get("items") or []


# ============ 全市场 Parquet 导出 / 基金 ============
_DUMP_IDS = {"daily-k": "a_share_daily_k_1d_none_10y",
             "daily-k-10d": "a_share_daily_k_1d_none_10d",
             "adjustment-factors": "a_share_adjustment_factors_event_none_all"}


def dump_url(kind: str = "daily-k") -> str:
    """全市场 Parquet 预签名 URL（**5 分钟有效**，勿落盘/勿打印/勿缓存）。

    响应字段名官方文档未固定，按候选键兜底：presigned_url / download_url / url。
    """
    if kind not in _DUMP_IDS:
        raise ValueError("kind ∈ %s" % (tuple(_DUMP_IDS),))
    d = get("/api/dump/market-dumps/%s/download-url" % kind)
    for k in ("presigned_url", "download_url", "url", "signed_url"):
        if d.get(k):
            return str(d[k])
    raise HithinkError(-2, "download-url 响应无可识别字段 keys=%s" % sorted(d.keys()))


def dump_meta(kind: str = "daily-k") -> Dict[str, Any]:
    """同上的完整响应（用于探针查看字段名，不含 URL 内容）。"""
    d = get("/api/dump/market-dumps/%s/download-url" % kind)
    return {k: (("<url len=%d>" % len(v)) if isinstance(v, str) and len(v) > 60 else v)
            for k, v in d.items()}


def fund_snapshot(codes: Iterable[str]) -> List[Dict[str, Any]]:
    """场内基金（ETF/LOF）行情快照（≤100 只）。

    实测：参数名是 **`thscode`**（单数、逗号分隔多个），不是 thscodes。
    """
    cs = [to_thscode(c) for c in codes]
    out: List[Dict[str, Any]] = []
    for i in range(0, len(cs), 100):
        d = get("/api/fund/market/snapshot", {"thscode": ",".join(cs[i:i + 100])})
        out += d.get("item") or []
    return out
