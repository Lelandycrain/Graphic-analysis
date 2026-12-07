# -*- coding: utf-8 -*-
"""复盘模板「数据编排」：把已有取数模块拼成 `report_template.render()` 需要的 dict。

原则：
    · 每段独立 try/except：失败只影响该段（写「（未取：原因）」），不中断整篇；
    · 不编造：取不到写 None/「—」，**不补 0**；
    · 不落盘（落盘在 `scripts/run_review_template.py`）；
    · 官方 Key 缺失时，依赖官方的段自动降级为「未取」，其余段照常出。
"""
from __future__ import annotations

import datetime as dt
import os
import re
from typing import Any, Dict, List, Optional

from src.data import hithink as H
from src.data.sina_quotes import hq_quote, index_amount, index_snapshot
from src.factors import sector_rank, ths_fund
from src.factors import watchlist as W
from src.factors import watchlist_scan as WS
from src.output import commentary as CM
from src.paper import holdings as HD


def _err(e: Exception) -> str:
    return "（未取：%s）" % type(e).__name__


def _code(it: Dict[str, Any]) -> str:
    for k in ("ticker", "code", "stock_code", "thscode"):
        v = it.get(k)
        if v:
            return "".join(ch for ch in str(v) if ch.isdigit()).zfill(6)
    return ""


def _pct(x: Any) -> Optional[float]:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _pool_rows(item: str, date: str):
    """库优先取池 rows（list[dict]，code→ticker 对齐官方字段）；库缺 query 内自动 repo 补取。"""
    from src.data import query
    fn = {"limit_up_pool": query.limit_up_pool_df,
          "limit_down_pool": query.limit_down_pool_df,
          "limit_break_pool": query.limit_break_pool_df}.get(item)
    if fn is None:
        return []
    try:
        df = fn(date)
    except Exception:  # noqa: BLE001
        return []
    if df is None or df.empty:
        return []
    df = df.rename(columns={"code": "ticker"})
    return df.to_dict("records")


def sec_M(date: str = "") -> Dict[str, Any]:
    """M 层（宏观 M1~M6）：复现主引擎口径 —— M1/M2/M4 占位 N/A、M3 硬约束、M5 日历、M6 外围。

    与旧引擎差异仅：M5 用**动态月末**（旧引擎写死 2026-11-30，属遗留）。
    """
    import datetime as _dt

    import pandas as _pd
    D = date or _dt.datetime.now().strftime("%Y%m%d")
    out: Dict[str, Any] = {
        "M1 货币/流动性": "N/A（THS 无公开 M2/DR007 接口）",
        "M2 信用/社融": "N/A（同上）",
        "M3 交易制度": "[硬约束] 主板±10%/创业板·科创板±20%/北交所±30%（2026 修订已取消 ST 5%）",
        "M4 经济周期": "N/A（PMI/PPI 需统计局，本轮未取）",
    }
    try:
        last = (_pd.Timestamp(D) + _pd.offsets.MonthEnd(0)).strftime("%Y%m%d")
        wd = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")[_pd.Timestamp(D).weekday()]
        n = len(_pd.bdate_range(D, last)) - 1
        out["M5 时间日历"] = "%s；距月末 %d 个交易日" % (wd, max(n, 0))
    except Exception as e:  # noqa: BLE001
        out["M5 时间日历"] = _err(e)
    try:
        from src.data.market_flow import fetch_overseas, format_overseas_line
        ov = fetch_overseas() or {}
        line = format_overseas_line(ov) if ov else "（外围无数据）"
        neg = [v for v in ov.values() if (v.get("pct") or 0) < 0]
        pref = ("—" if not ov else ("外围偏空" if len(neg) == len(ov)
                else ("外围偏多" if len(neg) == 0 else "外围分化")))
        out["M6 外围"] = {"行情": line, "风险偏好": "%d/%d 下跌 → %s" % (len(neg), len(ov), pref)}
    except Exception as e:  # noqa: BLE001
        out["M6 外围"] = _err(e)
    return out


def sec_I(date: str = "") -> Dict[str, Any]:
    """I 层（中观）：I4 指数风格 / I1·I2 行业涨停家数 / I5 概念集中度 / I7 组合体检；I3·I6 N/A。

    数据源：sina index_snapshot（I4）+ query 涨停池 & t_stock_sector_map（I1/I2/I5）+ paper（I7）。
    注：t_stock_sector_map 的 industry 为 h1/h2/h3 混合（迁移未分层级），行业分布按名称计。
    """
    import pandas as pd
    from collections import Counter
    out: Dict[str, Any] = {}
    try:
        from src.data.sina_quotes import index_snapshot
        idx = index_snapshot() or {}
        if idx:
            strong = sorted(((k, float(v.get("pct") or 0)) for k, v in idx.items()),
                            key=lambda x: -x[1])
            out["I4 指数风格"] = " ｜ ".join("%s %+.2f%%" % (k, p) for k, p in strong) + \
                "（最强 %s）" % (strong[0][0] if strong else "—")
    except Exception as e:  # noqa: BLE001
        out["I4 指数风格"] = _err(e)
    try:
        from src.data import query
        pool = query.limit_up_pool_df(date) if date else pd.DataFrame()
        codes = set(pool["code"].astype(str).str.zfill(6)) if not pool.empty else set()
        if codes:
            smap = query.sector_map_df()
            h1, h3, conc = {}, {}, {}
            for _, r in smap.iterrows():
                c = str(r["code"]).zfill(6)
                lv = r.get("level")
                if r["type"] == "industry":
                    if lv == "h1":
                        h1[c] = r["sector_code"]
                    elif lv == "h3":
                        h3[c] = r["sector_code"]
                elif r["type"] == "concept":
                    conc.setdefault(r["sector_code"], set()).add(c)
            cnt3 = Counter(h3.get(c, "未分类") for c in codes)
            out["I1/I2 行业(三级 h3)"] = "、".join("%s %d" % (k, v) for k, v in cnt3.most_common(6))
            cnt1 = Counter(h1.get(c, "未分类") for c in codes)
            out["I5 一级行业分布(h1)"] = "、".join("%s %d" % (k, v) for k, v in cnt1.most_common(5))
            ch = sorted(((n, len(codes & cs), len(cs)) for n, cs in conc.items()),
                        key=lambda x: -x[1])[:8]
            out["I5 概念集中度"] = " ｜ ".join(
                "%s 涨停%d/成分%d=%.0f%%" % (n, h, t, 100 * h / t if t else 0) for n, h, t in ch)
        else:
            out["I1/I2 行业"] = "（无涨停池）"
    except Exception as e:  # noqa: BLE001
        out["I1/I2 行业"] = _err(e)
    # I1 产业景气：大宗商品（期货日K，库内定稿）——黑色/有色/能化领涨往往对应上游景气
    try:
        from src.data import db as _db, store as _store
        fu = _store.load_df(_db.get_engine(), "t_futures_daily")
        if fu is not None and not fu.empty and "change_pct" in fu.columns:
            fu2 = fu.dropna(subset=["change_pct"])
            top = (fu2 if not fu2.empty else fu).sort_values("change_pct", ascending=False).head(5)
            out["I1 大宗期货(涨幅前5)"] = " ｜ ".join(
                "%s %s %+.2f%%" % (r.get("contract_code"), r.get("trade_date"),
                                   float(r.get("change_pct") or 0))
                for _, r in top.iterrows())
        else:
            out["I1 大宗期货"] = "（库内暂无：期货日K定稿后可用）"
    except Exception as e:  # noqa: BLE001
        out["I1 大宗期货"] = _err(e)
    out["I3/I6"] = "N/A（估值分位、北向·ETF 未取）"
    try:
        from src.paper import store as _PS
        from src.risk.post_attribution import format_report as _fmt
        closed = _PS.load_closed()
        eq = _PS.load_equity()
        if closed or (not eq.empty):
            out["I7 组合体检"] = " ｜ ".join(
                x for x in _fmt(closed=closed, equity_curve=(eq if not eq.empty else None)).split("\n")
                if x.strip())
        else:
            out["I7 组合体检"] = "N/A（未建立纸面账户）"
    except Exception as e:  # noqa: BLE001
        out["I7 组合体检"] = "N/A（%s）" % type(e).__name__
    return out


def sec_X(date: str = "") -> Dict[str, Any]:
    """X 层（执行）：X1 情绪/温度 + X4 仓位（复用 pool_temp.temperature + sentiment.classify + config）。"""
    out: Dict[str, Any] = {}
    try:
        from src.data import query
        pool = query.limit_up_pool_df(date) if date else None
        if pool is not None and not pool.empty:
            c = pool["continue_day_cnt"] if "continue_day_cnt" in pool.columns else None
            lb = int((c >= 2).sum()) if c is not None else 0
            mb = int(c.max()) if c is not None and c.notna().any() else 0
            out["X1 情绪"] = "涨停 %d｜连板 %d｜最高 %d 板" % (len(pool), lb, mb)
    except Exception as e:  # noqa: BLE001
        out["X1 情绪"] = _err(e)
    try:
        from src.config import CONFIG
        from src.data import query
        from src.factors.pool_temp import temperature
        from src.factors.sentiment import classify_cycle_temperature
        hist = query.pool_history_list("ths")
        t = temperature(hist, date) if date else {}
        if t and not t.get("error") and t.get("temperature") is not None:
            stage = classify_cycle_temperature({
                "temperature": t.get("temperature"),
                "temperature_delta": t.get("temperature_delta"),
                "zhaban_rate": t.get("zhaban_rate")})
            cap = float(((CONFIG.get("position") or {}).get("cycle_cap") or {}).get(stage, 0) or 0)
            out["X1 温度"] = "T=%.1f（%s日分位）｜ΔT=%+.1f｜阶段 %s" % (
                t.get("temperature") or 0, t.get("window") or "?",
                t.get("temperature_delta") or 0, stage)
            out["X4 仓位"] = "阶段 %s → cycle_cap %.0f%%（单票≤30%%、单笔风险≤1%%）" % (stage, 100 * cap)
        else:
            out["X1 温度"] = "N/A（缺池历史）"
            out["X4 仓位"] = "阶段 N/A → 仅硬约束：单票≤30%、单笔风险≤1%"
    except Exception as e:  # noqa: BLE001
        out["X1 温度"] = _err(e)
    return out


def sec_FIN(date: str = "") -> Dict[str, Any]:
    """C1~C4 财务/估值（库优先）：fin_metrics（t_financial_indicator）+ 估值快照（t_valuation_snapshot）。"""
    out: Dict[str, Any] = {}
    try:
        from src.data import query as _q
        fm = _q.fin_metrics_dict()
        out["C1~C4 财务"] = (("覆盖 %d 只（库 t_financial_indicator）" % len(fm))
                             if fm else "N/A（fin_metrics 空）")
    except Exception as e:  # noqa: BLE001
        out["C1~C4 财务"] = _err(e)
    try:
        from src.data import db, store
        pe = store.load_df(db.get_engine(), "t_valuation_snapshot")
        out["C3 估值"] = (("估值快照 %d 行（t_valuation_snapshot）" % len(pe))
                          if not pe.empty else "N/A（无估值快照）")
    except Exception as e:  # noqa: BLE001
        out["C3 估值"] = _err(e)
    return out


def sec_TARGET(date: str = "") -> Dict[str, Any]:
    """C 层标的（逐票）：C6 连板高度/近20日涨停次数 + C5 60日位置分布（库：涨停池+日线+池历史）。

    dev10/dev30 偏离值需基准指数逐票重算，暂 N/A。
    """
    import pandas as pd
    from collections import Counter
    out: Dict[str, Any] = {}
    try:
        from src.data import query
        pool = query.limit_up_pool_df(date) if date else None
        if pool is None or pool.empty:
            return {"C5/C6 标的": "（无涨停池）"}
        codes = [str(c).zfill(6) for c in pool["code"]]
        if "continue_day_cnt" in pool.columns:
            c = pool["continue_day_cnt"].fillna(1).astype(int)
            out["C6 连板高度分布"] = " ｜ ".join(
                "%d板 %d" % (k, v) for k, v in sorted(Counter(c).items(), reverse=True))
            out["C6 连板家数(≥2)"] = int((c >= 2).sum())
        hist = query.pool_history_list("ths")
        zt_by_date = {x["date"]: set(x.get("zt_codes") or []) for x in hist if x.get("date")}
        d = str(date).replace("-", "")[:8]
        prev = [x for x in sorted(zt_by_date) if x < d][-20:]
        lu = Counter()
        for code in codes:
            n = sum(1 for dd in prev if code in zt_by_date.get(dd, ()))
            lu["0次" if n == 0 else "1~2次" if n < 3 else "3~4次" if n < 5 else "≥5次"] += 1
        out["C6 近20日涨停次数"] = " ｜ ".join("%s %d" % (k, v) for k, v in lu.items())
        pos = []
        for code in codes:
            try:
                df = query.daily_bar_df(code, adjust="forward")
                if df is not None and len(df) >= 5:
                    w = df.tail(60)
                    lo, hi = float(w["low"].min()), float(w["high"].max())
                    close = float(w["close"].iloc[-1])
                    pos.append(round(0.0 if hi <= lo else 100 * (close - lo) / (hi - lo), 1))
            except Exception:  # noqa: BLE001
                continue
        if pos:
            sp = sorted(pos)
            out["C5 位置(60日)"] = "覆盖 %d｜≥80%% %d｜50~80%% %d｜<20%% %d｜中位 %.0f%%" % (
                len(pos), sum(1 for x in pos if x >= 80), sum(1 for x in pos if 50 <= x < 80),
                sum(1 for x in pos if x < 20), sp[len(sp) // 2])
        # dev10/dev30（个股区间涨幅 − 板块基准区间涨幅；截至个股日线库最新日）
        try:
            from src.data import db as _db
            from src.data import store as _store
            idx_df = _store.load_df(_db.get_engine(), "t_index_daily")

            def _bench(cc):
                p2, p3 = cc[:2], cc[:3]
                if p3 in ("600", "601", "603", "605", "688", "689"):
                    return "000688" if p3 in ("688", "689") else "000002"
                if p3 in ("300", "301"):
                    return "399102"
                if p2 in ("43", "82", "83", "87", "88", "89", "92"):
                    return "899050"
                return "399107"

            d10s, d30s = [], []
            for code in codes:
                try:
                    df = query.daily_bar_df(code, adjust="forward")
                    if df is None or len(df) < 31:
                        continue
                    close = df["close"].astype(float).values
                    bx = idx_df[idx_df["index_code"] == _bench(code)].sort_values("trade_date")
                    if len(bx) < 31:
                        continue
                    bc = bx["close"].astype(float).values
                    d10s.append(close[-1] / close[-11] - 1 - (bc[-1] / bc[-11] - 1))
                    d30s.append(close[-1] / close[-31] - 1 - (bc[-1] / bc[-31] - 1))
                except Exception:  # noqa: BLE001
                    continue
            if d10s:
                s10, s30 = sorted(d10s), sorted(d30s)
                out["C5/6 dev10 中位(≥100%红线)"] = "%.1f%%（≥100%% %d 家）" % (
                    100 * s10[len(s10) // 2], sum(1 for x in d10s if x >= 1.0))
                out["C5/6 dev30 中位(≥200%红线)"] = "%.1f%%（≥200%% %d 家）" % (
                    100 * s30[len(s30) // 2], sum(1 for x in d30s if x >= 2.0))
            else:
                out["C5/6 dev10·dev30"] = "（个股日线不足 31 日，暂无）"
        except Exception as e:  # noqa: BLE001
            out["C5/6 dev10·dev30"] = _err(e)
    except Exception as e:  # noqa: BLE001
        out["C5/C6 标的"] = _err(e)
    return out


def _idx_pct_map(idf, day8: str, codes) -> Dict[str, float]:
    """{code: 当日涨跌幅%}（用库内上一可用收盘；同日同值/缺失跳过）。"""
    out: Dict[str, float] = {}
    if idf is None or getattr(idf, "empty", True) or not day8:
        return out
    df = idf.copy()
    df["d"] = df["trade_date"].astype(str).str.replace("-", "")
    for code in codes:
        sub = df[df["index_code"] == code]
        if sub.empty:
            continue
        prev = sub[sub["d"] < day8].sort_values("d")["close"].tail(1)
        cur = sub[sub["d"] == day8]["close"].tail(1)
        if prev.empty or cur.empty:
            continue
        p0, p1 = float(prev.iloc[0]), float(cur.iloc[0])
        if p0 <= 0 or p1 == p0:
            continue
        out[code] = (p1 / p0 - 1) * 100
    return out


def _f_pct(v):
    return ("%+.2f%%" % v) if isinstance(v, (int, float)) else "—"


def _f_yi(v):
    return ("%.0f 亿" % (v / 1e8)) if v else "—"


def sec_A(date: str = "") -> Dict[str, Any]:
    """A 大盘与情绪：指数 / 三市成交额 / 涨停·封板率·连板·晋级率·最高板·跌停（今日/昨日）+ 特色指数。

    全库优先（可历史复算）；历史日期缺数据**留空并说明**，不拿实时替代。
    """
    from src.data import query as _q

    out: Dict[str, Any] = {}
    d = str(date or "")
    prev8 = ""
    try:
        prev = _q.prev_trade_date(d) if d else None
        if prev is not None:
            prev8 = prev.strftime("%Y%m%d") if hasattr(prev, "strftime") \
                else str(prev).replace("-", "")
    except Exception:  # noqa: BLE001
        prev8 = ""
    if d:
        try:
            from src.data import repo as _repo
            _repo.ensure_index_day(d)
            if prev8:
                _repo.ensure_index_day(prev8)
        except Exception:  # noqa: BLE001
            pass
    rows: List[Dict[str, Any]] = []
    try:
        idf = _q.index_daily_all()
        main = (("000001", "上证指数"), ("399001", "深证成指"), ("399006", "创业板指"),
                ("000688", "科创50"), ("899050", "北证50"))
        codes = [c for c, _n in main]
        m_t = _idx_pct_map(idf, d, codes)
        m_p = _idx_pct_map(idf, prev8, codes)
        for code, nm in main:
            rows.append({"指标": nm, "今日": _f_pct(m_t.get(code)),
                         "昨日": _f_pct(m_p.get(code))})
    except Exception as e:  # noqa: BLE001
        out["指数(库)"] = _err(e)
    try:
        rows.append({"指标": "沪深京成交额",
                     "今日": _f_yi(_q.amount_by_date(d)) if d else "—",
                     "昨日": _f_yi(_q.amount_by_date(prev8)) if prev8 else "—"})
    except Exception as e:  # noqa: BLE001
        out["成交额"] = _err(e)

    def _stat(day8):
        try:
            df = _q.limit_up_stat_df(day8) if day8 else None
            if df is None or df.empty:
                return {}
            r = df.iloc[0]
            zb = r.get("zb_count")
            if zb is None:
                zb = r.get("open_count")
            return {"zt": r.get("zt_count"), "seal": r.get("seal_rate"),
                    "lb": r.get("lianban_count"), "mb": r.get("max_board"),
                    "dt": r.get("dt_count"), "zb": zb}
        except Exception:  # noqa: BLE001
            return {}

    def _i(v):
        try:
            return str(int(v))
        except (TypeError, ValueError):
            return "—"

    def _r(v):
        try:
            return "%.1f%%" % (float(v) * 100)
        except (TypeError, ValueError):
            return "—"

    t, p = _stat(d), _stat(prev8)
    promote_t = promote_p = None
    try:
        hist = {h["date"]: set(h.get("zt_codes") or []) for h in _q.pool_history_list("ths")}
        if d and prev8 and hist.get(prev8):
            promote_t = 100.0 * len(hist.get(d, set()) & hist[prev8]) / len(hist[prev8])
        prev2 = _q.prev_trade_date(prev8) if prev8 else None
        prev2_8 = (prev2.strftime("%Y%m%d") if hasattr(prev2, "strftime")
                   else str(prev2).replace("-", "")) if prev2 is not None else ""
        if prev8 and prev2_8 and hist.get(prev2_8):
            promote_p = 100.0 * len(hist.get(prev8, set()) & hist[prev2_8]) / len(hist[prev2_8])
    except Exception:  # noqa: BLE001
        pass
    rows.extend([
        {"指标": "涨停板数", "今日": _i(t.get("zt")), "昨日": _i(p.get("zt"))},
        {"指标": "涨停封板率", "今日": _r(t.get("seal")), "昨日": _r(p.get("seal"))},
        {"指标": "连板数", "今日": _i(t.get("lb")), "昨日": _i(p.get("lb"))},
        {"指标": "连板晋级率", "今日": ("%.1f%%" % promote_t) if promote_t is not None else "—",
         "昨日": ("%.1f%%" % promote_p) if promote_p is not None else "—"},
        {"指标": "最高板", "今日": _i(t.get("mb")), "昨日": _i(p.get("mb"))},
        {"指标": "跌停板数", "今日": _i(t.get("dt")), "昨日": _i(p.get("dt"))},
    ])
    out["表"] = rows
    want = ("同花顺情绪指数", "最近多板", "昨日非ST炸板", "昨日非ST打板",
            "微盘股", "大盘股", "昨日非ST连板", "昨日非ST涨停表现")
    tszs: List[Dict[str, Any]] = []
    try:
        from src.data import db as _db
        from src.data import store as _st
        cdf = _st.load_df(_db.get_engine(), "t_sector_catalog", "tag = :t", {"t": "tszs"})
        if cdf is not None and not cdf.empty:
            name2code = {str(r["name"]): str(r["sector_code"]) for _, r in cdf.iterrows()}

            def _sr(day8):
                df = _q.sector_rank_rows(day8, "tszs") if day8 else None
                if df is None or df.empty:
                    return {}
                return {str(r["sector_code"]): r.get("pct") for _, r in df.iterrows()}

            s_t, s_p = _sr(d), _sr(prev8)
            for nm in want:
                code = name2code.get(nm)
                if not code:
                    hit = [c for n, c in name2code.items() if nm in n]
                    code = hit[0] if hit else None
                tv = s_t.get(code) if code else None
                pv = s_p.get(code) if code else None
                tszs.append({"名称": nm,
                             "今日": _f_pct(tv) if tv is not None else "—",
                             "昨日": _f_pct(pv) if pv is not None else "—"})
    except Exception as e:  # noqa: BLE001
        out["特色指数(库)"] = _err(e)
    if tszs:
        out["特色指数"] = tszs
    out["来源"] = ("指数/成交额/涨停统计：库 t_index_daily + t_daily_bar + t_limit_up_stat"
                   "（历史缺→空，不用实时）；晋级率：t_limit_up_pool 昨日涨停∩今日涨停 ÷ 昨日涨停；"
                   "特色指数：库 t_sector_rank_daily（自建快照，未入库→空）")
    out["涨停/封板率/连板"] = "涨停 %s ｜ 炸板 %s ｜ 封板率 %s ｜ 连板 %s ｜ 最高 %s 板" % (
        _i(t.get("zt")), _i(t.get("zb")), _r(t.get("seal")),
        _i(t.get("lb")), _i(t.get("mb")))
    out["指数"] = " ｜ ".join("%s %s" % (r["指标"], r["今日"]) for r in rows[:5])
    out["成交额"] = rows[5]["今日"] if len(rows) > 5 else "—"
    return out


def _bench_of(code: str) -> str:
    """按板块给偏离基准指数（与 sec_TARGET 同口径）。"""
    p3 = code[:3]
    if p3 in ("688", "689"):
        return "000688"
    if p3 in ("300", "301"):
        return "399102"
    if p3 in ("600", "601", "603", "605"):
        return "000002"
    if code[:2] in ("43", "83", "87", "88", "89", "92"):
        return "899050"
    return "399107"


def _b_extra(codes: List[str], date: str) -> Dict[str, Dict[str, Any]]:
    """B 段附加列：ratio10/ratio30（逐票偏离红线重算）+ 收盘价/自由流通股本（算封成比）。"""
    from src.data import query as _q
    from src.factors import dev_windows as DW

    out: Dict[str, Dict[str, Any]] = {}
    if date:
        try:
            from src.data import repo as _repo
            _repo.ensure_index_day(date)          # 该日指数缺 → 补一次（ratio 依赖基准）
        except Exception:  # noqa: BLE001
            pass
    idx = _q.index_daily_all()
    if idx is not None and not idx.empty:
        idx = idx.copy()
        idx["d"] = idx["trade_date"].astype(str).str.replace("-", "")
    fmap: Dict[str, float] = {}
    if date:
        ff = _q.free_float_df(date)
        if ff is not None and not ff.empty:
            for _, r in ff.iterrows():
                try:
                    v = float(r.get("free_share"))
                except (TypeError, ValueError):
                    continue
                if v > 0:
                    fmap[str(r["code"]).zfill(6)] = v
    missing = [str(c).zfill(6) for c in codes if str(c).zfill(6) not in fmap]
    if date and missing:
        # 库缺 → 东财 F10 补（有界、多线程），并顺手入库
        try:
            from concurrent.futures import ThreadPoolExecutor

            from src.data import free_float as FF
            from src.data import repo as _repo

            def _one(c):
                try:
                    v, _b = FF.free_shares(c, prefer="em")
                    return c, v
                except Exception:  # noqa: BLE001
                    return c, None

            got: Dict[str, float] = {}
            with ThreadPoolExecutor(max_workers=8) as ex:
                for c, v in ex.map(_one, missing[:40]):
                    if v:
                        got[c] = float(v)
            if got:
                fmap.update(got)
                rows = [{"trade_date": date, "code": c, "free_share": int(v),
                         "source": "em_free"} for c, v in got.items()]
                try:
                    _repo.save_item_rows("free_float", rows, date)
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            pass
    series: Dict[str, list] = {}
    if date:
        try:
            _ensure_bars_with_budget([str(x).zfill(6) for x in codes], date)   # 补当日日线
        except Exception:  # noqa: BLE001
            pass
        try:
            series = _q.bars_recent([str(x).zfill(6) for x in codes], date, n=45)
        except Exception:  # noqa: BLE001
            series = {}
    for c in codes:
        code = str(c).zfill(6)
        seq = series.get(code) or []
        cal = [str(r[0])[:10].replace("-", "") for r in seq]
        closes = {d: float(r[2]) for d, r in zip(cal, seq) if r[2] is not None}
        if date and date not in closes:          # ① 库内未复权（10 日 dump 已导入）
            try:
                seq2 = (_q.bars_recent([code], date, n=45, adjust="none") or {}).get(code) or []
                cal2n = [str(r[0])[:10].replace("-", "") for r in seq2]
                if date in cal2n:
                    cal = cal2n
                    closes = {d: float(r[2]) for d, r in zip(cal, seq2) if r[2] is not None}
            except Exception:  # noqa: BLE001
                pass
        if date and date not in closes:          # ② 缓存日线（ensure_bars 刚补过）
            try:
                from src.factors import watchlist_scan as _WS
                df2 = _WS.load_bars(code)
                if df2 is not None and len(df2) >= 31:
                    cal = [str(x)[:10].replace("-", "") for x in df2["trade_date"].tolist()]
                    closes = {d: float(v) for d, v in zip(cal, df2["close"].tolist())}
            except Exception:  # noqa: BLE001
                pass
        if len(closes) < 31:
            out[code] = {"close": (float(closes[cal[-1]]) if cal and cal[-1] in closes else None),
                         "free_share": fmap.get(code)}
            continue
        bench = _bench_of(code)
        bx = idx[idx["index_code"] == bench] if (idx is not None and not idx.empty) else None
        bmap = ({str(r["d"]): float(r["close"]) for _, r in bx.iterrows()}
                if bx is not None and not bx.empty else {})
        cal2 = [d for d in cal if d in bmap]
        if len(cal2) < 31:
            out[code] = {"close": float(df["close"].iloc[-1]), "free_share": fmap.get(code)}
            continue
        idx_closes = {d: bmap[d] for d in cal2}
        if date and date not in cal2:
            # 该日本身没有个股日线 → **不拿旧日期顶替**，ratio 留空（先补日线再算）
            out[code] = {"ratio10": None, "ratio30": None,
                         "close": float(closes.get(cal[-1]) or 0) or None,
                         "free_share": fmap.get(code)}
            continue
        end_d = date if (date and date in cal2) else cal2[-1]
        try:
            wins = DW.dev_windows(closes, idx_closes, cal2, end_d, windows=range(3, 31))
            rl = DW.red_line(wins)
        except Exception:  # noqa: BLE001
            rl = {}
        out[code] = {"ratio10": rl.get("ratio10"), "ratio30": rl.get("ratio30"),
                     "n10": rl.get("worst_n10"), "n30": rl.get("worst_n30"),
                     "level": rl.get("level"), "close": float(closes.get(cal[-1]) or 0) or None,
                     "free_share": fmap.get(code)}
    return out


def sec_B(date: str = "", cap: int = 30) -> Any:
    """连板梯队：按板数降序、同板按首封时间升序；并给梯队形态。"""
    rows = _pool_rows("limit_up_pool", date)   # 库优先（query→repo 现取）
    if not rows:
        if not H.enabled():
            return "（未取：无库数据且未配置官方 API Key）"
        try:
            rows = H.limit_up_pool(date) or []
        except Exception as e:  # noqa: BLE001
            return _err(e)
    if not rows:
        return "（无数据）"
    rows.sort(key=lambda r: (-int(r.get("continue_day_cnt") or 0),
                             str(r.get("limit_up_time") or "99:99")))
    dist: Dict[int, int] = {}
    for r in rows:
        n = int(r.get("continue_day_cnt") or 1)
        dist[n] = dist.get(n, 0) + 1
    hs = [n for n in sorted(dist) if n >= 2]
    broken = bool(hs) and max(hs) >= 4 and any(n not in hs for n in range(2, max(hs)))
    ladder = [r for r in rows if int(r.get("continue_day_cnt") or 1) >= 2]
    extra: Dict[str, Dict[str, Any]] = {}
    if date and ladder:
        try:
            extra = _b_extra([str(r.get("ticker") or r.get("code") or "") for r in ladder[:cap]], date)
        except Exception:  # noqa: BLE001
            extra = {}
    matched: Dict[str, List[Dict[str, Any]]] = {}
    if date and ladder:
        try:
            from src.data import query as _q
            from src.factors import news_flash as NF
            ndf = _q.news_flash_df(2000, date)
            items = [{"id": r.get("news_id"), "create_time_ms": r.get("create_time_ms"),
                      "title": r.get("title"), "summary": r.get("summary"),
                      "encoded_url": r.get("encoded_url")} for _, r in ndf.iterrows()]
            stocks = [{"code": r.get("ticker") or r.get("code"),
                       "reason": r.get("limit_up_reason") or ""} for r in ladder]
            matched = NF.match_by_stock(stocks, items, max_per=1) or {}
        except Exception:  # noqa: BLE001
            matched = {}
    table = []
    amounts: Dict[str, float] = {}
    if date and ladder:
        try:
            amounts = _q.amount_map([str(r.get("ticker") or r.get("code") or "")
                                     for r in ladder[:cap]], date)
        except Exception:  # noqa: BLE001
            amounts = {}
    for r in ladder[:cap]:
        code = str(r.get("ticker") or r.get("code") or "").zfill(6)
        ex = extra.get(code) or {}
        seal = float(r.get("seal_money") or 0)
        # 封成比 = 封单金额 ÷ 当日成交额 × 100（用户口径；也可换算封单量÷涨停成交量）
        amt = amounts.get(code)
        seal_ratio = (seal / amt * 100.0) if (seal and amt) else None
        hit = (matched.get(code) or [{}])[0]
        table.append({
            "板数": int(r.get("continue_day_cnt") or 1), "代码": code,
            "名称": r.get("name"), "题材": (r.get("limit_up_reason") or "")[:18],
            "首封": r.get("limit_up_time"),
            "封单(亿)": round(seal / 1e8, 2) if seal else None,
            "封成比%": round(seal_ratio, 3) if seal_ratio is not None else None,
            "ratio10": (("%.1f(%s)" % (float(ex["ratio10"]) * 100, ex.get("n10") or "?"))
                        if ex.get("ratio10") is not None else None),
            "ratio30": (("%.1f(%s)" % (float(ex["ratio30"]) * 100, ex.get("n30") or "?"))
                        if ex.get("ratio30") is not None else None),
            "资讯": (str(hit.get("title") or "")[:28] or None),
        })
    return {"梯队形态": "%s（%s）｜首板 %d 家" % (
                "断层" if broken else "连续",
                "、".join("%d板%d家" % (n, dist[n]) for n in hs) or "无2板以上",
                dist.get(1, 0)),
            "附加口径": "封成比=封单金额 ÷ 当日成交额 ×100%（%）；"
                        "ratio10/30=偏离红线占比（逐票日线+板块基准重算，括号内为窗口 n）",
            "明细(2板以上)": table or "（无）"}


def _sec_c_hist(date: str, top: int = 10):
    """历史日期的「板块强度」：用当日涨停股的行业/概念**家数**（库可复算）。"""
    try:
        import datetime as _dt
        from collections import Counter

        from src.data import query as _q

        if not date or str(date) == _dt.datetime.now().strftime("%Y%m%d"):
            return None                       # 当日走实时
        pool = _q.limit_up_pool_df(date)
        if pool is None or pool.empty:
            return None
        codes = {str(c).zfill(6) for c in pool["code"].tolist()}
        smap = _q.sector_map_df()
        if smap is None or smap.empty:
            return None
        h3: Dict[str, str] = {}
        conc: Dict[str, set] = {}
        for _, r in smap.iterrows():
            c = str(r["code"]).zfill(6)
            if r["type"] == "industry" and r.get("level") == "h3":
                h3[c] = r["sector_code"]
            elif r["type"] == "concept":
                conc.setdefault(r["sector_code"], set()).add(c)
        c3 = Counter(h3.get(c, "未分类") for c in codes)
        cc = sorted(((n, len(codes & cs)) for n, cs in conc.items()), key=lambda x: -x[1])[:top]
        return {"口径": "历史（涨停股家数 · 库 t_limit_up_pool + t_stock_sector_map · %s）" % date,
                "行业": {"家数Top": [{"名称": k, "涨停家数": v} for k, v in c3.most_common(top)]},
                "概念": {"家数Top": [{"名称": k, "涨停家数": v} for k, v in cc]}}
    except Exception:  # noqa: BLE001
        return None


def sec_C(date: str = "", top: int = 10, bottom: int = 5) -> Dict[str, Any]:
    """主线题材：当日=行业/概念涨幅榜（实时）；历史=涨停股行业/概念家数（库）。"""
    hist = _sec_c_hist(date, top) if date else None
    if hist:
        return hist
    out: Dict[str, Any] = {}
    try:
        ranked = sector_rank.rank_multi(("industry", "cn_concept", "tszs"),
                                        top=top, bottom=bottom)
    except Exception as e:  # noqa: BLE001
        return {"板块排名": _err(e)}
    out["口径"] = ("实时（板块涨幅无历史接口%s）" % (" · 所选 " + str(date) if date else ""))
    for tag, title in (("industry", "行业"), ("cn_concept", "概念"), ("tszs", "特色指数")):
        d = ranked.get(tag) or {}
        if not d.get("total"):
            out[title] = "（未取：无数据或无权限）"
            continue
        out[title] = {"涨幅Top": [{"名称": x["name"], "涨跌幅%": round(x["pct"], 2)}
                                  for x in d.get("top") or []],
                      "跌幅Top": [{"名称": x["name"], "涨跌幅%": round(x["pct"], 2)}
                                  for x in d.get("bottom") or []]}
    return out


def sec_D(fast: bool = False, top: int = 10, date: str = "") -> Dict[str, Any]:
    """D 资金面与龙虎榜：行业/概念/个股/龙虎榜 四块 × 即时/3/5/10/20 日（各 Top10 流入/流出）。

    - 历史日期：**只读自建快照**（t_fund_flow_daily / t_stock_fund_daily）；没有就留空并说明，
      **绝不拿实时数据替代**。
    - 今日：实时接口（连即时都没有时也留空，不伪造）。
    """
    from src.data import query as _q

    out: Dict[str, Any] = {}
    periods = (0,) if fast else (0, 3, 5, 10, 20)

    def _lab(p):
        return "即时" if p == 0 else "%d日" % p

    def _pack(rows, name_key, net_key, topn):
        return [{ "名称": r.get(name_key), "净额(亿)": r.get(net_key)} for r in rows[:topn]]

    hist = bool(date)
    has_any = False
    if hist:
        # 1) 行业 / 概念（t_fund_flow_daily）
        for kind, title in (("industry", "行业"), ("concept", "概念")):
            try:
                df = _q.fund_flow_df(date, kind)
            except Exception as e:  # noqa: BLE001
                out["%s-库" % title] = _err(e)
                continue
            if df is None or df.empty:
                continue
            has_any = True
            for p in periods:
                s2 = df[df["period"] == p]
                if s2.empty:
                    continue
                s2 = s2.sort_values("net", ascending=False)
                out["%s-%s" % (title, _lab(p))] = {
                    "净流入Top": _pack(s2.to_dict("records"), "name", "net", top),
                    "净流出Top": _pack(list(reversed(s2.to_dict("records"))), "name", "net", top)}
        # 2) 个股（t_stock_fund_daily）
        try:
            sf = _q.stock_fund_df(date)
            if sf is not None and not sf.empty:
                has_any = True
                for p in periods:
                    s2 = sf[sf["period"] == p]
                    if s2.empty:
                        continue
                    up = s2[s2["side"] == "up"].sort_values("net", ascending=False)
                    dn = s2[s2["side"] == "down"].sort_values("net")
                    out["个股-%s" % _lab(p)] = {
                        "净流入Top": _pack(up.to_dict("records"), "name", "net", top),
                        "净流出Top": _pack(dn.to_dict("records"), "name", "net", top)}
        except Exception as e:  # noqa: BLE001
            out["个股-库"] = _err(e)
        out["口径"] = (("库（自建快照 t_fund_flow_daily + t_stock_fund_daily · %s）" % date)
                       if has_any else
                       "（该日资金流快照未入库：行业/概念/个股均空——历史只认自建快照，不拿实时替代）")
    else:
        # 3) 当日：实时（行业/概念/个股，各 5 档）
        for kind, title in (("industry", "行业"), ("concept", "概念"), ("stock", "个股")):
            for p in periods:
                try:
                    up = ths_fund.fetch_fund_flow(kind, 1, "desc", "je", p)[:top]
                    dn = ths_fund.fetch_fund_flow(kind, 1, "asc", "je", p)[:top]
                except Exception as e:  # noqa: BLE001
                    out["%s-%s" % (title, _lab(p))] = _err(e)
                    continue
                if not up and not dn:
                    out["%s-%s" % (title, _lab(p))] = "（未取：实时接口无返回）"
                    continue
                out["%s-%s" % (title, _lab(p))] = {
                    "净流入Top": _pack(up, "name", "net", top),
                    "净流出Top": _pack(dn, "name", "net", top)}
        out["口径"] = "实时（同花顺资金流：行业/概念/个股 × 5 档）"
    # 4) 龙虎榜：净买入 Top10 / 净卖出 Top10
    if date:
        try:
            from src.data import repo as _repo
            df = _q.dragon_tiger_df(date)
            if df is None or df.empty:
                try:
                    _repo.get_data("dragon_tiger", date)     # 历史回补
                except Exception:  # noqa: BLE001
                    pass
                df = _q.dragon_tiger_df(date)
            if df is not None and not df.empty:
                col = ("net_buy" if "net_buy" in df.columns
                       else ("net_buy_amount" if "net_buy_amount" in df.columns else None))
            else:
                col = None
            if col:
                import pandas as pd
                d2 = df.copy()
                d2[col] = pd.to_numeric(d2[col], errors="coerce")
                if int(d2[col].notna().sum()) == 0:
                    # 老数据缺净买额（字段映射修正前入库）→ 强制重取一次
                    try:
                        from src.data import repo as _r2
                        _r2._fetch_and_store("dragon_tiger", date)
                        df = _q.dragon_tiger_df(date)
                        d2 = df.copy()
                        d2[col] = pd.to_numeric(d2[col], errors="coerce")
                    except Exception:  # noqa: BLE001
                        pass
                d2 = d2.dropna(subset=[col]) if col in d2.columns else d2
                if d2.empty:
                    out["龙虎榜"] = ("（该日龙虎榜缺净买/净卖额：源字段未提供或已失效，"
                                     "已尝试按官方字段 net_value 重取）")
                else:
                    d2 = d2.sort_values(col, ascending=False)
                    cols = [c for c in ("code", "name", "reason", col) if c in d2.columns]
                    out["龙虎榜"] = {"净买入Top10": d2[cols].head(10).to_dict("records"),
                                     "净卖出Top10": d2[cols].tail(10).iloc[::-1].to_dict("records"),
                                     "口径": "库 t_dragon_tiger（按 %s 排序 · %d 行）" % (col, len(d2))}
            elif df is not None and not df.empty:
                out["龙虎榜"] = "（库有数据但缺 net_buy 列，无法按净额排序）"
            else:
                out["龙虎榜"] = "（该日龙虎榜未入库/未公示）"
        except Exception as e:  # noqa: BLE001
            out["龙虎榜"] = _err(e)
    out["来源"] = ("行业/概念：t_fund_flow_daily（自建）或同花顺资金流实时；个股：t_stock_fund_daily（自建，Top/Bottom100）"
                   "或 ths_fund(kind=stock)；龙虎榜：t_dragon_tiger（缺则官方 dragon-tiger-list 回补）")
    return out


def sec_E(date: str = "", cap: int = 10, pools: Optional[Any] = None) -> Any:
    """亏钱效应：跌停/炸板家数 + 炸板集中题材 + 明细（官方池）。"""
    if pools:
        dn, zb = pools[2], pools[1]
    else:
        dn = _pool_rows("limit_down_pool", date)   # 库优先
        zb = _pool_rows("limit_break_pool", date)
        if not dn and not zb:
            if not H.enabled():
                return "（未取：无库数据且未配置官方 API Key）"
            try:
                dn = H.limit_down_pool(date) or []
                zb = H.limit_break_pool(date) or []
            except Exception as e:  # noqa: BLE001
                return _err(e)
    out: Dict[str, Any] = {"跌停": "%d 只" % len(dn), "炸板": "%d 只" % len(zb)}
    reasons: Dict[str, int] = {}
    for r in zb:
        k = str(r.get("limit_up_reason") or r.get("reason") or "未标注").split("+")[0]
        reasons[k] = reasons.get(k, 0) + 1
    if reasons and set(reasons) != {"未标注"}:
        out["炸板集中题材"] = "、".join("%s %d" % (k, v) for k, v in
                                     sorted(reasons.items(), key=lambda x: -x[1])[:5])
    if zb:
        out["炸板明细(前%d)" % cap] = [{"代码": r.get("ticker"), "名称": r.get("name"),
                                       "开板次数": r.get("open_times")} for r in zb[:cap]]
    # 盘中回落 Top10：**全市场**（不局限主板/涨跌停池）
    if date:
        try:
            from src.data import db as _db
            from src.data import query as _q
            from src.data import store as _st
            prev = _q.prev_trade_date(date)
            prev8 = (prev.strftime("%Y%m%d") if hasattr(prev, "strftime")
                     else str(prev).replace("-", "")) if prev is not None else ""
            tops = _q.retrace_top(date, prev8, top=10) if prev8 else []
            if tops:
                try:
                    sdf = _st.load_df(_db.get_engine(), "t_sec_info")
                    nmap = dict(zip(sdf["code"].astype(str).str.zfill(6), sdf["name"]))
                except Exception:  # noqa: BLE001
                    nmap = {}
                for r in tops:
                    r["名称"] = nmap.get(r["代码"], "")
                out["盘中回落Top10"] = tops
            else:
                out["盘中回落Top10"] = "（未取：该日全市场日K不足，需 t_daily_bar 连续两日）"
        except Exception as e:  # noqa: BLE001
            out["盘中回落Top10"] = _err(e)
    out["来源"] = ("跌停/炸板：库 t_limit_down_pool / t_limit_break_pool；"
                   "回落：t_daily_bar 全市场 JOIN（当日 high/close 与上一交易日 close）")
    return out


def sec_F() -> Any:
    """持仓诊断：纸面账户 + 手动覆盖，补现价/涨跌幅/来源。"""
    try:
        rows, src = HD.view_holdings()
    except Exception as e:  # noqa: BLE001
        return _err(e)
    if not rows:
        return "（空仓）"
    try:
        q = hq_quote([r["code"] for r in rows]) or {}
    except Exception:  # noqa: BLE001
        q = {}
    table = []
    for r in rows:
        it = q.get(r["code"]) or {}
        table.append({"代码": r["code"], "股数": r.get("shares"),
                      "成本": r.get("avg_cost"), "现价": it.get("price"),
                      "涨跌幅%": (round(float(it["pct"]), 2)
                                  if it.get("pct") is not None else None),
                      "覆盖": "手动" if r.get("override") else "纸面"})
    return {"来源": src, "持仓": table}


def _hot_codes(limit: int = 200) -> List[str]:
    """热度榜代码：单次上限 100 → 用「日榜 100 + 小时榜 100」合并近似 1~200（去重保序）。"""
    out: List[str] = []
    for period in ("day", "hour"):
        try:
            rows = H.hot_stock_list(period, 100) or []
        except Exception:  # noqa: BLE001
            continue
        for it in rows:
            c = _code(it)
            if c and c not in out:
                out.append(c)
        if len(out) >= limit:
            break
    return out[:max(1, int(limit))]


def _ensure_bars_with_budget(codes: List[str], date: str, budget: float = 60.0) -> bool:
    """补日线到目标日，**最多等 budget 秒**；超时/异常都返回 False（不阻塞整篇）。

    `ensure_bars` 内部逐只抓 THS（网络慢时会拖很久）；这里用 daemon 线程 + join(timeout)，
    超时后照常往下走——没补到的票会被 `is_fresh` 拦掉并计入「过期跳过」。
    """
    import threading

    from src.data import review_bars as RBars
    box: Dict[str, Any] = {}

    def _work() -> None:
        try:
            box["res"] = RBars.ensure_bars(codes, date)
            RBars.clear_bars_cache()
        except Exception as e:  # noqa: BLE001
            box["err"] = type(e).__name__

    t = threading.Thread(target=_work, daemon=True)
    t.start()
    t.join(max(1.0, float(budget)))
    return not t.is_alive() and "err" not in box


def _free_shares_with_budget(codes: List[str], budget: float = 45.0) -> Dict[str, Optional[float]]:
    """批量取自由流通股本，**总预算 budget 秒**；超时用已拿到的部分（其余 None）。"""
    import threading

    from src.data import free_float as FF
    out: Dict[str, Optional[float]] = {}

    def _work() -> None:
        for c in codes:
            try:
                out[c] = FF.free_shares(c)[0]
            except Exception:  # noqa: BLE001
                out[c] = None

    t = threading.Thread(target=_work, daemon=True)
    t.start()
    t.join(max(1.0, float(budget)))
    return dict(out)


def sec_G(date: str = "", max_candidates: int = 30, with_float: bool = True,
          top: int = 40) -> Any:
    """明日观察池：热度榜（日+小时合并 ≈1~200）→ **补日线到目标日** → 本地日线 + 池历史 +
    自由流通股本 → 5 条件筛选。"""
    if not H.enabled():
        return "（未取：热度榜需官方 API Key）"
    try:
        codes = _hot_codes(200)[:max(1, int(max_candidates))]
    except Exception as e:  # noqa: BLE001
        return _err(e)
    if not codes:
        return "（无数据）"
    from src.data import name_cache as NC
    _ensure_bars_with_budget(codes, date) if date else None
    pools = W.load_pools()
    bars = {}
    stale = 0
    for c in codes:
        df = WS.load_bars(c)
        if df is None or not WS.is_fresh(df, date, max_lag_days=3):
            stale += 1
            continue
        bars[c] = df
    shares: Dict[str, Optional[float]] = {}
    basis = "未取"
    if with_float and bars:
        # 1) 库优先（t_free_float），2) 缺的再用东财 F10 补并顺手入库
        try:
            from src.data import query as _q
            ff = _q.free_float_df(date) if date else None
            if ff is not None and not ff.empty:
                for _, r in ff.iterrows():
                    try:
                        v = float(r.get("free_share"))
                    except (TypeError, ValueError):
                        continue
                    if v > 0:
                        shares[str(r["code"]).zfill(6)] = v
                if shares:
                    basis = "库 t_free_float"
        except Exception:  # noqa: BLE001
            pass
        missing = [c for c in bars if c not in shares]
        if missing:
            got = _free_shares_with_budget(missing, budget=45.0)
            rows = []
            for c, v in got.items():
                if v:
                    shares[c] = v
                    rows.append({"trade_date": date, "code": c, "free_share": int(v),
                                 "source": "em_free"})
            if rows:
                try:
                    from src.data import repo as _repo
                    _repo.save_item_rows("free_float", rows, date)   # 顺手入库（历史可复用）
                except Exception:  # noqa: BLE001
                    pass
                if basis == "未取":
                    basis = "东财F10（非限售口径，换手偏小）"
    try:
        picked = WS.assemble(bars, names=NC.load_names(), shares=shares, pools=pools,
                             hot_codes=codes, st_codes=NC.st_codes(), top=top, as_of=date)
    except Exception as e:  # noqa: BLE001
        return _err(e)
    as_of = sorted({r.get("as_of") for r in picked if r.get("as_of")})

    def _turn(code: str):
        """实际换手率 = 当日成交股数 ÷ 自由流通股本 × 100。"""
        fs = shares.get(code)
        df = bars.get(code)
        if not fs or df is None or len(df) == 0:
            return None
        try:
            vol = float(df["volume"].iloc[-1])
        except Exception:  # noqa: BLE001
            return None
        return round(vol / fs * 100.0, 2) if fs else None

    return {"候选": len(bars), "过期跳过": stale, "换手口径": basis,
            "数据截至": ("、".join(as_of) if as_of else "—"),
            "观察池": [{"代码": r["code"], "名称": r.get("name"),
                        "10日涨幅%": round(float(r.get("pct10") or 0) * 100, 2),
                        "实际换手率%": _turn(r["code"])} for r in picked]
            or "（空：无同时满足条件）"}


# ---------------------------------------------------------------- 时段编排
# ---------------- H 段：消息面（规则分级，无大模型） ----------------
_NEWS_RULES = (
    ("S", "S 级（政策/监管）",
     "央行|证监会|国务院|国常会|政治局|财政部|发改委|工业和信息化部|降准|降息|LPR|印花税|注册制"
     "|并购重组|监管|约谈|立案|反垄断|关税"),
    ("A", "A 级（产业催化）",
     "中标|订单|签订|合同|涨价|提价|获批|批准|扩产|投产|量产|突破|首发|试点|补贴|招标|集采|开工"),
    ("B", "B 级（公司事件）",
     "回购|增持|减持|业绩预告|预增|预亏|停牌|复牌|重组|股权|质押|诉讼|处罚|问询|解禁|分红"),
)


def grade_news(title: str) -> str:
    """按关键词给快讯分级：S 政策/监管 → A 产业催化 → B 公司事件 → C 其他（纯规则、可复算）。"""
    t = title or ""
    for code, _label, pat in _NEWS_RULES:
        if re.search(pat, t):
            return code
    return "C"


def sec_H(date: str = "", top: int = 3) -> Any:
    """H 段：**按所选日期**读两个库（t_news_flash + t_cls_telegraph），规则分级 + 涨停原因交叉。

    - 只取该日数据；该日没有就**明确留空并注明原因**，绝不用最新新闻充数。
    - 去重：标题前 30 字相同视为同一事件；与当日涨停原因关键词交叉的标「★催化」。
    """
    import datetime as dt
    from collections import Counter

    from src.data import query as _q

    rows: List[Any] = []          # (ms, title, src)
    cnt = {"news_flash": 0, "cls": 0}
    try:
        nf = _q.news_flash_df(2000, date) if date else _q.news_flash_df(2000)
        if nf is not None and not nf.empty:
            cnt["news_flash"] = len(nf)
            for _, r in nf.iterrows():
                t = str(r.get("title") or "").strip()
                if t:
                    rows.append((int(r.get("create_time_ms") or 0), t, "news_flash"))
    except Exception as e:  # noqa: BLE001
        return _err(e)
    try:
        cl = _q.cls_telegraph_df(2000, date) if date else _q.cls_telegraph_df(2000)
        if cl is not None and not cl.empty:
            cnt["cls"] = len(cl)
            for _, r in cl.iterrows():
                t = str(r.get("title") or "").strip()
                if not t:
                    continue
                try:
                    ms = int(dt.datetime.fromisoformat(str(r.get("ts"))).timestamp() * 1000)
                except Exception:  # noqa: BLE001
                    ms = 0
                lv = str(r.get("level") or "").upper()
                rows.append((ms, ("【红字】" if lv in ("A", "B") else "") + t, "cls"))
    except Exception:  # noqa: BLE001
        pass
    if not rows:
        return ("（未取：所选日期 %s 两个库均无快讯（t_news_flash=%d / t_cls_telegraph=%d）。"
                "历史快讯只能靠当日抓取入库，未入库的日期无法补回——故不回退最新新闻）"
                % (date or "最新", cnt["news_flash"], cnt["cls"]))
    uniq: List[Any] = []
    seen = set()
    for ms, t, src in rows:
        key = t[:30]
        if key in seen:
            continue
        seen.add(key)
        uniq.append((ms, t, src))
    # 涨停原因 → 催化词 → 交叉标记
    cat_keys = set()
    try:
        from src.factors import news_flash as NF
        pool = _q.limit_up_pool_df(date) if date else None
        if pool is not None and not pool.empty:
            words = Counter()
            for _, r in pool.iterrows():
                words.update(NF.split_reasons([str(r.get("limit_up_reason") or "")], min_len=4))
            if words:
                for ms, t, _s in uniq:
                    if any(w and w in t for w in words):
                        cat_keys.add(t[:30])
    except Exception:  # noqa: BLE001
        pass
    uniq.sort(key=lambda x: -x[0])
    buckets: Dict[str, List[Any]] = {"S": [], "A": [], "B": [], "C": []}
    for ms, t, _src in uniq:
        tag = "★" if t[:30] in cat_keys else ""
        buckets[grade_news(t)].append((ms, tag + t))
    out: Dict[str, Any] = {}
    out["检索"] = ("按所选日期 %s ｜ t_news_flash %d 条 + t_cls_telegraph %d 条"
                   % (date or "（最新）", cnt["news_flash"], cnt["cls"]))
    out["统计"] = "去重 %d 条 ｜ S %d ｜ A %d ｜ B %d ｜ C %d ｜ 涨停原因交叉命中 %d" % (
        len(uniq), len(buckets["S"]), len(buckets["A"]),
        len(buckets["B"]), len(buckets["C"]), len(cat_keys))
    for code, label, _pat in _NEWS_RULES:
        items = buckets[code][:top]
        if not items:
            continue
        out[label] = ["%s %s" % (
            (dt.datetime.fromtimestamp(ms / 1000.0).strftime("%m-%d %H:%M") if ms else "--:--"),
            t) for ms, t in items]
    out["说明"] = ("分级=关键词规则（可复算）；★=与当日涨停原因命中（交叉筛选）；"
                   "每级只列前 %d 条，仅作消息面提示" % top)
    return out


def build_post(date: str = "", fast: bool = False, with_float: bool = True,
               max_candidates: int = 60, deep: bool = False) -> Dict[str, Any]:
    """盘后：A → H 全量；deep=True 追加 M/I/X/FIN 深度段（关键信息/结论由 summarise 生成）。"""
    data: Dict[str, Any] = {"date": date}
    data["A"] = sec_A(date)
    data["B"] = sec_B(date)
    c_sec = sec_C(date)
    if isinstance(c_sec, dict):
        c_sec["读法"] = CM.comment_mainline(c_sec)
    data["C"] = c_sec
    d_sec = sec_D(fast=fast, date=date)
    if isinstance(d_sec, dict):
        d_sec["读法"] = CM.comment_funds(d_sec)
    data["D"] = d_sec
    e_sec = sec_E(date)
    if isinstance(e_sec, dict):
        e_sec["读法"] = CM.comment_loss(e_sec)
    data["E"] = e_sec
    data["F"] = sec_F()
    data["G"] = sec_G(date, max_candidates=max_candidates, with_float=with_float)
    try:
        data["H"] = sec_H(date)
    except Exception as e:  # noqa: BLE001
        data["H"] = _err(e)
    if deep:
        data["M"] = sec_M(date)
        data["I"] = sec_I(date)
        data["X"] = sec_X(date)
        data["FIN"] = sec_FIN(date)
        data["TARGET"] = sec_TARGET(date)
        try:
            data["CHAIN"] = sec_CHAIN(date)
        except Exception as e:  # noqa: BLE001
            data["CHAIN"] = {"口径": _err(e)}
    data["key_info"], data["conclusion"] = summarise(data)
    return data


def export_filename(date: str, segment: str) -> str:
    """导出/分享用的文件名：`A股复盘_20261207_收盘定稿.html`（去掉时段括号与非法字符）。"""
    d = str(date).replace("-", "")[:8]
    label = SEGMENT_LABEL.get(segment) or segment
    for sep in ("（", "("):
        label = label.split(sep)[0]
    label = "".join(ch for ch in label if ch not in '/\\:*?"<>|').strip().replace(" ", "")
    return "A股复盘_%s_%s.html" % (d, label or segment)


def _chain_block(key: str, date: str) -> Dict[str, Any]:
    """单个产业链 → 报告块（摘要 / 分层 / 分层强度 / 5 日演进）。"""
    from src.factors import chain as CH

    snap = CH.chain_snapshot(key, date)
    tbl = []
    for L in snap["layers"]:
        limit, brk, down = [], [], []
        for nd in L["nodes"]:
            for s in nd["stocks"]:
                tag = "%s(%s)" % (s["name"], s["status"]) if s["status"] != "—" else s["name"]
                if s["status"] == "涨停":
                    limit.append("%s %s" % (tag, s.get("boards_text") or ""))
                elif s["status"] == "炸板":
                    brk.append(tag)
                elif s["status"] == "跌停":
                    down.append(tag)
        pcts = [s["pct"] for nd in L["nodes"] for s in nd["stocks"]
                if s.get("pct") is not None]
        tbl.append({"层": L["layer"],
                    "环节": "、".join(nd["seg"] for nd in L["nodes"]),
                    "平均": ("%+.2f%%" % (sum(pcts) / len(pcts))) if pcts else "—",
                    "涨停": "、".join(limit) or "—",
                    "炸板/跌停": "、".join(brk + down) or "—"})
    sm = snap["summary"]
    evo = CH.chain_history(key, date, 5)
    return {"key": key, "名称": snap["name"],
            "摘要": "标的 %d ｜ 涨停 %d ｜ 炸板 %d ｜ 跌停 %d ｜ 链上均值 %s" % (
                sm["total"], sm["limit"], sm["break"], sm["down"],
                ("%+.2f%%" % sm["avg_pct"]) if sm["avg_pct"] is not None else "—"),
            "分层强度": tbl, "分层": snap["layers"],
            "演进": ["%s 涨停%s/炸板%s 均值%s" % (r["date"][4:], r["limit"], r["break"],
                                                 ("%+.2f%%" % r["avg_pct"]) if r["avg_pct"] is not None else "—")
                     for r in evo]}


def sec_CHAIN(date: str = "", key: str = "", top_n: int = 2) -> Dict[str, Any]:
    """产业链段：**先按当日主线筛选**，只展示相关链（避免链太多看不过来）。

    · 主线词 = 库 t_sector_rank_daily 当日涨幅前列板块名 + 涨停原因拆分词；
    · 每条链用配置里的 `keywords` 命中数打分，取分最高且 >0 的 top_n 条；
    · 全部未命中 → 展示涨停数最多的那条，并注明"未匹配主线"；
    · 每条链附「近 5 日强弱演进」（库 t_chain_daily）。
    """
    from src.factors import chain as CH

    try:
        terms = CH.mainline_terms(date)
        if key:                        # 显式指定链：跳过筛选
            keys = [key]
            matched = []
        else:
            matched = CH.match_chains(terms)
            keys = [k for k, _s, _h in matched][:top_n]
            if not keys:
                keys = CH.busiest_chains(date, top_n)
        if not keys:
            return {"口径": "（无可展示产业链：config/chains/ 为空）"}
        blocks = [_chain_block(k, date) for k in keys]
        hit_txt = "；".join("%s 命中 %s" % (k, "、".join(h)) for k, _s, h in
                            [(a, b, c) for a, b, c in matched if a in keys]) or "未匹配主线"
        return {"主线": "、".join(terms[:8]) or "（无，库中无板块涨幅/涨停原因）",
                "匹配": hit_txt,
                "chains": blocks,
                "口径": "主线←库 t_sector_rank_daily + t_limit_up_pool；链配置 config/chains/*.json；"
                        "交叉 t_limit_up_pool/break/down + t_daily_bar；演进←库 t_chain_daily（%s）" % date}
    except Exception as e:  # noqa: BLE001
        return {"口径": _err(e)}


def _digits(s: Any) -> Optional[int]:
    d = "".join(ch for ch in str(s or "") if ch.isdigit())
    return int(d) if d else None


def summarise(data: Dict[str, Any]) -> tuple:
    """由 A/E/F 的关键读数生成「关键信息」与「一句话结论」（规则模板，无大模型）。"""
    a = data.get("A") if isinstance(data.get("A"), dict) else {}
    bits: List[str] = []
    for k in ("指数", "成交额", "涨停/封板率/连板"):
        if a.get(k):
            bits.append("%s：%s" % (k, a[k]))
    e = data.get("E") if isinstance(data.get("E"), dict) else {}
    if e.get("跌停"):
        bits.append("跌停 %s ｜ 炸板 %s" % (e.get("跌停"), e.get("炸板")))
    f = data.get("F")
    if isinstance(f, dict) and isinstance(f.get("持仓"), list):
        bits.append("持仓 %d 只（来源 %s）" % (len(f["持仓"]), f.get("来源")))
    concl = "（结论待补：A 段数据不足）"
    try:
        zt = _digits(str(a.get("涨停/封板率/连板") or "").split("涨停")[-1].split("｜")[0])
        dt_n = _digits(e.get("跌停")) or 0
        if dt_n >= 30:
            concl = "跌停 %d 家，退潮加速——降仓/空仓，不接力。" % dt_n
        elif zt is not None and zt >= 100:
            concl = "涨停 %d 家，情绪偏热——只做主线，不追高位。" % zt
        elif zt is not None:
            concl = "涨停 %d 家，结构性行情——按主线低吸、控仓位。" % zt
    except Exception:  # noqa: BLE001
        pass
    return bits, concl


def build_pre(date: str = "") -> Dict[str, Any]:
    """盘前：隔夜外围 + 汇率利率 + 大宗（期货）+ 波动率 + 竞价提示。"""
    data: Dict[str, Any] = {"date": date}
    try:
        from src.data.market_flow import fetch_overseas
        data["盘前-隔夜外围"] = fetch_overseas()
    except Exception as e:  # noqa: BLE001
        data["盘前-隔夜外围"] = _err(e)
    # 以下三项优先用**已入库的原子数据**（盘前/隔夜由 startup_backfill 补齐，无需实时打接口）
    try:
        from src.data import db, store
        rf = store.load_df(db.get_engine(), "t_rate_fx")
        if rf is not None and not rf.empty:
            data["盘前-汇率利率(近5条)"] = rf.tail(5).to_dict("records")
        else:
            data["盘前-汇率利率(近5条)"] = "（库内暂无：隔夜补齐后可用）"
    except Exception as e:  # noqa: BLE001
        data["盘前-汇率利率(近5条)"] = _err(e)
    try:
        from src.data import db, store
        fu = store.load_df(db.get_engine(), "t_futures_daily")
        if fu is not None and not fu.empty:
            cols = [c for c in ("contract_code", "trade_date", "close", "change_pct")
                    if c in fu.columns]
            data["盘前-大宗期货(近5条)"] = fu[cols].tail(5).to_dict("records")
        else:
            data["盘前-大宗期货(近5条)"] = "（库内暂无：期货日K定稿后可用）"
    except Exception as e:  # noqa: BLE001
        data["盘前-大宗期货(近5条)"] = _err(e)
    try:
        from src.data import db, store
        qv = store.load_df(db.get_engine(), "t_qvix")
        if qv is not None and not qv.empty:
            data["盘前-期权波动率QVIX(近5条)"] = qv.tail(5).to_dict("records")
        else:
            data["盘前-期权波动率QVIX(近5条)"] = "（库内暂无）"
    except Exception as e:  # noqa: BLE001
        data["盘前-期权波动率QVIX(近5条)"] = _err(e)
    data["盘前-竞价"] = "（竞价数据见「开盘竞价·撮合 / 定盘」两段）"
    data["key_info"] = ["盘前只做校准：确认今日走哪个剧本（延续/反转）"]
    data["conclusion"] = "（盘前结论：以 9:25 竞价与开盘 5 分钟为准）"
    return data


def build_intra(date: str = "") -> Dict[str, Any]:
    """盘中：与盘后**同一套模板结构**（A~G），但用盘中口径（池子家数而非 statistics）。"""
    import datetime as dt

    d = date or dt.datetime.now().strftime("%Y%m%d")
    data: Dict[str, Any] = {"date": d}
    pools = None
    try:
        if H.enabled():
            pools = (H.limit_up_pool(d) or [], H.limit_break_pool(d) or [],
                     H.limit_down_pool(d) or [])
    except Exception:  # noqa: BLE001  取不到就让各段自己再试/降级
        pools = None
    data["A"] = sec_A_intra(d, pools)
    data["B"] = sec_B(d, cap=20)
    c = sec_C(d, top=8, bottom=5)
    if isinstance(c, dict):
        cm = CM.comment_mainline(c)
        if cm:
            c["读法"] = cm
    data["C"] = c
    dd = sec_D(fast=True, date=d)
    if isinstance(dd, dict):
        cf = CM.comment_funds(dd)
        if cf:
            dd["读法"] = cf
    data["D"] = dd
    e = sec_E(d, pools=pools)
    if isinstance(e, dict):
        cl = CM.comment_loss(e)
        if cl:
            e["读法"] = cl
    data["E"] = e
    data["F"] = sec_F()
    data["key_info"] = _intra_key_info(data)
    data["conclusion"] = _intra_conclusion(data)
    return data


def sec_A_intra(date: str = "", pools: Optional[Any] = None) -> Dict[str, Any]:
    """盘中大盘：指数 / 成交额 / **用池子计家数**（statistics 盘中是残缺快照，不能当收盘用）。

    `pools=(zt, zb, dt)` 可复用同一批池子，避免 A/E 两段数字相差 1~2 家。
    """
    out: Dict[str, Any] = {}
    _today = dt.date.today().strftime("%Y%m%d")
    _hist = bool(date) and date != _today
    if _hist:
        # 历史日的「盘中段」→ 只能读库（当日定稿）。实时接口只能给今天，绝不冒充历史
        out["口径"] = "历史日（%s）· 库定稿数据（该日盘中快照未留存）" % date
        try:
            from src.data import query as _q
            from src.data import store as _store, db as _db
            idx = _store.load_df(_db.get_engine(), "t_index_daily")
            idx = idx[(idx["adjust"] == "none") & (idx["index_code"].isin(
                ["000001.SH", "399001.SZ", "399006.SZ", "000688.SH", "899050.BJ"]))]
            rows = []
            for code, g in idx.groupby("index_code"):
                g = g.sort_values("trade_date")
                hit = g[g["trade_date"].astype(str).str.replace("-", "") == date]
                if hit.empty:
                    continue
                pos = g.index.get_loc(hit.index[0])
                if isinstance(pos, slice) or pos == 0:
                    continue
                prev = float(g["close"].iloc[pos - 1])
                cur = float(g["close"].iloc[pos])
                rows.append("%s %+.2f%%" % (code, (cur / prev - 1) * 100 if prev else 0))
            out["指数"] = " ｜ ".join(rows) if rows else "（该日指数未入库）"
        except Exception as e:  # noqa: BLE001
            out["指数"] = _err(e)
        try:
            from sqlalchemy import text as _sqltext
            from src.data import db as _db
            with _db.get_engine().connect() as _c:
                amt = _c.execute(_sqltext(
                    "SELECT SUM(amount) FROM t_daily_bar WHERE trade_date=:d AND adjust='forward'"),
                    {"d": date}).scalar()
            out["成交额"] = ("全A %.0f 亿（库 t_daily_bar）" % (float(amt) / 1e8)) if amt else "（该日成交额未入库）"
        except Exception as e:  # noqa: BLE001
            out["成交额"] = _err(e)
    if not _hist:
        try:
            idx = index_snapshot() or {}
            if idx:
                out["指数"] = " ｜ ".join("%s %+.2f%%" % (k, float(v.get("pct") or 0))
                                         for k, v in idx.items())
        except Exception as e:  # noqa: BLE001
            out["指数"] = _err(e)
        try:
            amt = index_amount() or {}
            if amt.get("total"):
                out["成交额"] = "沪深京 %.0f 亿（沪深 %.0f 亿）" % (amt["total"], amt.get("hs") or 0)
        except Exception as e:  # noqa: BLE001
            out["成交额"] = _err(e)
    try:
        if not H.enabled():
            out["涨停/封板率/连板"] = "（未取：未配置官方 API Key）"
            return out
        if pools:
            zt, zb, dn = pools
        elif _hist:
            from src.data import query as _q

            def _recs(df):
                return df.to_dict("records") if (df is not None and len(df)) else []

            zt = _recs(_q.limit_up_pool_df(date))
            zb = _recs(_q.limit_break_pool_df(date))
            dn = _recs(_q.limit_down_pool_df(date))
            out["池口径"] = "库 t_limit_up_pool / t_limit_break_pool / t_limit_down_pool（定稿）"
        else:
            zt = H.limit_up_pool(date) or []
            zb = H.limit_break_pool(date) or []
            dn = H.limit_down_pool(date) or []
        try:
            lb = len([r for r in zt if int(r.get("continue_day_cnt") or 1) >= 2])
            mx = max([int(r.get("continue_day_cnt") or 1) for r in zt] or [0])
        except Exception:  # noqa: BLE001
            lb, mx = None, None
        seal = (len(zt) / float(len(zt) + len(zb)) * 100) if (zt or zb) else None
        out["涨停/封板率/连板"] = "涨停 %d ｜ 炸板 %d ｜ 封板率 %s ｜ 连板 %s ｜ 最高 %s 板 ｜ 跌停 %d" % (
            len(zt), len(zb), ("%.1f%%" % seal) if seal is not None else "—",
            lb if lb is not None else "—", mx if mx else "—", len(dn))
    except Exception as e:  # noqa: BLE001
        out["涨停/封板率/连板"] = _err(e)
    return out


def _intra_key_info(data: Dict[str, Any]) -> List[str]:
    """盘中「关键信息」：只放 3~4 条可快速判断的（指数 / 家数 / 梯队 / 持仓）。"""
    out: List[str] = []
    a = data.get("A") if isinstance(data.get("A"), dict) else {}
    if a.get("指数"):
        out.append(str(a["指数"]))
    if a.get("成交额"):
        out.append(str(a["成交额"]))
    if a.get("涨停/封板率/连板"):
        out.append(str(a["涨停/封板率/连板"]))
    b = data.get("B")
    if isinstance(b, dict) and b.get("梯队形态"):
        out.append(str(b["梯队形态"]))
    f = data.get("F")
    if isinstance(f, dict) and f.get("持仓"):
        out.append("持仓 %d 只（%s）" % (len(f["持仓"]), f.get("来源") or "—"))
    return out


def _intra_conclusion(data: Dict[str, Any]) -> str:
    """盘中一句话结论（规则）：家数 + 梯队 + 主线强弱，不给情绪阶段（盘中口径不可靠）。"""
    a = data.get("A") if isinstance(data.get("A"), dict) else {}
    txt = str(a.get("涨停/封板率/连板") or "")
    import re
    zt = re.search(r"涨停\s*(\d+)", txt)
    zb = re.search(r"炸板\s*(\d+)", txt)
    dn = re.search(r"跌停\s*(\d+)", txt)
    b = data.get("B") if isinstance(data.get("B"), dict) else {}
    shape = str(b.get("梯队形态") or "")
    parts: List[str] = []
    if zt:
        n = int(zt.group(1))
        parts.append("盘中涨停 %d 家" % n)
    if zb and dn:
        parts.append("炸板 %s / 跌停 %s" % (zb.group(1), dn.group(1)))
    if "断层" in shape:
        parts.append("梯队断层（高位无接力层）→ 不追高、做低位")
    elif "连续" in shape:
        parts.append("梯队连续 → 可做接力")
    return "，".join(parts) + "。" if parts else "（盘中结论：以实时主线与持仓强弱为准）"



def build_weekly(date: str = "") -> Dict[str, Any]:
    """周复盘：读 sentiment_history.csv 最近 5 个交易日（T/ΔT/阶段）+ 周主线。

    注意：CSV 真实列名是 `zt_count / zhaban_count / lianban_count / temperature_delta / zhaban_rate`
    （v7.53 之前按 `zt/zb/lianban/delta/seal_rate` 读 → 全 None，周复盘看起来"没数据"）。
    """
    data: Dict[str, Any] = {"date": date}
    rows: List[Dict[str, Any]] = []
    try:
        from src.data import query
        from src.factors.pool_temp import temperature
        from src.factors.sentiment import classify_cycle_temperature
        hist = [h for h in query.pool_history_list("ths")
                if h.get("date") and h.get("zt") is not None]
        for d in sorted(h["date"] for h in hist)[-5:]:
            rec = next((h for h in hist if h["date"] == d), {})
            t = temperature(hist, d) or {}
            stage = ""
            if t and not t.get("error") and t.get("temperature") is not None:
                stage = classify_cycle_temperature({
                    "temperature": t.get("temperature"),
                    "temperature_delta": t.get("temperature_delta"),
                    "zhaban_rate": t.get("zhaban_rate")}) or ""
            r = {"date": d}
            r["zt"] = _first_num(rec, "zt")
            r["zb"] = _first_num(rec, "zb")
            r["dt"] = _first_num(rec, "dt")
            r["lianban"] = _first_num(rec, "lianban")
            r["max_board"] = _first_num(rec, "max_board")
            r["temperature"] = t.get("temperature")
            r["delta"] = t.get("temperature_delta")
            zr = t.get("zhaban_rate")
            sr = _first_num(rec, "seal_rate")
            r["seal_rate"] = sr if sr is not None else (
                (1.0 - zr) if zr is not None else None)   # 封板率 = 1 − 炸板率
            r["stage"] = stage
            if r["date"]:
                rows.append(r)
    except Exception as e:  # noqa: BLE001
        data["周-情绪序列"] = _err(e)
    if rows:
        data["周-情绪序列"] = rows
    data["周-主线"] = sec_C(date, top=5, bottom=3)
    data["key_info"] = _weekly_key_info(rows)
    data["conclusion"] = _weekly_conclusion(rows)
    return data


def _first_num(rec: Dict[str, Any], *names: str) -> Optional[float]:
    """从一行里取第一个可用数值（跳过 NaN / 空）。"""
    for n in names:
        v = rec.get(n)
        if v is None:
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f == f:          # 排除 NaN
            return f
    return None


def _weekly_key_info(rows: List[Dict[str, Any]]) -> List[str]:
    """周复盘「关键信息」：直接给 5 日的 T/ΔT 序列，不让人再点开表。"""
    if not rows:
        return ["情绪序列为空：先跑 `py run.py pool_backfill --days 6` 补齐 sentiment_history.csv"]
    seg = []
    for r in rows:
        t, d = r.get("temperature"), r.get("delta")
        seg.append("%s T=%s%s" % (
            str(r.get("date") or "")[4:],
            ("%.1f" % t) if isinstance(t, (int, float)) else "—",
            ("/ΔT=%+.1f" % d) if isinstance(d, (int, float)) else ""))
    out = ["近 5 日：" + " ｜ ".join(seg)]
    last = rows[-1]

    def _i(v):                      # 数值美化：39.0 → 39
        if isinstance(v, (int, float)):
            return "%d" % v if float(v).is_integer() else "%.1f" % v
        return "—"
    out.append("最新一日（%s）：涨停 %s ｜ 跌停 %s ｜ 炸板 %s ｜ 封板率 %s ｜ 连板 %s ｜ 最高 %s 板 ｜ 阶段 %s"
               % (last.get("date"), _i(last.get("zt")), _i(last.get("dt")), _i(last.get("zb")),
                  ("%.1f%%" % (100 * float(last["seal_rate"])))
                  if isinstance(last.get("seal_rate"), (int, float)) else "—",
                  _i(last.get("lianban")), _i(last.get("max_board")), last.get("stage") or "—"))
    return out


def _weekly_conclusion(rows: List[Dict[str, Any]]) -> str:
    """周结论（规则）：看 T/ΔT 的趋势方向，而不是单日读数。"""
    if not rows:
        return "（周结论：情绪序列缺失，先跑 py run.py pool_backfill --days 6）"
    ts = [r.get("temperature") for r in rows if isinstance(r.get("temperature"), (int, float))]
    ds = [r.get("delta") for r in rows if isinstance(r.get("delta"), (int, float))]
    parts: List[str] = []
    if len(ts) >= 2:
        parts.append("T 由 %.1f → %.1f（%s）" % (
            ts[0], ts[-1],
            "回升" if ts[-1] > ts[0] else ("走弱" if ts[-1] < ts[0] else "持平")))
    if ds:
        neg = sum(1 for x in ds if x < 0)
        parts.append("ΔT 近 %d 日中 %d 日为负（%s）" % (
            len(ds), neg,
            "连续走弱" if neg == len(ds) else ("多数走弱" if neg * 2 > len(ds) else "震荡")))
    stage = rows[-1].get("stage")
    if stage:
        parts.append("当前阶段 **%s**" % stage)
    hint = ""
    if (stage or "") in ("retreat", "ice"):
        hint = "——下周以防守为主：只做低位、控仓位，不接力高位"
    elif (stage or "") in ("climax", "ferment"):
        hint = "——可参与主线，但注意高位分歧，逐步减仓"
    return "，".join(parts) + (hint or "。")


BUILDERS = {"post": build_post, "pre": build_pre,
            "intra": build_intra, "weekly": build_weekly}


def _stamp() -> str:
    """本地时间戳 `YYYY-MM-DD HH:MM:SS`（报告里用来分辨「这是几点生成的」）。"""
    import datetime as dt

    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def build(phase: str = "post", date: str = "", **kw: Any) -> Dict[str, Any]:
    if phase not in BUILDERS:
        raise ValueError("phase ∈ %s" % (tuple(BUILDERS),))
    data = BUILDERS[phase](date, **kw)
    data.setdefault("generated_at", _stamp())
    return data


def recent_days(date: str, n: int = 5) -> List[str]:
    """近 n 个交易日（含 date，倒序）。离线合并三个来源：

        ① `data/cache/limit_pool/*.json` 的文件名（每个交易日一个，最可靠）
        ② `src.web.features.trading_days()`（池历史/情绪序列里的日期）
        ③ date 本身（今天可能还没落盘）

    只用 ② 会滞后（实测 `pool_history_ths.json` 最新只到 12-01，缺 12-02）。
    """
    d0 = str(date or "")
    days = set()
    try:
        pool_dir = os.path.join("data", "cache", "limit_pool")
        for f in os.listdir(pool_dir):
            stem = os.path.splitext(f)[0]
            if len(stem) == 8 and stem.isdigit():
                days.add(stem)
    except Exception:  # noqa: BLE001
        pass
    try:
        from src.web.features import trading_days
        days.update(str(d) for d in trading_days(60))
    except Exception:  # noqa: BLE001
        pass
    if d0:
        days.add(d0)
    return sorted((d for d in days if d0 and d <= d0), reverse=True)[:max(1, n)]


# ---------------- 时段模型（11 段：10 交易时段 + 周末）与产物前缀 ----------------
# 时段定义唯一事实来源：src/data/timeframe.py（原子层与视图层共用同一口径）
from src.data.timeframe import SEGMENTS, SEGMENT_LABEL, detect_segment  # noqa: F401,E402

# 产物前缀：每段一个，避免互相覆盖；close 沿用历史名 review_template（兼容旧文件）
SEGMENT_PREFIX: Dict[str, str] = {
    "pre": "review_pre",
    "auction_live": "review_auction_live",
    "auction_final": "review_auction_final",
    "am": "review_am",
    "midday": "review_midday",
    "pm": "review_pm",
    "tail": "review_tail",
    "close": "review_template",
    "after": "review_after",
    "overnight": "review_overnight",
    "weekly": "review_weekly",
}

# ---- 向后兼容：旧 4 段（/report?phase=post 等仍可用）----
PHASES = ("pre", "intra", "post", "weekly")

PREFIX: Dict[str, str] = {"post": "review_template", "pre": "review_pre",
                          "intra": "review_intra", "weekly": "review_weekly"}

PHASE_LABEL: Dict[str, str] = {"pre": "盘前", "intra": "盘中", "post": "盘后",
                               "weekly": "周复盘"}

# 段 → 旧 phase（兼容）
_SEG2PHASE = {
    "pre": "pre", "auction_live": "pre", "auction_final": "pre",
    "am": "intra", "midday": "intra", "pm": "intra", "tail": "intra",
    "close": "post", "after": "post", "overnight": "post", "weekly": "weekly",
}

# 注意：detect_segment 由 src/data/timeframe.py 提供（原子层与视图层共用同一口径）


def detect_phase(now: Optional[Any] = None) -> str:
    """向后兼容：10 段 → 旧 4 段（pre / intra / post / weekly）。"""
    return _SEG2PHASE[detect_segment(now)]


def resolve_phase(phase: str = "auto", now: Optional[Any] = None) -> str:
    """`auto` → 按当前时间判定；其余必须落在 PHASES 内（旧 4 段接口）。"""
    p = (phase or "auto").strip().lower()
    if p in ("auto", ""):
        return detect_phase(now)
    if p not in PHASES:
        raise ValueError("phase ∈ %s 或 auto" % (PHASES,))
    return p


def resolve_segment(phase: str = "auto", now: Optional[Any] = None) -> str:
    """`auto` → 按当前时间判定 10 段；也可直接传段名或旧 phase（intra→am/post→close）。"""
    p = (phase or "auto").strip().lower()
    if p in ("auto", ""):
        return detect_segment(now)
    if p in SEGMENTS:
        return p
    if p in PHASES:                        # 旧 4 段兼容
        return {"intra": "am", "post": "close"}.get(p, p)
    raise ValueError("phase ∈ %s 或 auto" % (SEGMENTS,))


def segment_prefix(segment: str) -> str:
    """段 → 产物文件名前缀（未知段兜底 review_<seg>）。"""
    return SEGMENT_PREFIX.get(segment, "review_" + str(segment))


def build_segment(segment: str = "auto", date: str = "", **kw: Any) -> Dict[str, Any]:
    """**统一取数入口**：按时段取该时段应有的数据（唯一实现）。

    - `segment="auto"` → detect_segment(now) 自动判定（默认，按键时刻决定）
    - `segment="<段名>"` → 用户选定该段（如 am / close / after）
    两者调用同一个 builder，返回结构一致。
    """
    seg = resolve_segment(segment)
    builders = globals().get("SEGMENT_BUILDERS") or {}
    fn = builders.get(seg) or BUILDERS.get(_SEG2PHASE.get(seg, "post"))
    if fn is None:
        raise ValueError("未知时段：%s（可选 %s）" % (segment, SEGMENTS))
    data = fn(date, **kw)
    data.setdefault("generated_at", _stamp())
    data["segment"] = seg
    data["segment_label"] = SEGMENT_LABEL.get(seg, seg)
    data.setdefault("phase", _SEG2PHASE.get(seg, "post"))
    return data


# ---------------- 时段视图（新增 6 段：竞价×2 / 午间 / 尾盘 / 盘后数据 / 隔夜） ----------------
def _prev_pool_codes(date: str, limit: int = 40):
    """上一交易日涨停股代码（竞价观察对象）——纯库。"""
    try:
        from src.data import query
        hist = [h for h in query.pool_history_list("ths") if h.get("date")]
        ds = sorted({h["date"] for h in hist if h["date"] < (date or "99999999")})
        if not ds:
            return "", []
        prev = ds[-1]
        codes = next((h.get("zt_codes") or [] for h in hist if h["date"] == prev), [])
        return prev, [str(c).zfill(6) for c in list(codes)[:limit]]
    except Exception:  # noqa: BLE001
        return "", []


def _auction_view(date: str, stage: str) -> Dict[str, Any]:
    """竞价视图（stage=live 撮合 / final 定盘）：监测昨日涨停股的竞价溢价。"""
    data: Dict[str, Any] = {"date": date}
    prev, codes = _prev_pool_codes(date)
    data["竞价·观察对象"] = (
        "上一交易日 %s 涨停 %d 只（取前 %d 只做竞价监测）" % (prev or "—", len(codes), len(codes))
        if codes else "（无上一交易日涨停池）")
    try:
        if H.enabled() and codes:
            rows = H.auction_snapshot(codes, stage=stage) or []
            data["竞价·快照"] = [{
                "代码": r.get("code"), "名称": r.get("name"),
                "竞价涨幅%": r.get("change_pct") if r.get("change_pct") is not None else r.get("pct"),
                "竞价金额": r.get("amount") or r.get("money"),
                "未匹配量": r.get("unmatched") or r.get("unmatched_volume"),
            } for r in rows][:40]
        else:
            data["竞价·快照"] = "（未取：官方 Key 未启用或无观察对象）"
    except Exception as e:  # noqa: BLE001
        data["竞价·快照"] = _err(e)
    try:
        data["竞价·基准"] = H.auction_benchmark() if H.enabled() else "（未取：官方 Key 未启用）"
    except Exception as e:  # noqa: BLE001
        data["竞价·基准"] = _err(e)
    if stage == "final":
        try:
            data["竞价·机会筛选"] = H.auction_opportunities(date) if H.enabled() else "（未取）"
        except Exception as e:  # noqa: BLE001
            data["竞价·机会筛选"] = _err(e)
    data["key_info"] = ["竞价看「昨日涨停股溢价」：高开抢筹/低开分歧，决定当日剧本"]
    data["conclusion"] = "（%s竞价：以 9:25 定盘价与昨日涨停股溢价方向为准）" % (
        "撮合" if stage == "live" else "定盘")
    return data


def build_auction_live(date: str = "") -> Dict[str, Any]:
    """09:15–09:25 竞价撮合（stage=live）。"""
    return _auction_view(date, "live")


def build_auction_final(date: str = "") -> Dict[str, Any]:
    """09:25–09:30 竞价定盘（stage=final）+ 官方竞价机会筛选。"""
    return _auction_view(date, "final")


def build_midday(date: str = "") -> Dict[str, Any]:
    """午间：上午定稿（池口径家数）+ 连板梯队 + 亏钱效应，给半日小结。"""
    import datetime as dt

    d = date or dt.datetime.now().strftime("%Y%m%d")
    data: Dict[str, Any] = {"date": d}
    pools = None
    try:
        if H.enabled():
            pools = (H.limit_up_pool(d) or [], H.limit_break_pool(d) or [],
                     H.limit_down_pool(d) or [])
    except Exception:  # noqa: BLE001  取不到让各段自降级
        pools = None
    data["A"] = sec_A_intra(d, pools)
    data["B"] = sec_B(d, cap=15)
    e = sec_E(d, pools=pools)
    if isinstance(e, dict):
        data["E"] = e
    data["午间·小结"] = ("上午已收：重点看「涨停家数 / 封板率」是否较昨日同期抬升；"
                        "13:00 开盘 5 分钟再确认是否延续。")
    data["key_info"] = _intra_key_info(data)
    data["conclusion"] = "（午间：以上午定稿家数为主，下午开盘 5 分钟验证方向）"
    return data


def build_tail(date: str = "") -> Dict[str, Any]:
    """尾盘竞价（仅深市/创业板/科创板/北交所 14:57–15:00；沪市主板无尾盘竞价）。"""
    import datetime as dt

    d = date or dt.datetime.now().strftime("%Y%m%d")
    data: Dict[str, Any] = {"date": d}
    data["尾盘·说明"] = ("尾盘集合竞价仅适用于深市/创业板/科创板/北交所（14:57–15:00，不可撤单）；"
                        "沪市主板此段仍为连续竞价，收盘价 = 最后一笔连续竞价成交。")
    try:
        if H.enabled():
            rows = H.auction_snapshot([], stage="final") or []
            data["尾盘·竞价快照"] = rows[:40] if rows else "（该接口按代码查询；可传观察对象后再取）"
        else:
            data["尾盘·竞价快照"] = "（未取：官方 Key 未启用）"
    except Exception as e:  # noqa: BLE001
        data["尾盘·竞价快照"] = _err(e)
    try:
        if H.enabled():
            up = H.limit_up_pool(d) or []
            br = H.limit_break_pool(d) or []
            data["尾盘·涨停/炸板(实时)"] = "涨停 %d 家 ｜ 炸板 %d 家" % (len(up), len(br))
        else:
            data["尾盘·涨停/炸板(实时)"] = "（未取）"
    except Exception as e:  # noqa: BLE001
        data["尾盘·涨停/炸板(实时)"] = _err(e)
    data["key_info"] = ["尾盘 3 分钟看「抢筹/砸盘」：收盘价与 14:57 价差反映资金意愿"]
    data["conclusion"] = "（尾盘：15:00 收盘定稿后再看涨停/炸板定稿数据）"
    return data


def build_after(date: str = "") -> Dict[str, Any]:
    """盘后数据期：龙虎榜 / 异动解读 / 公告（探测式：未就绪时明确提示）。"""
    import datetime as dt

    d = date or dt.datetime.now().strftime("%Y%m%d")
    data: Dict[str, Any] = {"date": d}
    try:
        from src.data import query
        df = query.dragon_tiger_df(d)
        if df is not None and not df.empty:
            cols = [c for c in ("code", "name", "reason", "net_buy", "amount")
                    if c in df.columns]
            data["盘后·龙虎榜"] = df[cols].head(40).to_dict("records")
        else:
            data["盘后·龙虎榜"] = "（未就绪：龙虎榜通常 17:00–19:00 陆续公示，可稍后重开本页）"
    except Exception as e:  # noqa: BLE001
        data["盘后·龙虎榜"] = _err(e)
    try:
        rows = []
        if H.enabled():
            rows = H.anomaly_analysis_list("LIMIT_UP,SHARP_FALL") or []
            if not rows:
                rows = H.anomaly_analysis_list() or []
            if rows:
                try:
                    from src.data import repo as _repo
                    _repo.save_live("anomaly", rows, d)      # 实时看到就入库（realtime 项）
                except Exception:  # noqa: BLE001
                    pass
        if rows:
            data["盘后·异动解读"] = [{
                "代码": r.get("code"), "名称": r.get("name"),
                "解读": r.get("reason") or r.get("analysis") or r.get("title"),
            } for r in rows][:30]
        else:
            # 该接口只给「当日」异动：非当日就读库里已有的 live 快照
            from src.data import db as _db
            from src.data import store as _st
            d_iso = "%s-%s-%s" % (d[:4], d[4:6], d[6:8]) if len(str(d)) == 8 else d
            df = _st.load_df(_db.get_engine(), "t_anomaly",
                             "trade_date = :d", {"d": d_iso})
            if df is not None and not df.empty:
                cols = [c for c in ("code", "name", "tag_name", "analysis_content")
                        if c in df.columns]
                data["盘后·异动解读(库)"] = df[cols].head(30).to_dict("records")
            else:
                data["盘后·异动解读"] = "（未取：异动接口只提供「当日」数据；可在交易日盘中/盘后再看）"
    except Exception as e:  # noqa: BLE001
        data["盘后·异动解读"] = _err(e)
    data["key_info"] = ["盘后看龙虎榜「机构/游资席位」与公告，判断明日承接力"]
    data["conclusion"] = "（盘后数据期：龙虎榜/公告陆续定稿，缺失项下次启动会自动回补）"
    return data


def build_overnight(date: str = "") -> Dict[str, Any]:
    """隔夜：外盘 / 两融 / 基金净值 / 次日交易日。"""
    import datetime as dt

    d = date or dt.datetime.now().strftime("%Y%m%d")
    data: Dict[str, Any] = {"date": d}
    try:
        from src.data.market_flow import fetch_overseas
        data["隔夜·外盘"] = fetch_overseas()
    except Exception as e:  # noqa: BLE001
        data["隔夜·外盘"] = _err(e)
    try:
        from src.data import db, store
        m = store.load_df(db.get_engine(), "t_margin")
        if m is not None and not m.empty:
            data["隔夜·融资融券(近5条)"] = m.tail(5).to_dict("records")
        else:
            data["隔夜·融资融券(近5条)"] = "（库内暂无：run_backfill / 20:00 后补齐）"
    except Exception as e:  # noqa: BLE001
        data["隔夜·融资融券(近5条)"] = _err(e)
    try:
        from src.data import db, store
        f = store.load_df(db.get_engine(), "t_fund_nav")
        if f is not None and not f.empty:
            cols = [c for c in ("fund_code", "nav_date", "unit_nav", "acc_nav")
                    if c in f.columns]
            data["隔夜·基金净值(近5条)"] = f[cols].tail(5).to_dict("records")
        else:
            data["隔夜·基金净值(近5条)"] = "（库内暂无：净值 20:00 后陆续定稿）"
    except Exception as e:  # noqa: BLE001
        data["隔夜·基金净值(近5条)"] = _err(e)
    try:
        from src.data import query
        hist = [h for h in query.pool_history_list("ths") if h.get("date")]
        nxt = sorted({h["date"] for h in hist if h["date"] > d})
        data["隔夜·下一交易日"] = (nxt[0] if nxt else "（库内无更晚交易日）")
    except Exception as e:  # noqa: BLE001
        data["隔夜·下一交易日"] = _err(e)
    data["key_info"] = ["隔夜要点：美股/大宗与汇率，决定次日开盘情绪与受益板块"]
    data["conclusion"] = "（隔夜：20:00 后基金净值/两融陆续定稿，次日 05:00 前外盘收盘）"
    return data


# 段 → builder（build_segment 唯一入口用；未定义段的兜底见 build_segment）
def build_am(date: str = "", **kw: Any) -> Dict[str, Any]:
    """上午盘中（09:30–11:30）：盘中模板 + 上午标注。"""
    d = build_intra(date)
    d["时段"] = "上午盘中（09:30–11:30）：午后 13:00 可能变盘，注意午间消息"
    return d


def build_pm(date: str = "", **kw: Any) -> Dict[str, Any]:
    """下午盘中（13:00–14:57）：盘中模板 + 下午标注。"""
    d = build_intra(date)
    d["时段"] = "下午盘中（13:00–14:57）：14:57 起深/创/科/北进入尾盘竞价"
    return d


SEGMENT_BUILDERS = {
    "pre": build_pre,
    "auction_live": build_auction_live,
    "auction_final": build_auction_final,
    "am": build_am,
    "midday": build_midday,
    "pm": build_pm,
    "tail": build_tail,
    "close": build_post,
    "after": build_after,
    "overnight": build_overnight,
    "weekly": build_weekly,
}

