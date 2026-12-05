# -*- coding: utf-8 -*-
"""复盘 v2：**同花顺口径优先** + 26 个因素项（M/I/C/X）组织结构。

用法：py run_review_ths.py [YYYYMMDD]      # 默认 20261125（周三）

数据源（**东财仅在 THS 无对应接口时使用，并在报告标注**）：
    涨停池        THS dataapi/limit_up/limit_up_pool（含涨停理由 reason_type / 换手 / 封单 / 连板）
    炸板·跌停池   东财 push2ex（THS 无对应接口，标注）
    指数          baostock（非东财）
    行业/概念/地域 本地 THS 缓存（ths_stock_concepts.json / ths_industry_map.json）

产物：output/review_<date>_ths.txt
"""
from __future__ import annotations

import io
import json
import os
import sys
from collections import Counter

import pandas as pd
import requests

UA_THS = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
          "Referer": "https://data.10jqka.com.cn/"}
# 同花顺登录 Cookie：优先环境变量 THS_COOKIE，其次 config/ths_cookie.txt（已 gitignore）
_THS_CK = os.environ.get("THS_COOKIE", "").strip()
if not _THS_CK:
    try:
        _THS_CK = io.open(os.path.join("config", "ths_cookie.txt"), encoding="utf-8").read().strip()
    except Exception:  # noqa: BLE001
        _THS_CK = ""
if _THS_CK:
    UA_THS["Cookie"] = _THS_CK
UA_EM = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
UT = "7eea3edcaed734bea9cbfc24409ed989"
FIELDS = ("199112,10,9001,330323,330324,330325,9002,330329,133971,133970,"
          "1968584,3475914,9004,9005")

D = sys.argv[1] if len(sys.argv) > 1 else "20261125"
from src.data import source_priority as SP  # noqa: E402  §0.5 ⑦-1 台账
PREV = (pd.Timestamp(D) - pd.tseries.offsets.BDay(1)).strftime("%Y%m%d")
OUT = "output/review_%s_ths.txt" % D
os.makedirs("output", exist_ok=True)
O = io.open(OUT, "w", encoding="utf-8")
_WARN0 = []                      # 取数告警（写正文开头）
_SRC_POOL: list = []              # 涨停池实际来源（hithink / ths_web）

def log(s=""):
    O.write(str(s) + "\n")
    O.flush()


# --- 阶段计时（v7.07）：定位逐票请求的真实耗时 ---
import time as _time

_TMARK = []
_T0 = _time.time()
_TLAST = [_T0]

def mark(name):
    _now = _time.time()
    _TMARK.append((name, _now - _TLAST[0]))
    _TLAST[0] = _now

def ths_pool(date):
    """返回 (明细, 明细条数, payload)。**官方 API 优先，网页池兜底**（v7.06）。

    官方优先：不受网页 WAF/限流影响，字段更全（涨停原因/峰值封单/是否 ST）；
    网页兜底：无 Key 时仍能跑。
    差异（显式记录）：官方池**无换手率**、**无涨停类型**（一字/换手/T 字），且**含 ST**。
    """
    try:
        from src.data import hithink as H

        if H.enabled():
            from src.data import ths_pool_official as PO

            rows, total, payload = PO.zt_rows(date)
            if rows:
                _SRC_POOL.append("hithink")
                _num = payload.get("_stat_num")
                _stn = int(payload.get("_st_n") or 0)
                if _stn:
                    _WARN0.append("[%s]涨停池=官方（ST %d 只已单列，不计入家数）" % (date, _stn))
                if _num and int(_num) != len(rows):
                    _WARN0.append("[%s]官方统计 %s 家 vs 池明细 %d 条（差 %+d，含 15:00 尾盘竞价封板）"
                                  % (_num, len(rows), len(rows) - int(_num)))
                return rows, int(_num or total or len(rows)), payload
    except Exception as _e:  # noqa: BLE001
        _WARN0.append("官方涨停池失败（%s）→ 网页兜底" % type(_e).__name__)
    from src.data.ths_pool import fetch_limit_pool

    r = fetch_limit_pool(date)
    if not r["rows"]:
        _WARN0.append("[%s]THS 涨停池为空" % date)
    _SRC_POOL.append("ths_web")
    return r["rows"], int(r["total"] or len(r["rows"])), r["payload"]

def ths_pool_agg(date):
    """THS 池聚合字段（**优先源**）：涨停/炸板(open_num)/跌停 家数。

    接口在 `limit=5` 时返回 `limit_up_count` / `limit_down_count`：
        limit_up_count.today.num        = 涨停家数
        limit_up_count.today.history_num= 触板总数（涨停 + 炸板）
        limit_up_count.today.open_num   = 炸板（开板）家数
        limit_down_count.today.num      = 跌停家数
    ⚠️ §0.5 要求「同花顺优先」：本函数是**第一顺位**，取不到才降级东财 `push2ex`。
    """
    u = ("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool?page=1&limit=5"
         "&field=%s&filter=HS,GEM2STAR&order_field=330324&order_type=0&date=%s"
         % (FIELDS, date))
    try:
        d = (requests.get(u, headers=UA_THS, timeout=10).json() or {}).get("data") or {}
        up = (d.get("limit_up_count") or {}).get("today") or {}
        dn = (d.get("limit_down_count") or {}).get("today") or {}
        zb = up.get("open_num")
        if zb is None and up.get("history_num") is not None and up.get("num") is not None:
            zb = int(up["history_num"]) - int(up["num"])
        return {"zt": up.get("num"), "zb": zb, "dt": dn.get("num")}
    except Exception:  # noqa: BLE001
        return {}


def em_pool(kind, date, size=400):
    """东财池（**兜底源**，仅在 THS 聚合字段缺失时使用；使用时会写告警）。"""
    try:
        r = requests.get("https://push2ex.eastmoney.com/getTopic%sPool" % kind,
                         params={"ut": UT, "dpt": "wz.ztzt", "Pageindex": "0",
                                 "pagesize": str(size), "sort": "fbt:asc", "date": date},
                         headers=UA_EM, timeout=10)
        d = (r.json() or {}).get("data") or {}
        return d.get("pool") or [], int(d.get("tc") or 0)
    except Exception:  # noqa: BLE001
        return [], 0


zt, zt_n, ZT_PAYLOAD = ths_pool(D)
mark("①涨停池")
# ---- 炸板 / 跌停：**家数以同花顺池聚合为准**（§0.5 同花顺优先）；
#      个股级明细只有东财有 → 明细仍取东财，并在报告标注「仅明细」
AGG = (ZT_PAYLOAD.get("limit_up_count") and {"zt": (ZT_PAYLOAD["limit_up_count"].get("today") or {}).get("num"),"zb": (ZT_PAYLOAD["limit_up_count"].get("today") or {}).get("open_num"),"dt": ((ZT_PAYLOAD.get("limit_down_count") or {}).get("today") or {}).get("num")}) if (_SRC_POOL and _SRC_POOL[-1] == "hithink") else ths_pool_agg(D)
_zb_rows, _zb_tc = None, None
_dt_rows, _dt_tc = None, None
try:
    from src.data import hithink as _H

    if _H.enabled():
        from src.data import ths_pool_official as _PO

        _zb_rows, _zb_tc = _PO.zb_rows(D)
        _dt_rows, _dt_tc = _PO.dt_rows(D)
except Exception:  # noqa: BLE001
    _zb_rows, _dt_rows = None, None
if _zb_rows is None:
    _zb_rows, _zb_tc = em_pool("ZB", D)
if _dt_rows is None:
    _dt_rows, _dt_tc = em_pool("DT", D)
zb, dt = _zb_rows, _dt_rows
zb_n = AGG.get("zb") if AGG.get("zb") is not None else _zb_tc
dt_n = AGG.get("dt") if AGG.get("dt") is not None else _dt_tc
ZB_SRC = "THS 池 open_num" if AGG.get("zb") is not None else "东财 push2ex"
DT_SRC = "THS 池 limit_down_count" if AGG.get("dt") is not None else "东财 push2ex"
THS_DT = AGG.get("dt")
SP.record("涨停池", "ths")
SP.record("炸板家数", "ths" if AGG.get("zb") is not None else "em",
          "" if AGG.get("zb") is not None else "THS 池 open_num 缺失，降级东财 push2ex")
SP.record("跌停家数", "ths" if AGG.get("dt") is not None else "em",
          "" if AGG.get("dt") is not None else "THS 池 limit_down_count 缺失，降级东财")
_EM_REASON = ("未配置 HITHINK_FINANCE_API_KEY（官方 limit-break-pool / limit-down-pool "
              "可取个股级明细），降级东财 push2ex")
SP.record("炸板明细", "em", _EM_REASON)
SP.record("跌停明细", "em", _EM_REASON)
if AGG.get("zb") is None or AGG.get("dt") is None:
    _WARN0.append("家数降级东财（§0.5 例外）：炸板=%s｜跌停=%s" % (ZB_SRC, DT_SRC))
if AGG.get("zb") is not None and _zb_tc and abs(int(_zb_tc) - int(zb_n)) > 0:
    _WARN0.append("炸板家数差异：THS %s vs 东财明细 %s（以 THS 为准，明细仅列东财池）"
                  % (zb_n, _zb_tc))
pzt, _, _ = ths_pool(PREV)
pzt_codes = {str(x.get("code")).zfill(6) for x in pzt}
today_codes = {str(x.get("code")).zfill(6) for x in zt}

# 最高板：池历史里的 max_board（按 high_days 值）与「当前连板」是两个口径，并列展示
POOL_MAX = None
try:
    from src.data import compat as _compat
    for _it in _compat.load_pool_history_list("ths"):
        if _it.get("date") == D:
            POOL_MAX = int(_it.get("max_board") or 0) or None
            break
except Exception:  # noqa: BLE001
    pass

# ---- THS 本地：行业 / 概念 / 地域 ----
# v7.10：改用 pickle 快照（src/data/sector_cache.py），源文件更新时自动重建
from src.data.sector_cache import load as _load_sector_index  # noqa: E402

SC, IND3, REG, CONC = _load_sector_index()
SP.record("行业概念地域", "ths")   # F10 逐股反查缓存（run_ths_concepts.py）

def ths_ind(code):
    it = SC.get(code) or {}
    if not isinstance(it, dict):
        return ("", "", "")
    return (it.get("h1") or "", it.get("h2") or "", it.get("h3") or "")

def ths_reg(code):
    it = SC.get(code) or {}
    return (it.get("r") or "").strip() if isinstance(it, dict) else ""

def ths_conc(code, k=3):
    it = SC.get(code) or {}
    names = (it.get("c") or []) if isinstance(it, dict) else []
    return names

# ---- 指数（统一入口 src/data/sina_quotes.index_snapshot；非东财） ----
from src.data.sina_quotes import index_amount, index_snapshot  # noqa: E402

IDX = {}
_IDX_SRC = "ths"
try:
    from src.data.ths_market import market_snapshot as _ths_snap
    _ts = _ths_snap()                       # 上证 / 创业板指 / 创业板综 / 深证综指
except Exception:  # noqa: BLE001
    _ts = {}
try:
    _sn = index_snapshot()                  # 新浪：补深成指等 THS 缺口
except Exception:  # noqa: BLE001
    _sn = {}
for _nm, _v in _sn.items():
    IDX[_nm] = (_v["close"], _v["pct"])
for _nm in ("上证", "创业板"):                # THS 覆盖（同指数两源差 <0.01%）
    if _nm in _ts:
        IDX[_nm] = (_ts[_nm]["close"], _ts[_nm]["pct"])
if not _ts:
    _IDX_SRC = "sina"
SP.record("指数快照", _IDX_SRC,
          "" if _IDX_SRC == "ths" else "THS today.js 全部取不到，降级新浪简版行情")
if _IDX_SRC == "ths" and "深成" in IDX:
    _WARN0.append("深成指用新浪：THS zs_399001 返回 502（该指数 THS 无端点）")


def board_of(hd):
    """'4天3板' → 3；'首板' → 1"""
    try:
        return int(str(hd).split("板")[0].split("天")[-1])
    except Exception:  # noqa: BLE001
        return 1

def fbt_of(x):
    t = x.get("first_limit_up_time")
    if isinstance(t, str) and len(t) == 5 and t[2] == ":":
        return t                      # 官方 API 直接给 HH:MM（v7.06）
    try:
        ts = pd.to_datetime(int(t), unit="s", utc=True).tz_convert("Asia/Shanghai")
        return ts.strftime("%H:%M")
    except Exception:  # noqa: BLE001
        return "-"

rows = []
for x in zt:
    c = str(x.get("code")).zfill(6)
    h1, h2, h3 = ths_ind(c)
    rows.append({
        "code": c, "name": x.get("name"), "board": board_of(x.get("high_days")),
        "hd": x.get("high_days"), "type": x.get("limit_up_type"),
        "fbt": fbt_of(x), "open_num": int(x.get("open_num") or 0),
        "order_amount": float(x.get("order_amount") or 0),
        "turnover": (float(x["turnover_rate"]) if x.get("turnover_rate") is not None else None),   # 官方池无 → None，不编 0
        "reason": x.get("reason_type") or "", "h1": h1, "h2": h2, "h3": h3,
        "region": ths_reg(c), "conc": ths_conc(c),
    })
zrows = []
for x in zb:
    c = str(x.get("c")).zfill(6)
    h1, h2, h3 = ths_ind(c)
    zrows.append({"code": c, "name": x.get("n"), "h1": h1, "h2": h2, "h3": h3,
                  "region": ths_reg(c), "conc": ths_conc(c),
                  "fund": (float(x["fund"]) if x.get("fund") is not None else None),  # 官方无封单额
                  "zbc": int(x.get("zbc") or 0),
                  "fbt": (x.get("fbt") if isinstance(x.get("fbt"), str) else int(x.get("fbt") or 0))})
# ---- 连板高度 / 反包板（用**带代码的池历史**逐日回溯；不靠猜） ----
# 口径（v6.79 修正）：连板 = 昨日涨停 ∩ 今日涨停，再向前逐日连续；
#   旧实现用 `_rv_data.json` 的 hist，而该缓存只到 11-25（缺 11-26）→ 连板少算 18 家
#   （2026-11-27：真连板 29 家，旧口径只报 11 家）。现优先用 pool_history_ths.json 的 zt_codes。
ZT_BY_DATE = {}
ZBC_BY_DATE = {}
try:
    from src.data import compat as _compat
    for _it in _compat.load_pool_history_list("ths"):
        if _it.get("date") and _it.get("zt_codes"):
            ZT_BY_DATE[_it["date"]] = set(_it["zt_codes"])
except Exception:  # noqa: BLE001
    pass
HIST = {}
try:
    HIST = (json.load(open("_rv_data.json", encoding="utf-8")).get("hist") or {})
    for _d, _h in HIST.items():
        if _h.get("zb_pool"):
            ZBC_BY_DATE[_d] = {str(x.get("c") or x.get("code") or "").zfill(6)
                               for x in _h["zb_pool"]}
        if _d not in ZT_BY_DATE and _h.get("zt_pool"):
            ZT_BY_DATE[_d] = {str(x.get("c") or x.get("code") or "").zfill(6)
                              for x in _h["zt_pool"]}
except Exception:  # noqa: BLE001
    pass
DATES = sorted(ZT_BY_DATE)
# 历史缓存里没有「今日」时，用本轮抓取结果补上，保证从「前一交易日」起算
if D not in ZT_BY_DATE and today_codes:
    ZT_BY_DATE[D] = set(today_codes)
    DATES = sorted(ZT_BY_DATE)


def _prev_dates(d, n=15):
    """d 之前（不含 d）的日期，由近及远；d 不在历史里时按日期比较取更早者。"""
    if d in DATES:
        i = DATES.index(d)
        return DATES[max(0, i - n):i][::-1]
    earlier = [x for x in DATES if x < d]
    return earlier[-n:][::-1]


PD = _prev_dates(D)


def _in_pool(d, key, code):
    if key == "zt_pool":
        return code in ZT_BY_DATE.get(d, ())
    return code in ZBC_BY_DATE.get(d, ())


for r in rows:
    c = r["code"]
    n = 0
    for d in PD:                                # 连续涨停天数（从**前一交易日**起算）
        if _in_pool(d, "zt_pool", c):
            n += 1
        else:
            break
    r["lbc"] = n + 1                            # 今日也算 1 板
    y = PD[0] if PD else None
    if r["lbc"] >= 2:
        r["kind"] = "连板"
    elif y and _in_pool(y, "zb_pool", c):
        r["kind"] = "反包(昨炸板)"
    elif any(_in_pool(d, "zt_pool", c) for d in PD[:15]):
        r["kind"] = "断板反包"
    else:
        r["kind"] = "首板"
for z in zrows:
    z["lbc"] = 0

# ---- C5 60 日位置（默认新浪日线；`--fast` 用本地 pkl，零网络，便于受限环境） ----
from concurrent.futures import ThreadPoolExecutor  # noqa: E402

from src.data.sina_quotes import daily_bars, position_60  # noqa: E402

FAST = "--fast" in sys.argv
POS = {}


def _pos_from_pkl(c):
    """本地 pkl 算 60 日位置（与 position_60 同口径：close 在 [最低,最高] 的百分位）。

    v7.07：改用 `load_bars()`（带进程内缓存），避免对 500 只票各做一次 glob+read_pickle。
    """
    try:
        from src.data.review_bars import load_bars

        df = load_bars(c)
        if df is None or len(df) < 5:
            return None
        w = df.tail(60)
        lo, hi = float(w["low"].min()), float(w["high"].max())
        close = float(w["close"].iloc[-1])
        ret20 = None
        if len(df) >= 21:
            base = float(df["close"].iloc[-21])
            ret20 = 100 * (close / base - 1) if base else None
        return {"pos60": round(0.0 if hi <= lo else 100 * (close - lo) / (hi - lo), 1),
                "close": close, "high60": hi, "low60": lo,
                "ret20": round(ret20, 2) if ret20 is not None else None,
                "bars": len(w), "last_day": str(pd.to_datetime(df["date"].iloc[-1]).date())}
    except Exception:  # noqa: BLE001
        return None


def _pos_one(c):
    try:
        if FAST:
            return c, _pos_from_pkl(c)
        return c, position_60(daily_bars(c, 70))
    except Exception:  # noqa: BLE001
        return c, None


with ThreadPoolExecutor(max_workers=6) as ex:
    for c, p in ex.map(_pos_one, [r["code"] for r in rows]):
        if p:
            POS[c] = p
if FAST:
    _WARN0.append("--fast：C5 位置用本地 pkl（零网络），与新浪口径一致但可能少 1~2 个交易日")

# ---- 情绪温度 T / ΔT（涨停池 60 日分位） ----
TEMP, STAGE, CAP = None, None, None
try:
    from src.config import CONFIG as _CFG
    from src.factors.pool_temp import temperature
    from src.factors.sentiment import classify_cycle_temperature

    # v7.08：T/ΔT 优先用**官方**池历史（limit-up-statistics，250 个交易日、与 App 同口径）；
    # 缺失或当日不在其中时回退抓取序列（pool_history_ths）。
    _HIST_SRC = "抓取"
    _hist = None
    # v7.30：优先用**收盘后回补**的官方池（special-data/*-pool，收盘口径完整），
    # 其次才用 limit-up-statistics 序列——后者若在盘中生成，最后一日会是残缺快照
    # （实测 2026-12-01 盘中 10:23 抓到 55 家涨停/9 家炸板，收盘实为 71/37，
    #  ΔT 由 +7.32 变 −7.96，阶段从 fermentation 翻成 divergence）。
    try:
        _sh = pd.read_csv("data/cache/sentiment_history.csv", dtype={"date": str})
        _row = _sh[_sh["date"].astype(str) == D]
        if len(_row):
            _r = _row.iloc[-1]
            TEMP = {"temperature": None if pd.isna(_r.get("temperature")) else float(_r["temperature"]),
                    "temperature_delta": (None if pd.isna(_r.get("temperature_delta"))
                                          else float(_r["temperature_delta"])),
                    "zhaban_rate": (None if pd.isna(_r.get("zhaban_rate"))
                                    else float(_r["zhaban_rate"])),
                    "window": 60, "src": "官方池（收盘回补）"}
            _HIST_SRC = "官方池"
            _pct = {}
            for _k, _lab in (("p_zt_count", "涨停"), ("p_max_board", "最高板"),
                             ("p_prev_zt_premium", "溢价"), ("p_zhaban_rate", "炸板率"),
                             ("p_limit_up_down_ratio", "涨跌停比")):
                if _k in _sh.columns and not pd.isna(_r.get(_k)):
                    _pct[_lab] = round(float(_r[_k]), 0)
            TEMP["parts"] = None
            TEMP["pct"] = _pct
            STAGE = str(_r.get("stage") or "") or None
            CAP = float(((_CFG.get("position") or {}).get("cycle_cap") or {}).get(STAGE, 0) or 0)
    except Exception:  # noqa: BLE001
        TEMP = None
    if TEMP is None:
        try:
            from src.data import compat as _compat
            _off = _compat.load_pool_history_list("official")
            if any(str(x.get("date")) == D and x.get("zt") is not None for x in _off):
                _hist, _HIST_SRC = _off, "官方"
        except Exception:  # noqa: BLE001
            _hist = None
        if _hist is None:
            from src.data import compat as _compat
            _hist = _compat.load_pool_history_list("ths")
        TEMP = temperature(_hist, D)
        STAGE = classify_cycle_temperature({"temperature": TEMP.get("temperature"),
                                            "temperature_delta": TEMP.get("temperature_delta"),
                                            "zhaban_rate": TEMP.get("zhaban_rate")})
        CAP = float(((_CFG.get("position") or {}).get("cycle_cap") or {}).get(STAGE, 0) or 0)
except Exception as e:  # noqa: BLE001
    TEMP = {"error": type(e).__name__}

# ---- 主线 / 支线（概念命中率 × 家数，配合涨停理由提催化） ----
heat = []
for n, cs in CONC.items():
    hit = today_codes & cs
    if not hit:
        continue
    heat.append({"name": n, "n": len(hit), "tot": len(cs),
                 "ratio": len(hit) / len(cs), "codes": hit})
heat.sort(key=lambda x: (-x["n"], -x["ratio"]))
MAIN = [h for h in heat if h["n"] >= 8 and h["ratio"] >= 0.03][:3]
SUB = [h for h in heat if h["n"] >= 3 and h not in MAIN][:5]
reason_of = {r["code"]: r["reason"] for r in rows}

def _catalysts(codes, top=6):
    kw = Counter()
    for c in codes:
        for p in str(reason_of.get(c, "")).replace("+", "|").split("|"):
            p = p.strip()
            if p:
                kw[p] += 1
    return kw.most_common(top)

# ================= 报告 =================
WD = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")[pd.Timestamp(D).weekday()]

# ---------- 预取资金面（按净额排序，供 TL;DR 与正文共用） ----------
CF_IN, CF_OUT, HF_IN, HF_OUT, LH = [], [], [], [], []
try:
    from src.factors.ths_fund import fetch_fund_flow, fetch_longhu

    CF_IN = fetch_fund_flow("concept", 1, "desc")[:5]
    CF_OUT = fetch_fund_flow("concept", 1, "asc")[:5]
    HF_IN = fetch_fund_flow("industry", 1, "desc")[:5]
    HF_OUT = fetch_fund_flow("industry", 1, "asc")[:4]
    LH = fetch_longhu()
except Exception:  # noqa: BLE001
    pass

_zts = [x for x in zt if isinstance(x, dict)]
_T = None
try:
    if TEMP and TEMP.get("temperature") is not None and TEMP.get("src") == "官方池（收盘回补）":
        # 收盘回补分支：TEMP 已含 T / ΔT / 炸板率，不再重算
        _T = TEMP
    else:
        from src.factors.pool_temp import temperature as _temp
        _T = _temp(_hist, D)
except Exception:  # noqa: BLE001
    pass

# 指数兜底（新浪失败 → 腾讯）
if not IDX:
    try:
        from src.data.market_flow import fetch_index as _fidx

        _ix = _fidx()
        for _nm, _v in _ix.items():
            if _v.get("close") and _v.get("pct") is not None:
                IDX[_nm] = (_v["close"], _v["pct"])
    except Exception:  # noqa: BLE001
        pass

# 预取 C1~C4 的关键计数（供 TL;DR，不再重复请求）
_ABN, _HI = 0, sum(1 for v in POS.values() if v["pos60"] >= 80)
try:
    from src.data.fin_metrics import load_cache as _fl

    _FIN = _fl()
    _d30 = pd.Timestamp(D) - pd.Timedelta(days=30)
    _d7 = pd.Timestamp(D) + pd.Timedelta(days=7)     # 公告常次日发布，窗口后留 7 天
    for _c in today_codes:
        if _c not in _FIN:
            continue
        for _ev in (_FIN[_c].get("events") or []):
            try:
                _ed = pd.Timestamp(_ev.get("date"))
            except Exception:  # noqa: BLE001
                continue
            if _d30 <= _ed <= _d7 and "异常波动" in (_ev.get("text") or ""):
                _ABN += 1
                break
except Exception:  # noqa: BLE001
    pass

# ---------- 预取（供摘要/结论；正文不再重复定义） ----------
from src.factors.chain_breakdown import chain_breakdown, format_chain_breakdown  # noqa: E402

_META = {c: (SC.get(c) if isinstance(SC.get(c), dict) else {}) for c in today_codes}
_NAMES = {r["code"]: r["name"] for r in rows}
_REASONS = {r["code"]: r["reason"] for r in rows}

fbt_bins = Counter()
for _r in rows:
    _t = _r["fbt"]
    if _t == "-":
        fbt_bins["未知"] += 1
    else:
        _hhmm = int(_t.replace(":", ""))
        fbt_bins["竞价" if _hhmm <= 925 else "9:30-10:00" if _hhmm < 1000 else
                 "10:00-11:30" if _hhmm < 1130 else "13:00-14:00" if _hhmm < 1400 else "14:00 后"] += 1

# ---------- 补日线（同花顺优先）→ dev10/dev30 与近 20 日涨停次数 ----------
DEV_ENSURE = {"_": "skipped"}
mark("②炸板/跌停/板块缓存")
DEV_STAT = {}
try:
    from src.data.review_bars import (ensure_bars, dev_pack, limit_up_count,
                                      load_bars, load_index_map, trading_calendar)
    from src.utils import get_limit_pct

    _codes = [r["code"] for r in rows] + [z["code"] for z in zrows]
    if "--no-fetch" not in sys.argv:
        DEV_ENSURE = ensure_bars(_codes, D)                 # 只补「今日涨停+炸板」这些票
    _im = load_index_map(["000002", "399107", "399102", "000688", "899050"], 70)
    _end = "%s-%s-%s" % (D[:4], D[4:6], D[6:8])
    _cal = trading_calendar(_im, _end)
    for _r in rows + zrows:
        _r.update(dev_pack(_r["code"], _im, _end, _cal))
        try:
            _lim = float(get_limit_pct(_r["code"])) * 100.0
        except Exception:  # noqa: BLE001
            _lim = 10.0
        _r["lu20"] = limit_up_count(load_bars(_r["code"]), _end, 20, _lim)
    DEV_STAT = _im
except Exception as _e:  # noqa: BLE001
    _WARN = ["补日线/偏离值失败 %s" % type(_e).__name__]
mark("③补日线+偏离值")

# ---------- 全市场成交额（统一入口：沪深京三市，亿元） ----------
AMT = {}
_AMT_SRC = "ths"
try:
    from src.data.ths_market import market_amount as _ths_amt
    _a = _ths_amt()
    if _a.get("sh"):
        AMT = {"sh": _a["sh"], "sz": _a["sz"], "hs": _a["hs"]}
except Exception:  # noqa: BLE001
    pass
if not AMT:
    _AMT_SRC = "sina"
    try:
        AMT = index_amount()
    except Exception:  # noqa: BLE001
        pass
try:                                        # 北证：THS zs_899050 404/504 → 新浪简版
    _bj = index_amount().get("bj") or 0.0
except Exception:  # noqa: BLE001
    _bj = 0.0
if _bj:
    AMT["bj"] = _bj
    AMT["hsz"] = AMT.get("hs", 0) + _bj
    AMT["total"] = AMT["hsz"]
    SP.record("北证成交额", "sina", "THS zs_899050 返回 404/504（实测），用新浪 s_bj899050")
SP.record("当日成交额", _AMT_SRC,
          "" if _AMT_SRC == "ths" else "THS today.js 未返回，降级新浪简版行情")

log("# %s（%s）复盘｜同花顺口径 + 26 因素项" % (D, WD))
for _w in (_WARN0 + (globals().get("_WARN") or [])):
    log("⚠️ %s" % _w)
log("数据源优先级：**同花顺 > 东财 > 其他**（§0.5）；本报告实际使用 —— "
    "涨停池=THS｜**炸板/跌停家数=THS 池聚合（open_num / limit_down_count）**，个股明细=东财｜指数/成交额=新浪（沪深京）｜"
    "个股日线=THS 前复权｜基准指数=腾讯｜行业/概念/地域=THS 缓存｜估值=腾讯｜财务=新浪")
log()

# ---------- TL;DR ----------
log("## ★ 关键信息（先看这一段）")
try:
    idx_txt = " ｜ ".join("%s %+.2f%%" % (k, v[1]) for k, v in IDX.items())
    log("  **指数**：%s" % (idx_txt or "N/A"))
    if AMT.get("hsz"):
        log("  **成交额**：沪深京 **%.0f 亿**（沪 %.0f ｜ 深 %.0f ｜ 北 %.0f）"
            % (AMT["hsz"], AMT["sh"], AMT["sz"], AMT["bj"]))
    zb_r = (zb_n / (zt_n + zb_n) * 100) if (zt_n + zb_n) else 0
    log("  **情绪**：涨停 **%d**｜炸板 %d（率 %.0f%%）｜**跌停 %d**%s｜最高 %d 板%s｜连板 %d｜晋级率 %.0f%%"
        % (zt_n, zb_n, zb_r, dt_n,
           ("（THS 口径 %d）" % THS_DT) if THS_DT is not None and THS_DT != dt_n else "",
           max((r["lbc"] for r in rows), default=0),
           ("（池口径 %d）" % POOL_MAX) if POOL_MAX and POOL_MAX != max((r["lbc"] for r in rows), default=0) else "",
           sum(1 for r in rows if r["lbc"] >= 2),
           100 * len(pzt_codes & today_codes) / len(pzt_codes) if pzt_codes else 0))
    _dv = [r for r in rows if r.get("dev10") is not None]
    if _dv:
        log("  **偏离值**（dev10 口径，%d/%d 只有日线）：≥80%% **%d 家**｜≥100%% **%d 家**｜"
            "dev30 ≥160%% **%d 家**｜dev30 ≥200%% **%d 家**"
            % (len(_dv), len(rows),
               sum(1 for r in _dv if r["dev10"] >= 80),
               sum(1 for r in _dv if r["dev10"] >= 100),
               sum(1 for r in _dv if (r.get("dev30") or 0) >= 160),
               sum(1 for r in _dv if (r.get("dev30") or 0) >= 200)))
    if _T and not _T.get("error"):
        from src.factors.sentiment import classify_cycle_temperature as _cls
        _stage = _cls({"temperature": _T.get("temperature"),
                       "temperature_delta": _T.get("temperature_delta"),
                       "zhaban_rate": _T.get("zhaban_rate")})
        _CAP = float(((_CFG.get("position") or {}).get("cycle_cap") or {}).get(_stage, 0) or 0) \
            if "_CFG" in dir() else 0
        log("  **温度**：T=%.1f（ΔT %+.1f）→ 阶段 **%s**，仓位上限 %.0f%%%s"
            % (_T["temperature"], _T.get("temperature_delta") or 0, _stage, 100 * _CAP,
               "（⚠️ 该 T 落在文档未定义区间，见 X1 注）"
               if _stage == "ice" and 20 <= (_T["temperature"] or 0) < 45 else ""))
    top_zt = sorted(rows, key=lambda x: -x["lbc"])[:3]
    if top_zt:
        log("  **最高标**：%s" % "、".join(
            "%s %s（%s，%d板，封单%.2f亿）" % (r["name"], r["code"], r["kind"], r["lbc"],
                                          r["order_amount"] / 1e8) for r in top_zt))
    if MAIN:
        log("  **主线**：%s" % "、".join("%s（%d家·命中%.1f%%）" % (h["name"], h["n"], 100 * h["ratio"])
                                    for h in MAIN))
    if CF_IN or CF_OUT:
        log("  **资金（按净额排序）**：概念流入最大 %s ｜ 流出最大 %s"
            % ("、".join("%s %+.0f亿" % (x["name"], x["net"]) for x in CF_IN[:3]),
               "、".join("%s %+.0f亿" % (x["name"], x["net"]) for x in CF_OUT[:3])))
    if HF_IN or HF_OUT:
        log("  **行业资金**：流入 %s ｜ 流出 %s"
            % ("、".join("%s %+.1f亿" % (x["name"], x["net"]) for x in HF_IN[:3]),
               "、".join("%s %+.1f亿" % (x["name"], x["net"]) for x in HF_OUT[:3])))
    hi_pos = _HI
    log("  **风险**：位置≥80%% %d 家｜连板≥3 %d 家｜近3条大事含异常波动公告 %d 家%s"
        % (hi_pos, sum(1 for r in rows if r["lbc"] >= 3), _ABN,
           "｜**外围 %d/%d 下跌**" % (sum(1 for v in OV.values() if (v.get("pct") or 0) < 0), len(OV))
           if "OV" in dir() and OV else ""))
    if MAIN:
        log("  **一句话**：%s 主导（%s），%s；高位票（≥80%%仓位位置）禁隔夜。"
            % (MAIN[0]["name"], "命中率 %.1f%%" % (100 * MAIN[0]["ratio"]),
               ("最高标已 %d 板、炸板率 %.0f%% → 只做早盘不接尾盘"
                % (max((r["lbc"] for r in rows), default=0), zb_r)) if rows else "无涨停"))
except Exception as e:  # noqa: BLE001
    log("  （摘要生成失败：%s）" % type(e).__name__)
log()

# ---------- 结论（由数据规则生成，不人工编） ----------
log("## ★ 结论")
_conc = []
try:
    # ① 风格
    if IDX:
        _s = sorted(IDX.items(), key=lambda kv: -kv[1][1])
        _best, _worst = _s[0], _s[-1]
        if _best[0] in ("创业板", "深成") and _worst[0] == "上证":
            _conc.append("**风格：成长强于权重**（%s %+.2f%% vs %s %+.2f%%）→ 可做小盘/成长，权重不接力。"
                         % (_best[0], _best[1][1], _worst[0], _worst[1][1]))
        elif _best[0] == "上证" and _worst[0] in ("创业板", "深成"):
            _conc.append("**风格：权重抗跌、成长杀跌**（上证 %+.2f%% vs 创业板 %+.2f%%）→ 高低切换，题材股防补跌。"
                         % (IDX.get("上证", (0, 0))[1], IDX.get("创业板", (0, 0))[1]))
        else:
            _conc.append("**风格分化**（%s 最强 %+.2f%%，%s 最弱 %+.2f%%）。"
                         % (_best[0], _best[1][1], _worst[0], _worst[1][1]))
    # ② 情绪性质
    _zbr = (zb_n / (zt_n + zb_n)) if (zt_n + zb_n) else 0
    if dt_n >= zt_n * 0.5:
        _nat = "**跌停潮 / 分歧杀跌**（跌停 %d ≥ 涨停 %d 的一半）" % (dt_n, zt_n)
    elif zt_n >= 100:
        _nat = "**普涨型高潮**（涨停 %d 家）" % zt_n
    elif _zbr >= 0.45:
        _nat = "**高分歧**（炸板率 %.0f%%）" % (100 * _zbr)
    else:
        _nat = "**缩量/结构性**（涨停 %d、炸板率 %.0f%%）" % (zt_n, 100 * _zbr)
    _conc.append("**情绪**：%s；T=%.1f、ΔT %+.1f → 阶段 `%s`，仓位上限 %.0f%%。"
                 % (_nat, (_T or {}).get("temperature") or 0,
                    (_T or {}).get("temperature_delta") or 0, STAGE or "N/A", 100 * (CAP or 0)))
    # ③ 资金去向
    if CF_OUT and CF_IN:
        _conc.append("**资金：从「%s」撤离 → 流入「%s」**（净额排序）；行业流出 %s、流入 %s。"
                     % (CF_OUT[0]["name"], CF_IN[0]["name"],
                        "、".join(x["name"] for x in HF_OUT[:2]) or "-",
                        "、".join(x["name"] for x in HF_IN[:2]) or "-"))
    # ④ 主线性质
    if MAIN:
        _m = MAIN[0]
        _bd = chain_breakdown(_m["codes"], _META, _NAMES, _REASONS, theme=_m["name"])
        _lab = ("**真产业链驱动**（核心行业覆盖 %.0f%%）" % (100 * _bd["cover"])
                if _bd.get("mode") == "chain"
                else "**跨行业标签**（%d 个行业、核心仅 %.0f%%）"
                     % (len([h for h in _META.values() if h.get("h1")]) and
                        len({(_META.get(c) or {}).get("h1") for c in _m["codes"]}),
                        100 * (_bd.get("cover") or 0)))
        _conc.append("**主线：%s**（%d 家 · 命中 %.1f%%）＝ %s；次线 %s。"
                     % (_m["name"], _m["n"], 100 * _m["ratio"], _lab,
                        "、".join(h["name"] for h in MAIN[1:3]) or "无"))
    # ⑤ 动作与风险
    _conc.append("**动作：** 仓位 ≤%.0f%%；位置≥80%% 的 %d 家、连板≥3 的 %d 家禁隔夜；"
                 "最高标 %d 板、首封集中在「%s」→ 只做早盘，不接尾盘冲高。"
                 % (100 * (CAP or 0), _HI, sum(1 for r in rows if r["lbc"] >= 3),
                    max((r["lbc"] for r in rows), default=0),
                    (fbt_bins.most_common(1)[0][0] if fbt_bins else "-")))
except Exception as _e:  # noqa: BLE001
    _conc.append("（结论生成失败：%s）" % type(_e).__name__)
for _i, _c in enumerate(_conc, 1):
    log("  %d. %s" % (_i, _c))
log()

# ---------- M 层 ----------
mark("④取数全部完成")
log("## M 层（宏观，M1~M6）")
log("  M1 货币/流动性：N/A（THS 无公开 M2/DR007 接口）")
log("  M2 信用/社融：N/A（同上）")
log("  M3 交易制度：[硬约束] 主板±10%/创业板·科创板±20%/北交所±30%（2026 修订已取消 ST 5%）")
log("  M4 经济周期：N/A（PMI/PPI 需统计局，本轮未取）")
log("  M5 时间日历：%s；距月末 %d 个交易日"
    % (WD, len(pd.bdate_range(D, "2026-11-30")) - 1))
log("  M6 事件/外围：见下方 M6 外围（腾讯行情，非东财）")
log()

# ---------- I 层 ----------
log("## I 层（中观）")
for nm, (close, pct) in IDX.items():
    log("  I4 %s: %.2f（%+.2f%%）" % (nm, close, pct))
strong = sorted(IDX.items(), key=lambda kv: -kv[1][1])
if IDX:
    log("  I4 风格：%s 最强" % (" > ".join(n for n, _ in strong)))
cnt_h3 = Counter(r["h3"] or "未分类" for r in rows)
cnt_h1 = Counter(r["h1"] or "未分类" for r in rows)
log("  I1/I2 行业（THS 三级，涨停家数）：" + "、".join("%s %d" % (k, v) for k, v in cnt_h3.most_common(6)))
log("  I5 一级行业分布：" + "、".join("%s %d" % (k, v) for k, v in cnt_h1.most_common(5)))
ch = sorted(((n, len(today_codes & cs), len(cs)) for n, cs in CONC.items()),
            key=lambda x: -x[1])[:8]
log("  I5 概念集中度（THS 全量成分）：")
for n, hit, tot in ch:
    log("     %s: 涨停 %d／成分 %d = %.1f%%" % (n, hit, tot, 100 * hit / tot if tot else 0))
log("  I3/I6：N/A（估值分位、北向·ETF 未取）")
# I7 组合体检：纸面账户的事后归因（`risk/post_attribution.py`）
try:
    from src.paper import store as _PS1
    from src.risk.post_attribution import format_report as _fmt1

    _closed1 = _PS1.load_closed()
    _eqc1 = _PS1.load_equity()
    if _closed1 or (not _eqc1.empty):
        _lines1 = [x for x in _fmt1(closed=_closed1,
                                    equity_curve=(_eqc1 if not _eqc1.empty else None),
                                    ).split("\n") if x.strip()]
        log("  I7 组合体检（纸面账户事后归因）：" + " ｜ ".join(_lines1))
    else:
        log("  I7 组合体检：N/A（未建立纸面账户 → 先跑 py run_paper_step.py <T> [--enter]）")
except Exception as _e1:  # noqa: BLE001
    log("  I7 组合体检：N/A（%s）" % type(_e1).__name__)
log()

# ---------- C 层 ----------
log("## C 层（标的）")
if POS:
    pos_list = sorted((v["pos60"], k) for k, v in POS.items())
    hi_pos = sum(1 for v in POS.values() if v["pos60"] >= 80)
    mid = sum(1 for v in POS.values() if 50 <= v["pos60"] < 80)
    low = sum(1 for v in POS.values() if v["pos60"] < 20)
    log("  C5 位置（60 日，新浪日线；覆盖 %d/%d）：≥80%% %d 家｜50~80%% %d 家｜<20%% %d 家｜中位 %.0f%%"
        % (len(POS), len(rows), hi_pos, mid, low, pos_list[len(pos_list) // 2][0]))
    top = sorted(POS.items(), key=lambda kv: -kv[1]["pos60"])[:5]
    log("     最高位置：%s" % "、".join(
        "%s(%.0f%%,20日%+.1f%%)" % (k, v["pos60"], v.get("ret20") or 0) for k, v in top))
else:
    log("  C5 位置（60 日）：N/A（新浪日线取数失败）")
pos = Counter()
for r in rows:
    it = SC.get(r["code"]) or {}
    p = it.get("pos60") if isinstance(it, dict) else None
log("  C6 地位/形态（连板=历史池连续涨停；反包=昨炸板/断板后重新涨停）：")
log("     形态：%s" % " ｜ ".join("%s %d" % (k, v) for k, v in
                              Counter(r["kind"] for r in rows).most_common()))
log("     连板高度分布：%s" % " ｜ ".join("%d板 %d" % (k, v) for k, v in
                                sorted(Counter(r["lbc"] for r in rows).items(), reverse=True)))
_dv = [r for r in rows if r.get("dev10") is not None]
if _dv:
    def _band(v, edges):
        for lo, hi, lab in edges:
            if v is None:
                return "N/A"
            if lo <= v < hi:
                return lab
        return "-"
    d10 = Counter(_band(r["dev10"], [(-1e9, 0, "<0%"), (0, 50, "0~50%"), (50, 80, "50~80%"),
                                     (80, 100, "80~100%"), (100, 1e9, "≥100%")]) for r in _dv)
    d30 = Counter(_band(r.get("dev30"), [(-1e9, 0, "<0%"), (0, 100, "0~100%"), (100, 160, "100~160%"),
                                         (160, 200, "160~200%"), (200, 1e9, "≥200%")]) for r in _dv)
    log("     dev10 分布（红线 100%%）：%s" % " ｜ ".join("%s %d" % (k, v) for k, v in
                                                   sorted(d10.items(), key=lambda kv: kv[0])))
    log("     dev30 分布（红线 200%%）：%s" % " ｜ ".join("%s %d" % (k, v) for k, v in
                                                   sorted(d30.items(), key=lambda kv: kv[0])))
_lu = [r for r in rows if r.get("lu20") is not None]
if _lu:
    log("     近 20 日涨停次数：%s ｜ **多涨停型（≥3 次且非连板）%d 家**"
        % (" ｜ ".join("%s %d" % (k, v) for k, v in Counter(
            "0 次" if r["lu20"] == 0 else "1~2 次" if r["lu20"] < 3 else "3~4 次" if r["lu20"] < 5 else "≥5 次"
            for r in _lu).most_common()),
           sum(1 for r in _lu if r["lu20"] >= 3 and r["lbc"] < 2)))
log("     ⚠️ 连板高度已不是强势股主流判据：红线试探/断板反包型（多涨停但非连续）才是；见 12.3.3 与 C6 专项 §新范式")
# v7.17：把「官方快讯 × 该票涨停原因」命中的新闻，直接贴到候选票那一行
NEWS_BY_CODE: dict = {}
try:
    from src.factors import news_flash as _NF0

    _nc0 = _NF0.load_daily(D)
    if _nc0:
        NEWS_BY_CODE = _NF0.match_by_stock(
            [{"code": r["code"], "name": r["name"], "reason": r["reason"]} for r in rows],
            _nc0, max_per=1)
except Exception:  # noqa: BLE001
    NEWS_BY_CODE = {}
for r in sorted(rows, key=lambda x: (-x["lbc"], -x["order_amount"]))[:10]:
    _nl = NEWS_BY_CODE.get(r["code"]) or []
    _suffix = ("｜📰 " + _nl[0]["title"][:34]) if _nl else ""
    log("     %s %-6s %-8s（%s｜%d板｜近20日%d次涨停）｜dev10 %s / dev30 %s｜%s·%s｜封单 %.2f亿｜换手 %s｜首封 %s｜%s%s"
        % (r["code"], r["name"], r["kind"], r["hd"], r["lbc"],
           r.get("lu20") if r.get("lu20") is not None else -1,
           ("%+.2f%%" % r["dev10"]) if r.get("dev10") is not None else "N/A",
           ("%+.2f%%" % r["dev30"]) if r.get("dev30") is not None else "N/A",
           r["h1"], r["h3"],
           r["order_amount"] / 1e8, ("%.1f%%" % r["turnover"]) if r["turnover"] is not None else "—", r["fbt"], r["reason"][:20], _suffix))
if NEWS_BY_CODE:
    log("     📰 = 官方快讯命中该票涨停原因（%d/%d 只有命中；来源：news_flash_%s.jsonl）"
        % (len(NEWS_BY_CODE), len(rows), D))
log("  C1~C4（同花顺 F10 财务/大事 + 腾讯估值）：见下方「C1~C4 基本面」段")
# C7 联合排序：13.2 反向强势分 × G4 缩量回踩（`signal/joint_rank.py`）
try:
    from src.config import CONFIG as _CFG7
    from src.data.review_bars import load_bars as _lb7
    from src.signal.joint_rank import format_joint_line as _fjl7
    from src.signal.joint_rank import joint_rank as _jr7

    _bars7 = {}
    for _r in rows:
        _d = _lb7(_r["code"])
        if _d is not None and not _d.empty:
            _bars7[_r["code"]] = _d
    _extra7 = {r["code"]: {"name": r["name"], "h3": r["h3"], "hd": r["hd"],
                           "dev10": r.get("dev10")} for r in rows}
    _rank7 = _jr7(_bars7, config=_CFG7, top_n=15, extra=_extra7)
    _w7 = ((_CFG7.get("signal") or {}).get("joint_rank") or {}).get("weights") or {}
    log("  C7 联合排序（13.2 反向分 × G4 缩量回踩；权重 反向%.1f/回踩%.1f；候选 %d 只）：%s"
        % (float(_w7.get("strong", 0.7)), float(_w7.get("pullback", 0.3)),
           len(_rank7), _fjl7(_rank7, 6)))
    _pb7 = [r for r in _rank7 if r.get("pullback")]
    if _pb7:
        log("     今日构成回踩的：%s" % "、".join(
            "%s(反向%.0f)" % (r["code"], r["strong_used"]) for r in _pb7[:5]))
    log("     口径：反向分给「选谁」、回踩给「什么时候」；两者单独都不构成买点（见 13.2.2 / 9.3 G4）")
except Exception as _e7:  # noqa: BLE001
    log("  C7 联合排序：N/A（%s）" % type(_e7).__name__)
log()

# ---------- X 层 ----------
log("## X 层（执行）")
lianban = sum(1 for r in rows if r["lbc"] >= 2)
zb_rate = zb_n / (zt_n + zb_n) if (zt_n + zb_n) else 0
jinji = len(pzt_codes & today_codes)
log("  X1 情绪：涨停 %d｜炸板 %d（率 %.1f%%）｜跌停 %d｜最高 %d 板｜连板 %d｜晋级率 %.0f%%（%d/%d）"
    % (zt_n, zb_n, 100 * zb_rate, dt_n, max((r["lbc"] for r in rows), default=0),
       lianban, 100 * jinji / len(pzt_codes) if pzt_codes else 0, jinji, len(pzt_codes)))
if TEMP and not TEMP.get("error"):
    parts = TEMP.get("parts") or {}
    if parts:
        log("  X1 温度：T=%.1f（%d 日分位·%s序列）｜ΔT=%+.1f｜阶段 %s｜分项 涨停%.0f/封板%.0f/连板%.0f/最高板%.0f/跌停%.0f"
            % (TEMP["temperature"], TEMP.get("window") or 0, _HIST_SRC,
               TEMP.get("temperature_delta") or 0,
               STAGE, parts.get("zt", 0), parts.get("seal_rate", 0), parts.get("lianban", 0),
               parts.get("max_board", 0), parts.get("dt", 0)))
    else:
        _pc = TEMP.get("pct") or {}
        log("  X1 温度：T=%.1f（%d 日分位·%s序列）｜ΔT=%+.1f｜阶段 %s｜分项分位 %s"
            % (TEMP["temperature"], TEMP.get("window") or 0, _HIST_SRC,
               TEMP.get("temperature_delta") or 0, STAGE,
               " / ".join("%s%.0f" % (k, v) for k, v in _pc.items()) or "N/A"))
    if STAGE == "divergence" and 20 <= (TEMP["temperature"] or 0) < 45 and (TEMP.get("temperature_delta") or 0) < 0:
        log("     ℹ️ T 落在 20~45「修复区」但 ΔT<0 → 按 1.6.3 表 B 第 8 行归 divergence（修复区回落）")
else:
    log("  X1 温度：N/A（缺池历史，先跑 py run_pool_history.py --days 75）")
log("  X2 买点（首封时间）：" + " ｜ ".join("%s %d" % (k, v) for k, v in fbt_bins.most_common()))
oa = sorted(r["order_amount"] for r in rows if r["order_amount"] > 0)
if oa:
    log("  X6 可成交（封单额）：中位 %.2f 亿｜合计 %.1f 亿｜开板次数>0 的 %d 家"
        % (oa[len(oa) // 2] / 1e8, sum(oa) / 1e8, sum(1 for r in rows if r["open_num"] > 0)))
log("  X7 排雷：连板≥3 %d 家；位置≥80%% %d 家（C5 覆盖内）"
    % (sum(1 for r in rows if r["lbc"] >= 3),
       sum(1 for v in POS.values() if v["pos60"] >= 80)))
if CAP is not None:
    log("  X4 仓位：阶段 %s → cycle_cap %.0f%%（config.position.cycle_cap）；"
        "单票 ≤30%%、单笔风险 ≤1%%" % (STAGE, 100 * CAP))
else:
    log("  X4 仓位：阶段 N/A → 仅给硬约束：单票 ≤30%、单笔风险 ≤1%")
log("  X5 数据质量：涨停=%s(%d)｜炸板/跌停=%s(%d/%d)｜行业/概念/地域=THS 缓存(5657 只)"
    % ((_SRC_POOL[-1] if _SRC_POOL else "?"), zt_n,
       ("hithink" if _SRC_POOL and _SRC_POOL[-1] == "hithink" else "em"), zb_n, dt_n))
# X4' 盘中风控：纸面账户的实际状态（`risk/in_trade.evaluate`）
try:
    from src.config import CONFIG as _CFG4
    from src.data.review_bars import load_bars as _lb4
    from src.paper import store as _PS4
    from src.risk import in_trade as _IT4

    _book4, _new4 = _PS4.load_book()
    if _new4:
        log("  X4' 盘中风控：N/A（未建立纸面账户 → 先跑 py run_paper_step.py <T>）")
    else:
        _px4 = {}
        for _c4 in list(_book4.lots):
            try:
                _d4 = _lb4(_c4)
                if _d4 is not None and not _d4.empty:
                    _px4[_c4] = float(pd.to_numeric(_d4["close"], errors="coerce").dropna().iloc[-1])
            except Exception:  # noqa: BLE001
                continue
        _eq4 = _book4.equity(_px4)
        _h4 = _PS4.load_equity()
        _peak4 = max([_eq4] + ([float(x) for x in _h4["equity"].tolist()] if not _h4.empty else []))
        _prev4 = float(_h4.sort_values("date")["equity"].iloc[-1]) if not _h4.empty else None
        _day4 = (_eq4 / _prev4 - 1.0) if (_prev4 and _prev4 > 0) else None
        _pos4 = [{"code": _c, "cost": _book4.avg_cost(_c), "price": _px4.get(_c, 0.0)}
                 for _c in _book4.lots]
        _v4 = _IT4.evaluate(positions=_pos4, equity=_eq4, peak_equity=_peak4, day_return=_day4,
                            closed_pnls=[float(x.get("pnl") or 0) for x in _book4.closed],
                            config=_CFG4)
        log("  X4' 盘中风控：开新仓闸门 %s｜减半 %s｜持仓 %d 只｜权益 %.2f｜日收益 %s%s"
            % ("关" if _v4["block_open"] else "开", "是" if _v4["reduce"] else "否",
               len(_pos4), _eq4, "N/A" if _day4 is None else "%+.2f%%" % (100 * _day4),
               ("｜" + "；".join(_v4["notes"])) if _v4["notes"] else ""))
        if _v4["exits"]:
            log("     立即离场：%s" % "、".join("%s(%s)" % (e["code"], e["rule"])
                                          for e in _v4["exits"]))
except Exception as _e4:  # noqa: BLE001
    log("  X4' 盘中风控：N/A（%s）" % type(_e4).__name__)
# X7 红线接近度：强势股「秀肌肉」会贴线试探，这里按 max(dev10/100%, dev30/200%) 排序
_rl = []
for r in rows:
    if r.get("dev10") is None:
        continue
    _red = r.get("red") or {}
    _ratio = _red.get("ratio")
    if _ratio is None:
        _ratio = max((r.get("dev10") or 0) / 100.0, (r.get("dev30") or 0) / 200.0)
    _rl.append((_ratio, r))
if _rl:
    _rl.sort(key=lambda x: -x[0])
    log("  X7 红线占用率 TOP6（官方口径「N 个交易日内」：ratio10=max(dev_n/100%,n=3..10)、"
        "ratio30=max(dev_n/200%,n=3..30)，取大者）：")
    for _ra, r in _rl[:6]:
        _mark = "⚠️越线" if _ra >= 1.0 else ("⚠️贴线" if _ra >= 0.8 else "")
        _rd = r.get("red") or {}
        log("     %s %-6s ratio10 %s ｜ratio30 %s → 红线占比 %.2f%% %s"
            % (r["code"], r["name"],
               ("%.2f%%(n=%s)" % (100 * _rd["ratio10"], _rd.get("worst_n10")))
               if _rd.get("ratio10") is not None else "N/A",
               ("%.2f%%(n=%s)" % (100 * _rd["ratio30"], _rd.get("worst_n30")))
               if _rd.get("ratio30") is not None else "N/A",
               100 * _ra, _mark))
    log("     ℹ️ ≥80.00% 打 ⚠️ 不给优先权；≥100.00% 按 12.3 禁开仓（见 9.3 G8 / 12.3.3.4）")
# X7 严重异动/重点监控：官方名单 ∪ 我们自算（**两个都要列**，官方会漏）
try:
    from src.factors import risk_monitor as RM

    _off = RM.official("current")
    if _off:
        SP.record("严重异动监控", "ths")
    _ours = RM.from_review_rows(rows)
    # 官方名单里、但不在今日候选池的票 → 临时补日线算一遍，避免"自算漏报"被误读为"没问题"
    _in_rows = {r["code"] for r in rows}
    _missing = [x for x in _off if x["code"] not in _in_rows]
    if _missing and DEV_STAT:
        try:
            ensure_bars([x["code"] for x in _missing][:10], D)
            _extra = []
            for x in _missing[:10]:
                _d = dev_pack(x["code"], DEV_STAT, _end, _cal)
                if _d.get("dev10") is not None or _d.get("dev30") is not None:
                    _extra.append({"code": x["code"], "name": x["name"],
                                   "dev10": _d.get("dev10"), "dev30": _d.get("dev30"),
                                   "red": _d.get("red")})
            if _extra:
                _ours = _ours + RM.from_review_rows(_extra, thr=0.0)   # 只要算得出就列出来
        except Exception as _e2:  # noqa: BLE001
            log("     （官方名单补算失败：%s）" % type(_e2).__name__)
    _merged = RM.merge(_off, _ours)
    log("  X7 严重异动/重点监控（官方 ∪ 自算；官方名单**可能遗漏**，故两侧并列）：")
    for _ln in RM.format_lines(_merged):
        log(_ln)
    # 官方名单里出现的票，若在候选池内则把等级补注到明细行（便于交叉核对）
    _offmap = {}
    for x in _off:
        _offmap[x["code"]] = x["level"]
    if _offmap:
        _hit = [r for r in rows if r["code"] in _offmap]
        log("     其中在今日涨停池内的官方监控股 %d 只：%s"
            % (len(_hit), "、".join("%s(%s)" % (r["code"], _offmap[r["code"]]) for r in _hit[:10])
               or "—"))
except Exception as _e:  # noqa: BLE001
    log("  X7 严重异动/重点监控：跳过（%s）" % type(_e).__name__)
log()

# ---------- 资金面 / 情绪面 / 新闻面 ----------
log("## M6 外围市场（腾讯行情，非东财）")
try:
    from src.data.market_flow import fetch_overseas, format_overseas_line

    OV = fetch_overseas()
    log("  " + format_overseas_line(OV))
    neg = [v for v in OV.values() if (v.get("pct") or 0) < 0]
    if OV:
        log("  隔夜风险偏好：%d/%d 下跌 → %s"
            % (len(neg), len(OV), "外围偏空" if len(neg) == len(OV) else
               ("外围偏多" if len(neg) == 0 else "外围分化")))
except Exception as e:  # noqa: BLE001
    log("  M6 取数失败：%s" % type(e).__name__)
log()

log("## I6 ETF 资金（宽基 vs 行业）")
try:
    from src.data.market_flow import fetch_etf, format_etf_line

    EF = fetch_etf()
    log("  " + format_etf_line(EF))
    if EF:
        total = sum((v.get("amount_yi") or 0) for v in EF.values())
        log("  样本 ETF 合计成交 %.1f 亿（%d 只）" % (total, len(EF)))
except Exception as e:  # noqa: BLE001
    log("  I6 取数失败：%s" % type(e).__name__)
log()

try:
    from datetime import date as _date
    from datetime import timedelta as _td

    from src.data.fin_metrics import load_cache as _fin_load

    FIN = _fin_load()
    have = [c for c in today_codes if c in FIN]
    if not have:
        log("  无缓存：先跑 `py run_fin_metrics.py --date %s`" % D)
    else:
        fin = {c: (FIN[c].get("fin") or {}) for c in have}
        val = {c: (FIN[c].get("val") or {}) for c in have}
        roe_neg = [c for c in have if (fin[c].get("roe") is not None and fin[c]["roe"] < 0)]
        pneg = [c for c in have if (fin[c].get("profit_yoy") is not None and fin[c]["profit_yoy"] < 0)]
        debt_hi = [c for c in have if (fin[c].get("debt_ratio") or 0) > 70]
        pe_neg = [c for c in have if (val[c].get("pe_ttm") is not None and val[c]["pe_ttm"] < 0)]
        pe_hi = [c for c in have if (val[c].get("pe_ttm") or 0) > 100]
        pbs = sorted(v["pb"] for v in val.values() if v.get("pb"))
        log("  C1 盈利（覆盖 %d/%d，报告期 %s）：ROE<0 %d 家｜净利负增长 %d 家｜负债率>70%% %d 家"
            % (len(have), len(today_codes), (fin[have[0]].get("period") or "-"),
               len(roe_neg), len(pneg), len(debt_hi)))
        worst = sorted((fin[c].get("profit_yoy") or 0, c) for c in have)[:3]
        log("     净利润增速最差：%s" % "、".join("%s %+.0f%%" % (c, v) for v, c in worst))
        log("  C3 估值：PE<0 %d 家｜PE>100 %d 家｜PB 中位 %s｜市值中位 %s 亿"
            % (len(pe_neg), len(pe_hi),
               ("%.2f" % pbs[len(pbs) // 2]) if pbs else "-",
               ("%.0f" % sorted(v["mktcap_yi"] for v in val.values()
                                if v.get("mktcap_yi"))[max(0, len(val) // 2)]) if val else "-"))
        try:                                     # I3 估值分位（需 pe_history.csv 累积）
            from src.data.fin_metrics import pe_percentile

            pes_pos = sorted(val[c]["pe_ttm"] for c in have
                             if (val[c].get("pe_ttm") or 0) > 0)
            if pes_pos:
                med_pe = pes_pos[len(pes_pos) // 2]
                pct = pe_percentile(med_pe, D)
                if pct:
                    log("     I3 估值分位：涨停池 PE 中位 %.1f → 近 %d 日历史分位 %.0f%%"
                        "（区间 %.0f~%.0f）"
                        % (med_pe, pct["days"], pct["pct"], pct["median_min"], pct["median_max"]))
                else:
                    log("     I3 估值分位：PE 中位 %.1f；历史不足 5 日（pe_history.csv 累积中）"
                        % med_pe)
        except Exception as e:  # noqa: BLE001
            log("     I3 估值分位：N/A（%s）" % type(e).__name__)
        today_d = pd.Timestamp(D)
        near_unlock, recently_cut, abnormal = [], [], []
        for c in have:
            for u in (FIN[c].get("unlock") or []):
                try:
                    ud = pd.Timestamp(u["date"])
                except Exception:  # noqa: BLE001
                    continue
                if today_d <= ud <= today_d + _td(days=90):
                    near_unlock.append("%s(%s)" % (c, u["date"][5:]))
                    break
            for ev in (FIN[c].get("events") or []):
                txt = ev.get("text") or ""
                try:
                    ed = pd.Timestamp(ev["date"])
                except Exception:  # noqa: BLE001
                    continue
                if today_d - _td(days=90) <= ed <= today_d:
                    if any(k in txt for k in ("减持", "质押", "解禁")):
                        recently_cut.append(c)
                        break
            _abn_hit = False
            for _ev in (FIN[c].get("events") or []):
                try:
                    _ed2 = pd.Timestamp(_ev.get("date"))
                except Exception:  # noqa: BLE001
                    continue
                if (today_d - _td(days=30)) <= _ed2 <= (today_d + _td(days=7)) \
                        and "异常波动" in (_ev.get("text") or ""):
                    _abn_hit = True
                    break
            if _abn_hit:
                    abnormal.append(c)
        log("  C2 治理/事件：90 天内解禁 %d 家%s｜90 天内减持/质押公告 %d 家｜近 3 条大事含「异常波动」%d 家"
            % (len(near_unlock), ("（%s）" % "、".join(near_unlock[:4])) if near_unlock else "",
               len(recently_cut), len(abnormal)))
        if abnormal:
            log("     异常波动公告（交易所口径相关）：%s" % "、".join(abnormal[:6]))
        log("  C4 事件口径：解禁=THS equity 解禁表未来 90 天；减持/质押=THS event 近 90 天文本关键词")
except Exception as e:  # noqa: BLE001
    log("  C1~C4 取数失败：%s" % type(e).__name__)
log()

log("## 资金面（同花顺，按**净额**排序；免登录）")
SP.record("板块资金流", "ths")     # /funds/gnzjl|hyzjl（field/je 排序）
SP.record("龙虎榜", "ths")         # /market/longhu/
_C1SRC = {}
try:
    from src.data import compat as _compat
    _fm = _compat.load_fin_metrics_dict()
    for _v in _fm.values():
        _s = ((_v or {}).get("fin_src") or "unknown")
        _C1SRC[_s] = _C1SRC.get(_s, 0) + 1
except Exception:  # noqa: BLE001
    pass
_n_ths, _n_sina = _C1SRC.get("ths", 0), _C1SRC.get("sina", 0)
_n_total = sum(_C1SRC.values())
_n_known = _n_ths + _n_sina
if _n_ths and not _n_sina:      # 已标记的都来自 THS（未标记属旧日期条目，不算降级）
    SP.record("C1财务", "ths")
elif _n_total and _n_ths >= 0.9 * _n_total:
    SP.record("C1财务", "ths")
    if _n_sina:
        SP.record("C1财务", "sina", "%d 只 THS 财务解析失败降级新浪（THS %d 只）" % (_n_sina, _n_ths))
elif _n_known:
    SP.record("C1财务", "sina",
              "来源标记不全：THS %d / 新浪 %d / 未标记 %d（THS 占比 <90%%，按多数源标注）"
              % (_n_ths, _n_sina, _C1SRC.get("unknown", 0)))
else:
    SP.record("C1财务", "sina",
              "当前 fin_metrics 缓存由 v6.84 前生成、**无来源标记**；THS 财务解析已于 v6.85 接入，"
              "跑一次 `py run_fin_metrics.py --date %s` 即切 THS" % D)
SP.record("C3估值", "tencent", "THS F10 估值非结构化；腾讯批量 40 只/请求")
SP.record("外围指数", "tencent")
SP.record("ETF行情", "tencent")
SP.record("基准指数日线", "tencent", "THS 指数线 502；腾讯 fqkline + 本地 index_dev 补早段")
SP.record("个股日线", "ths")       # review_bars: THS v6/line 前复权
log("  涨停股封单合计 %.1f 亿｜封单中位 %.2f 亿｜换手率中位 %.1f%%"
    % (sum(oa) / 1e8 if oa else 0, (oa[len(oa) // 2] / 1e8) if oa else 0,
       sorted((r["turnover"] or 0) for r in rows)[len(rows) // 2] if rows else 0))
if CF_IN:
    log("  概念净流入 TOP5：" + "、".join("%s %+.2f亿(%+.2f%%)" % (x["name"], x["net"], x["pct"] or 0)
                                    for x in CF_IN))
if CF_OUT:
    log("  概念净流出 TOP5：" + "、".join("%s %+.2f亿(%+.2f%%)" % (x["name"], x["net"], x["pct"] or 0)
                                    for x in CF_OUT))
if HF_IN:
    log("  行业净流入 TOP5：" + "、".join("%s %+.2f亿" % (x["name"], x["net"]) for x in HF_IN))
if HF_OUT:
    log("  行业净流出 TOP4：" + "、".join("%s %+.2f亿" % (x["name"], x["net"]) for x in HF_OUT))
if not (CF_IN or CF_OUT):
    log("  ⚠️ 概念/行业资金流取数失败（THS funds 页面结构可能变动）")
if LH:
    buy = [x for x in LH if (x["net_buy"] or 0) > 0][:6]
    sell = [x for x in LH if (x["net_buy"] or 0) < 0][-4:]
    log("  龙虎榜净买入：%d 只上榜" % len(LH))
    for x in buy:
        log("     %s %-6s %+.2f%%｜成交 %.2f亿｜净买 %+.2f亿"
            % (x["code"], x["name"], x["pct"] or 0, x["amount"] or 0, x["net_buy"] or 0))
    if sell:
        log("  龙虎榜净卖出：" + "、".join("%s %+.2f亿" % (x["name"], x["net_buy"]) for x in sell))
    hit = [x for x in LH if x["code"] in today_codes]
    if hit:
        log("  涨停 ∩ 龙虎榜（%d 只）：%s" % (len(hit), "、".join(
            "%s(%+.2f亿)" % (x["name"], x["net_buy"] or 0) for x in hit[:6])))
else:
    log("  龙虎榜：取数失败")
log()

log("## 新闻面（涨停理由 = 消息催化，THS reason_type 聚合）")
kw = Counter()
for r in rows:
    for part in str(r["reason"]).replace("+", "|").split("|"):
        p = part.strip()
        if p:
            kw[p] += 1
log("  高频催化词：" + "、".join("%s %d" % (k, v) for k, v in kw.most_common(12)))
log("  外围市场：N/A（未取）")
# 官方快讯（全量入库）× 涨停原因 交叉（v7.16）：官方无红字字段，重要性由「催化词匹配」自建
try:
    from src.factors import news_flash as _NF

    _cache = _NF.load_daily(D)
    if not _cache:
        log("  官方快讯：本日未入库（建议 `py run_news_flash.py %s`，或复盘前跑 auto 默认步骤）" % D)
    else:
        _kws = _NF.split_reasons([r.get("reason") or "" for r in rows])
        _m = _NF.match(_cache, _kws, limit=12)
        for _ln in _NF.format_lines(_m, len(_cache), len(_kws)):
            log(_ln)
except Exception as _e:  # noqa: BLE001
    log("  官方快讯交叉：跳过（%s）" % type(_e).__name__)
log()

log("## 主线 / 支线（判定=涨停家数 × 概念命中率；环节=行业链位；催化=THS 涨停理由）")
from src.factors.chain_breakdown import chain_breakdown, format_chain_breakdown  # noqa: E402

_META = {c: (SC.get(c) if isinstance(SC.get(c), dict) else {}) for c in today_codes}
_NAMES = {r["code"]: r["name"] for r in rows}
_REASONS = {r["code"]: r["reason"] for r in rows}

def _emit(prefix, i, h, n_cat=6):
    bd = chain_breakdown(h["codes"], _META, _NAMES, _REASONS, theme=h["name"])
    log("   %s%d【%s】涨停 %d／成分 %d = %.1f%%"
        % (prefix, i, h["name"], h["n"], h["tot"], 100 * h["ratio"]))
    log("        环节：%s" % format_chain_breakdown(bd))
    for pos in bd["order"]:
        v = bd["parts"][pos]
        log("          %s %d 家：%s" % (pos, v["n"], "；".join(v["stocks"])))
    log("        催化：%s" % "、".join("%s×%d" % (k, v) for k, v in _catalysts(h["codes"], n_cat)))

for i, h in enumerate(MAIN, 1):
    _emit("主线", i, h)
if not MAIN:
    log("   主线：无（无概念同时满足 家数≥8 且 命中率≥3%）")
for i, h in enumerate(SUB, 1):
    _emit("支线", i, h, 3)
log()

log("## 产业链梳理（① 数据驱动落点 → ② 已知上下游 → ③ 名称族 → ④ 地域）")
# ① 数据驱动：**不限 chain_map**，把当日涨停里所有「概念≥5 家」的方向都落到 THS 三级行业
try:
    from src.factors.review_theme import concept_landing, format_landing, name_families

    _conc_map = {}
    for r in rows:
        _conc_map[r["code"]] = ths_conc(r["code"])
    landing = concept_landing(rows, _conc_map, min_n=5, top=3)
    _chain_names = {"机器人", "AI算力"}
    log("   ① 数据驱动落点（涨停 ≥5 家的概念，按家数排序；chain_map 之外的也列出）：")
    for _d in landing[:8]:
        for _ln in format_landing(_d, indent="      "):
            log(_ln)
except Exception as e:  # noqa: BLE001
    log("   ① 数据驱动落点失败：%s" % type(e).__name__)

# ② chain_map 产业链上下位（只对已配置的链给结构，不代表其他方向没主线）
log("   ② 已知上下游结构（chain_map 已配置的链；未配置的方向见 ①）：")
try:
    from src.factors.chain_heat import chain_strength, load_cached_members

    mem = load_cached_members()
    for theme in ("机器人", "AI算力"):
        res = chain_strength(theme, members=mem,
                             zt_rows=[{"code": r["code"], "board": r["lbc"], "lbc": r["lbc"],
                                       "name": r["name"]} for r in rows],
                             zb_rows=[{"code": z["code"], "name": z["name"]} for z in zrows],
                             tag_field="auto")
        segs = res.get("rows") or []
        live = [s for s in segs if (s.get("n_zt") or 0) or (s.get("n_zb") or 0)]
        log("   [%s] 链内涨停 %d｜炸板 %d｜位置 %s｜口径 概念%d/行业%d/无%d"
            % (theme, res.get("n_chain_zt") or 0, res.get("n_chain_zb") or 0,
               res.get("position"), res.get("n_concept_seg"), res.get("n_ind_seg"),
               res.get("n_none_seg")))
        for s in live[:6]:
            log("       [%s] %s %s: 涨停 %s/成分 %s%s｜炸板 %s"
                % ({"concept": "概念", "industry": "行业"}.get(s.get("source"), s.get("source")),
                   s.get("role_cn"), s.get("segment"), s.get("n_zt"), s.get("n_member"),
                   ("（%.0f%%）" % (100 * s["ratio_of_member"])) if s.get("ratio_of_member") else "",
                   s.get("n_zb")))
        if res.get("missing_tags"):
            log("       未匹配标签（THS 无同名概念/行业）：%s" % "、".join(res["missing_tags"][:8]))
        if res.get("idle"):
            log("       未启动：%s" % "、".join(res["idle"][:6]))
except Exception as e:  # noqa: BLE001
    log("   chain_map 计算失败：%s" % type(e).__name__)
# ③ 名称族（题材命名炒作）+ **基准率检验**（避免把常见字误判成字辈）
try:
    from src.factors.review_theme import name_families

    fams = name_families(rows, min_n=3)
    if fams:
        log("   ③ 名称族（涨停理由自述的「X字辈」+ 谐音族 + 白名单尾字，≥3 家）：")
        for lab, names in fams[:6]:
            log("      %s %d 家：%s" % (lab, len(names), "、".join(names[:8])))
    else:
        log("   ③ 名称族：无（无 ≥3 家的同字/字辈）")
except Exception as e:  # noqa: BLE001
    log("   ③ 名称族失败：%s" % type(e).__name__)

# ③-b 基准率检验：某个字在涨停池里的占比 vs 它在全 A 名称里的占比
#     只有 观测率≫基准率 且 z≥2.33 才能说「X字辈成立」（名字带"金"本来就有 2.9%）
try:
    from run_name_meme_check import scan

    from src.data import compat as _compat
    uni = _compat.all_a_names_list()
    zt_pairs = [(r["code"], r["name"]) for r in rows]
    zh = scan(uni, zt_pairs, top=5)
    if uni and zt_pairs:
        log("   ③-b 字辈基准率检验（全 A %d 只 / 涨停 %d 只；z≥2.33 即 1%% 显著）："
            % (len(uni), len(zt_pairs)))
        if zh:
            for _z, _ch, _base, _hit, _p0, _p1, _exp in zh:
                _flag = "✅成立" if _z >= 2.33 else ("○弱成立" if _z >= 1.64 else "")
                log("       「%s」全A %.2f%% → 涨停 %.2f%%（%d只，期望 %.1f）｜z=%.2f %s"
                    % (_ch, 100 * _p0, 100 * _p1, _hit, _exp, _z, _flag))
        else:
            log("       无（无任何字达到 涨停命中≥2 且基准≥30）")
        log("       ⚠️ 单字扫描属多重比较：10 个候选出 1 个 z>2.33 属正常，需连续多日复现才算稳定字辈")
except Exception as e:  # noqa: BLE001
    log("   ③-b 基准率检验失败：%s" % type(e).__name__)

# ④ 地域
regc = Counter(r["region"] or "未知" for r in rows)
log("   ④ 地域（涨停家数）：" + "、".join("%s %d" % (k, v) for k, v in regc.most_common(8)))
log()

log("## 逐股明细（涨停 %d 只 + 炸板 %d 只）" % (len(rows), len(zrows)))
log("  [涨停] 代码 名称 形态 几天几板 当前连板｜近20日涨停｜dev10｜dev30｜THS三级行业｜地域｜概念(前3)｜封单亿｜换手%｜📰命中快讯")
for r in sorted(rows, key=lambda x: (-x["lbc"], -x["order_amount"])):
    log("   %s %-6s %-10s %-8s %d板｜%2s｜%8s｜%8s｜%s·%s｜%s｜%s｜%.2f｜%s%s"
        % (r["code"], r["name"], r["kind"], r["hd"], r["lbc"],
           r.get("lu20") if r.get("lu20") is not None else "-",
           ("%+.2f%%" % r["dev10"]) if r.get("dev10") is not None else "N/A",
           ("%+.2f%%" % r["dev30"]) if r.get("dev30") is not None else "N/A",
           r["h1"], r["h3"], r["region"] or "-",
           "/".join(r["conc"][:3]) or "-", r["order_amount"] / 1e8, ("%.1f" % r["turnover"]) if r["turnover"] is not None else "—", ("｜📰 " + (NEWS_BY_CODE.get(r["code"]) or [{}])[0].get("title", "")[:34]) if NEWS_BY_CODE.get(r["code"]) else ""))
log("  [炸板] 代码 名称｜近20日涨停｜dev10｜dev30｜THS三级行业｜地域｜概念(前3)｜封单亿")
for z in sorted(zrows, key=lambda x: (x["fund"] is None, -(x["fund"] or 0))):
    log("   %s %-6s｜%2s｜%8s｜%8s｜%s·%s｜%s｜%s｜%.2f"
        % (z["code"], z["name"],
           z.get("lu20") if z.get("lu20") is not None else "-",
           ("%+.2f%%" % z["dev10"]) if z.get("dev10") is not None else "N/A",
           ("%+.2f%%" % z["dev30"]) if z.get("dev30") is not None else "N/A",
           z["h1"], z["h3"], z["region"] or "-",
           "/".join(z["conc"][:3]) or "-", (z["fund"] / 1e8 if z["fund"] else -1.0)))
log()
log("### 数据完整性")
log("  日线补抓：%s｜基准指数：%s" % (
    "本轮跳过（由 run_review_prefetch.py 预取完成）" if "--no-fetch" in sys.argv
    else DEV_ENSURE.get("_", "-"),
                                "、".join("%s(%d)" % (k, len(v)) for k, v in DEV_STAT.items()) or "N/A"))
log("  跌停口径：**THS 池 %s（首选）**｜东财明细 %d 家；差异属两家口径不同，以 THS 家数为准"
    % (("%d 家" % THS_DT) if THS_DT is not None else "未返回/降级东财", dt_n))

log("  最高板口径：当前连板 %d 板｜池历史 max_board（按 high_days）%s 板"
    % (max((r["lbc"] for r in rows), default=0), POOL_MAX if POOL_MAX else "N/A"))
log("")
log("## 数据源台账（§0.5 ⑦-1：同花顺优先，降级须写理由）")
for _ln in SP.format_ledger():
    log(_ln)
_v = SP.violations()
if _v:
    log("  ⚠️ 数据源违规 %d 条 → 按 §0.5 视为失败（退出码 2）；请改用首选源或补理由" % len(_v))
mark("⑤报告输出")
log()
log("## 阶段耗时（秒）")
for _n, _s in _TMARK:
    log("   %-16s %.1f" % (_n, _s))
log("   %-16s %.1f" % ("合计", _time.time() - _T0))
O.close()
print("done ->", OUT)
if _v:
    raise SystemExit(2)
