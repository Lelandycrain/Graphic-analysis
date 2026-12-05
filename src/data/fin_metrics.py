# -*- coding: utf-8 -*-
"""C1 财务 / C2 治理 / C3 估值 / C4 事件 的取数与解析。

数据源（**同花顺优先，缺失处用非东财替代并标注**）：
    C1 财务指标   新浪 vFD_FinancialGuideLine（ROE / 净利增速 / 营收增速 / 负债率 / 毛利率 / EPS）
    C3 估值       腾讯 qt.gtimg.cn（PE-TTM / PB / 总市值 / 流通市值）
    C2/C4 治理事件 同花顺 F10 `equity.html`（解禁时间表）+ `event.html`（股东增减持等大事）

设计：解析函数为纯函数（易于单测）；取数失败返回空，不抛异常。
"""
from __future__ import annotations

import io
import json
import os
import re
import time
from typing import Any, Dict, List, Optional

import requests

UA_SINA = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}
UA_QQ = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"}
UA_THS = {"User-Agent": "Mozilla/5.0", "Referer": "https://basic.10jqka.com.cn/"}
CACHE = os.path.join("data", "cache", "fin_metrics.json")
PARSE_VERSION = 2          # 解析口径版本：改动解析逻辑时 +1，强制重抓

FIN_KEYS = {
    "净资产收益率": "roe", "加权净资产收益率": "roe_w",
    "净利润增长率": "profit_yoy", "营业收入增长率": "revenue_yoy",
    "资产负债率": "debt_ratio", "销售毛利率": "gross_margin",
    "摊薄每股收益": "eps", "每股净资产_调整前": "bps",
}


def _cells(row: str) -> List[str]:
    return [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip()
            for c in re.findall(r"<td[^>]*>(.*?)</td>", row or "", re.S)]


def _first_num(vals: List[str]) -> Optional[float]:
    for v in vals:
        v = (v or "").replace(",", "").strip()
        if v in ("", "--", "-"):
            continue
        try:
            return float(v)
        except Exception:  # noqa: BLE001
            continue
    return None


def parse_sina_fin(html: str) -> Dict[str, Any]:
    """新浪财务指标页 → {roe, profit_yoy, revenue_yoy, debt_ratio, gross_margin, eps, bps, period}。

    period：表头里出现的**最近报告期**（形如 2025-09-30，取最大值），不是上市日期。
    """
    out: Dict[str, Any] = {}
    dates = re.findall(r"(20\d{2}-\d{2}-\d{2})", html or "")
    periods = [d for d in dates if d[5:7] in ("03", "06", "09", "12") and d[8:] in ("30", "31")]
    out["period"] = max(periods) if periods else ""
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html or "", re.S):
        cs = _cells(row)
        if not cs:
            continue
        for k, key in FIN_KEYS.items():
            if k in cs[0] and key not in out:
                out[key] = _first_num(cs[1:])
    return out


def parse_tencent_quotes(text: str) -> Dict[str, Dict[str, Any]]:
    """腾讯行情 → {code: {name, close, pe_ttm, pb, mktcap_yi, circ_yi}}（市值单位：亿元）。"""
    out: Dict[str, Dict[str, Any]] = {}
    for line in (text or "").split(";"):
        if "~" not in line:
            continue
        f = line.split("~")

        def g(i):
            return f[i] if len(f) > i else ""

        code = g(2).strip()
        if not re.fullmatch(r"\d{6}", code):
            continue
        try:
            out[code] = {
                "name": g(1), "close": float(g(3) or 0),
                "pe_ttm": float(g(39)) if g(39) not in ("", "-") else None,
                "pb": float(g(46)) if g(46) not in ("", "-") else None,
                "mktcap_yi": float(g(45)) if g(45) not in ("", "-") else None,
                "circ_yi": float(g(44)) if g(44) not in ("", "-") else None,
            }
        except Exception:  # noqa: BLE001
            continue
    return out


def parse_ths_unlock(html: str) -> List[Dict[str, Any]]:
    """同花顺 F10 `equity.html` → 解禁时间表 [{date, shares_wan}]（按日期升序）。"""
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html or "", re.S):
        cs = _cells(row)
        if len(cs) < 2:
            continue
        m = re.fullmatch(r"(20\d{2}-\d{2}-\d{2})", cs[0])
        if not m:
            continue
        amt = None
        for c in cs[1:]:
            mm = re.match(r"^([\d.]+)(万|亿)?$", c.replace(",", ""))
            if mm:
                amt = float(mm.group(1)) * (1e4 if mm.group(2) == "亿" else 1)
                break
        out.append({"date": m.group(1), "shares_wan": amt})
    out.sort(key=lambda x: x["date"])
    return out


def parse_ths_events(html: str, limit: int = 30) -> List[Dict[str, str]]:
    """同花顺 F10 `event.html` → [{date, text}]（近 limit 条，默认 30）。"""
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html or "", re.S):
        cs = _cells(row)
        if not cs:
            continue
        m = re.search(r"(20\d{2}-\d{2}-\d{2})", cs[0])
        if not m:
            continue
        text = " ".join(cs[1:])[:60]
        text = (text.replace("&gt;", ">").replace("&lt;", "<").replace("&amp;", "&")
                .replace("更多>>", "").replace("详情>>", "").strip())
        if text:
            out.append({"date": m.group(1), "text": text})
        if len(out) >= limit:
            break
    return out


def _sym(code: str) -> str:
    c = str(code).zfill(6)
    return ("sh" if c[0] == "6" else "bj" if c[:2] in ("43", "83", "87", "92") else "sz") + c


def fetch_sina_fin(code: str, year: int) -> Dict[str, Any]:
    u = ("https://money.finance.sina.com.cn/corp/go.php/vFD_FinancialGuideLine/"
         "stockid/%s/ctrl/%d/displaytype/4.phtml" % (str(code).zfill(6), year))
    try:
        r = requests.get(u, headers=UA_SINA, timeout=12)
        r.encoding = "gbk"
        return parse_sina_fin(r.text)
    except Exception:  # noqa: BLE001
        return {}


def fetch_ths_fin(code: str, year: int) -> Dict[str, Any]:
    """同花顺 F10 财务 JSON（**首选**）→ 与 parse_sina_fin 同键。

    接口：https://basic.10jqka.com.cn/api/stock/finance/{code}_main.json
    结构：{"flashData": "<JSON 字符串>", ...}；解出后：
        title = ["科目\\时间", ["净利润","元",…], ["净利润同比增长率","",…], …]
        report = [ [日期...], [净利润序列...], [同比序列...], … ]   # 与 title[1:] 一一对应
    取**最近一期**（report[0][0]）。
    """
    u = "https://basic.10jqka.com.cn/api/stock/finance/%s_main.json" % str(code).zfill(6)
    try:
        r = requests.get(u, headers=UA_THS, timeout=12)
        js = r.json() or {}
        raw = js.get("flashData")
        obj = json.loads(raw) if isinstance(raw, str) else (raw or {})
        title = obj.get("title") or []
        rep = obj.get("report") or []
        if not title or not rep:
            return {}
        dates = rep[0] if isinstance(rep[0], list) else []
        period = str(dates[0]) if dates else ""
        m: Dict[str, Any] = {}
        for i, t in enumerate(title[1:], start=1):
            name = (t[0] if isinstance(t, list) and t else str(t)).strip()
            if i >= len(rep) or not isinstance(rep[i], list) or not rep[i]:
                continue
            v = rep[i][0]
            try:
                m[name] = float(str(v).replace(",", "").replace("%", ""))
            except Exception:  # noqa: BLE001
                continue
        out: Dict[str, Any] = {"period": period}
        for k, key in (("净资产收益率", "roe"), ("加权净资产收益率", "roe_w"),
                       ("净利润同比增长率", "profit_yoy"), ("净利润增长率", "profit_yoy"),
                       ("营业总收入同比增长率", "revenue_yoy"), ("营业收入增长率", "revenue_yoy"),
                       ("资产负债率", "debt_ratio"), ("销售毛利率", "gross_margin"),
                       ("基本每股收益", "eps"), ("摊薄每股收益", "eps")):
            if k in m and key not in out:
                out[key] = m[k]
        return out
    except Exception:  # noqa: BLE001
        return {}


def fetch_tencent(codes: List[str], batch: int = 40) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for i in range(0, len(codes), batch):
        q = ",".join(_sym(c) for c in codes[i: i + batch])
        try:
            r = requests.get("https://qt.gtimg.cn/q=" + q, headers=UA_QQ, timeout=10)
            r.encoding = "gbk"
            out.update(parse_tencent_quotes(r.text))
        except Exception:  # noqa: BLE001
            continue
        time.sleep(0.2)
    return out


def fetch_ths_page(code: str, page: str) -> str:
    try:
        r = requests.get("https://basic.10jqka.com.cn/%s/%s.html" % (str(code).zfill(6), page),
                         headers=UA_THS, timeout=12)
        r.encoding = "gbk"
        return r.text
    except Exception:  # noqa: BLE001
        return ""


def load_cache() -> Dict[str, Any]:
    # 库优先（t_financial_indicator），库空回退 fin_metrics.json
    try:
        from src.data import query as _q
        d = _q.fin_metrics_dict()
        if d:
            return d
    except Exception:  # noqa: BLE001
        pass
    try:
        return json.load(io.open(CACHE, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


PE_HIST = os.path.join("data", "cache", "pe_history.csv")


def append_pe_snapshot(date: str, val: Dict[str, Dict[str, Any]],
                       path: str = PE_HIST) -> Dict[str, Any]:
    """把当日 PE/PB 快照落盘（**每日一行，用于日后算 I3 估值分位**）。

    返回当日全样本统计（样本数、PE 中位、PB 中位）；同日重复运行会**覆盖**该日行。
    """
    rows = []
    for code, v in (val or {}).items():
        if not isinstance(v, dict):
            continue
        pe, pb = v.get("pe_ttm"), v.get("pb")
        if pe is None and pb is None:
            continue
        rows.append((code, pe, pb))
    if not rows:
        return {}
    import statistics

    pes = sorted(pe for _, pe, _ in rows if pe is not None and pe > 0)
    pbs = sorted(pb for _, _, pb in rows if pb is not None)
    stat = {"n": len(rows), "pe_median": statistics.median(pes) if pes else None,
            "pb_median": statistics.median(pbs) if pbs else None,
            "pe_pos": len(pes)}
    # 库优先：写 t_valuation_snapshot（trade_date, code）；DB 不可用才回退 CSV
    try:
        if _upsert_val_db(date, rows):
            return stat
    except Exception:  # noqa: BLE001
        pass
    header = "date,code,pe_ttm,pb\n"
    lines = ["%s,%s,%s,%s" % (date, c, "" if pe is None else pe,
                              "" if pb is None else pb) for c, pe, pb in rows]
    # 读旧文件，剔除同日
    old = []
    try:
        txt = io.open(path, encoding="utf-8").read().splitlines()
        if txt and txt[0].startswith("date,"):
            old = [ln for ln in txt[1:] if ln and not ln.startswith(date + ",")]
    except Exception:  # noqa: BLE001
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    io.open(path, "w", encoding="utf-8").write(
        header + "\n".join(sorted(old) + lines) + "\n")
    return stat


def _upsert_val_db(date: str, rows) -> int:
    """(date, code, pe, pb) → t_valuation_snapshot（唯一键 trade_date+code）。"""
    import pandas as pd

    from src.data import db as _db
    from src.data import store as _store

    d = str(date or "").replace("-", "")
    if len(d) == 8:
        d = "%s-%s-%s" % (d[:4], d[4:6], d[6:8])
    recs = [{"trade_date": d, "code": str(c).zfill(6),
             "pe_ttm": pe, "pb_mrq": pb, "source": "ths"} for c, pe, pb in rows]
    return int(_store.upsert_df(_db.get_engine(), "t_valuation_snapshot",
                                pd.DataFrame(recs), ("trade_date", "code")) or 0)


def pe_percentile(value: float, date: str, path: str = PE_HIST,
                  lookback: int = 60) -> Optional[Dict[str, Any]]:
    """当日全样本 PE 中位在**历史各日 PE 中位**中的分位（0~100）。

    历史不足 5 个交易日 → 返回 None（不假装有分位）。
    """
    try:
        import pandas as pd

        from src.data import query as _q
        df = _q.pe_history_df()
        if df is None or df.empty:
            df = pd.read_csv(path, dtype={"date": str})
    except Exception:  # noqa: BLE001
        return None
    if df.empty or "pe_ttm" not in df:
        return None
    df = df[df["pe_ttm"].notna() & (df["pe_ttm"] > 0)]
    if df.empty:
        return None
    med = df.groupby("date")["pe_ttm"].median().sort_index()
    hist = med[med.index < date].tail(lookback)
    if len(hist) < 5:
        return None
    pct = (hist < value).sum() / len(hist) * 100
    return {"pct": round(float(pct), 1), "days": int(len(hist)),
            "median_now": float(value), "median_min": float(hist.min()),
            "median_max": float(hist.max())}


def save_cache(data: Dict[str, Any]) -> None:
    """写入**数据库** `t_financial_indicator`（库优先；DB 不可用时才回退旧 JSON）。"""
    try:
        n = _upsert_fin_db(data)
        if n >= 0:
            return
    except Exception:  # noqa: BLE001
        pass
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    io.open(CACHE, "w", encoding="utf-8").write(json.dumps(data, ensure_ascii=False))


def _upsert_fin_db(data: Dict[str, Any]) -> int:
    """{code:{fin:{period,指标:值}}} → t_financial_indicator（ability='fin'）。"""
    import pandas as pd

    from src.data import db as _db
    from src.data import store as _store

    rows = []
    for code, rec in (data or {}).items():
        fin = (rec or {}).get("fin") or {}
        period = str(fin.get("period") or "")
        for k, v in fin.items():
            if k == "period" or v is None:
                continue
            try:
                num = float(v)
            except (TypeError, ValueError):
                num = None
            rows.append({"code": str(code).zfill(6), "report": period, "ability": "fin",
                         "indicator": str(k), "value_num": num,
                         "value_str": str(v)[:64], "source": "ths"})
    if not rows:
        return 0
    return int(_store.upsert_df(_db.get_engine(), "t_financial_indicator",
                                pd.DataFrame(rows),
                                ("code", "report", "ability", "indicator")) or 0)
