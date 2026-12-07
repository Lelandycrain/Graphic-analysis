# -*- coding: utf-8 -*-
"""区间统计的服务层：把「数据层（面板）」与「计算层（纯函数）」拼成一次查询。

给 `app_server` 的 `/api/range` 与 `/api/index_daily` 提供数据。
口径见 `src/factors/range_stats.py` 顶部说明与 `docs/区间统计.md`。
"""
from __future__ import annotations

import functools
from typing import Any, Dict, List, Optional

import pandas as pd

from src.data import range_data as RD
from src.factors import range_stats as RS

DIMS = ("industry", "concept", "region", "stock")
BYS = ("pct", "amount", "amp", "strength", "flow", "days")
_BY_KEY = {"amount": "amount_yi", "days": "n_days"}


def _amp_series(start: str, end: str) -> Dict[str, tuple]:
    """个股区间振幅所需数据 → {code6: (区间最高, 区间最低, 区间首日收盘)}。

    数据来自库 `t_daily_bar`：
      * 优先 `adjust='none'`（最近 10 日前复权缺失时由官方 dump 提供）；
      * 该区间没有 none 数据（更早的历史）→ 退回 `adjust='forward'`。
    板块无日K → 不参与（返回空）。
    """
    from sqlalchemy import text as _sql

    from src.data import db as _db

    s = str(start).replace("-", "")[:8]
    e = str(end).replace("-", "")[:8]
    eng = _db.get_engine()
    for adj in ("none", "forward"):
        try:
            with eng.connect() as c:
                n = c.execute(_sql(
                    "SELECT COUNT(1) FROM t_daily_bar WHERE trade_date BETWEEN :s AND :e "
                    "AND adjust=:a LIMIT 1"), {"s": s, "e": e, "a": adj}).scalar()
                if not n:
                    continue
                rng = c.execute(_sql(
                    "SELECT code, MAX(high), MIN(low) FROM t_daily_bar "
                    "WHERE trade_date BETWEEN :s AND :e AND adjust=:a "
                    "AND high IS NOT NULL GROUP BY code"), {"s": s, "e": e, "a": adj}).fetchall()
                first = c.execute(_sql(
                    "SELECT code, close FROM t_daily_bar WHERE trade_date=:s AND adjust=:a"),
                    {"s": s, "a": adj}).fetchall()
            base = {str(r[0]).zfill(6): float(r[1]) for r in first if r[1] is not None}
            out = {}
            for code, hi, lo in rng:
                c6 = str(code).zfill(6)
                b = base.get(c6)
                if b and hi is not None and lo is not None:
                    out[c6] = (float(hi), float(lo), b)
            if out:
                return out
        except Exception:  # noqa: BLE001
            continue
    return {}


@functools.lru_cache(maxsize=8)
def _members(dim: str) -> Dict[str, set]:
    return RD.memberships(dim)


@functools.lru_cache(maxsize=1)
def _names() -> Dict[str, str]:
    return RD.names()


def _fmt_stock(code: str, row, nm: Dict[str, str], amp: Optional[float] = None) -> Dict[str, Any]:
    pct = row["pct"]
    amt = row["amount"]

    def f(v):
        return None if pd.isna(v) else round(float(v), 2)

    return {"code": code, "name": nm.get(code) or code,
            "pct": f(pct),
            "amount_yi": None if pd.isna(amt) else round(float(amt) / 1e8, 2),
            "n_days": int(row["n_days"]) if not pd.isna(row["n_days"]) else 0,
            "amp": amp,
            "strength": f(row.get("strength")),
            "flow": f(row.get("flow"))}


def query(start: str, end: str, dim: str = "industry", by: str = "pct",
          top: int = 50, progress=None) -> Dict[str, Any]:
    """区间统计主入口。

    start/end : YYYYMMDD 或 YYYY-MM-DD（自动对齐到面板里的交易日）
    dim       : industry / concept / region / stock
    by        : pct（区间涨跌幅）/ amount（区间成交额）
    top       : 返回前 N 条（0 表示全部）
    """
    if dim not in DIMS:
        raise ValueError("dim 必须是 %s" % "/".join(DIMS))
    if by not in BYS:
        raise ValueError("by 必须是 %s" % "/".join(BYS))

    panel = RD.load_panel(progress=progress)
    dates, close, amount = panel["dates"], panel["close"], panel["amount"]
    stats = RS.stock_stats(close, amount, dates, start, end)
    i0, i1 = RS._slice_index(dates, start, end)

    meta: Dict[str, Any] = {
        "start": str(dates[i0].date()), "end": str(dates[i1].date()),
        "n_days": int(i1 - i0 + 1),
        "panel": {"start": str(dates[0].date()), "end": str(dates[-1].date()),
                  "n_codes": panel.get("n_codes"), "n_dates": panel.get("n_dates")},
        "dim": dim, "by": by,
    }

    if dim == "stock":
        nm = _names()
        codes = [c for c in stats.index if c in nm]        # 只保留 A 股（有名称的）
        # 区间振幅：库 t_daily_bar（个股才有；板块无日K → None，不编造）
        amp_pairs = _amp_series(start, end)
        rows = []
        for c in codes:
            a = None
            pr = amp_pairs.get(c)
            if pr:
                hi, lo, base = pr
                if base:
                    a = round((hi - lo) / base * 100, 2)
            rows.append(_fmt_stock(c, stats.loc[c], nm, amp=a))
        items = rows
        meta["universe"] = "A 股（有名称缓存）"
        meta["amp_supported"] = True
    else:
        members = _members(dim)
        agg = RS.aggregate(stats, members)
        items = [{"name": a["name"], "pct": a["pct"],
                  "amount_yi": None if a["amount"] is None else round(a["amount"] / 1e8, 2),
                  "n": a["n"], "n_members": a["n_members"],
                  "amp": None, "strength": a["strength"], "flow": a["flow"]} for a in agg]
        meta["universe"] = "%s 分组 %d 个" % (dim, len(members))
        meta["amp_supported"] = False          # 板块无日K：振幅一律 N/A

    key = _BY_KEY.get(by, by)
    ranked = RS.rank(items, by=key, top=(top or None))
    meta["total"] = len(items)
    meta["returned"] = len(ranked)
    meta["coverage"] = RS.coverage(stats, len(items))
    return {"meta": meta, "items": ranked}


def index_daily(start: Optional[str] = None, end: Optional[str] = None) -> Dict[str, Any]:
    """上证指数日K（给前端画背景）：含 OHLC + 成交额。"""
    df = RD.index_daily(start, end)
    if df.empty:
        return {"code": RD.INDEX_CODE, "name": "上证指数", "items": []}

    def f(v):
        return None if pd.isna(v) else round(float(v), 2)

    items = []
    for _, r in df.iterrows():
        items.append({"date": str(pd.Timestamp(r["date"]).date()),
                      "open": f(r.get("open")), "high": f(r.get("high")),
                      "low": f(r.get("low")), "close": f(r["close"]),
                      "amount_yi": f(r.get("amount_yi"))})
    return {"code": RD.INDEX_CODE, "name": "上证指数", "items": items}


def export_html(start: str, end: str, dim: str = "industry", by: str = "pct",
                dir: str = "desc", top: int = 200) -> tuple:
    """导出一份**静态单文件 HTML**（数据已渲染进表格，离线/微信可看，无外部依赖）。

    返回 (filename, html_bytes)。
    """
    r = query(start, end, dim=dim, by=by, top=top)
    items, meta = r["items"], r["meta"]
    if dir == "asc":
        items = list(reversed(items))
    label = {"industry": "行业", "concept": "概念", "region": "地域", "stock": "个股"}.get(dim, dim)
    byname = {"pct": "区间涨跌幅", "amount": "区间成交额", "amp": "区间振幅",
              "strength": "量价强度", "flow": "资金动能(估算)", "days": "交易日/样本"}.get(by, by)

    def esc(v):
        return (str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace('"', "&quot;"))

    def f_pct(v):
        if v is None:
            return "<span class=m>—</span>"
        c = "up" if v >= 0 else "dn"
        return '<span class="%s">%+.2f%%</span>' % (c, v * 100)

    def f_yi(v):
        return "<span class=m>—</span>" if v is None else "%.2f亿" % v

    def f_num(v, d=1):
        return "<span class=m>—</span>" if v is None else ("%." + str(d) + "f") % v

    rows = []
    for i, x in enumerate(items[:300], 1):
        name = esc(x.get("name")) + (
            '<span class=m> %s</span>' % esc(x.get("code")) if x.get("code") else "")
        amp = ("<span class=m>—</span>" if x.get("amp") is None
               else '<span class="%s">%.2f%%</span>' % ("w" if x["amp"] > 5 else "", x["amp"]))
        days = x.get("n_days") if dim == "stock" else x.get("n_members", x.get("n"))
        rows.append("<tr><td class=m>%d</td><td class=n>%s</td><td>%s</td><td>%s</td>"
                    "<td>%s</td><td>%s</td><td>%s</td><td class=m>%s</td></tr>"
                    % (i, name, f_pct(x.get("pct")), f_yi(x.get("amount_yi")), amp,
                       f_num(x.get("strength")),
                       f_num(x.get("flow"), 1) if x.get("flow") is not None
                       else "<span class=m>—</span>", days if days is not None else "—"))

    ok = [x for x in items if x.get("pct") is not None]
    up = sum(1 for x in ok if x["pct"] > 0)
    dn = sum(1 for x in ok if x["pct"] < 0)
    avg = (sum(x["pct"] for x in ok) / len(ok)) if ok else None
    import datetime as _dt
    gen = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    head = ("区间 <b>%s ~ %s</b>（%s 交易日）｜对象 <b>%d</b>｜上涨 <b class=up>%d</b> / "
            "下跌 <b class=dn>%d</b>｜平均涨跌幅 <b>%s</b>｜排序 <b>%s %s</b>"
            % (esc(meta.get("start")), esc(meta.get("end")), meta.get("n_days"),
               meta.get("total"), up, dn,
               ("%+.2f%%" % (avg * 100)) if avg is not None else "—",
               esc(byname), "↓" if dir != "asc" else "↑"))
    html = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>区间统计 · %(label)s · %(s)s~%(e)s</title><style>
:root{--up:#d92b2b;--dn:#128a5b;--acc:#1f4e79;--line:#e2e8f2}
*{box-sizing:border-box}body{margin:0;padding:18px 14px 40px;background:#f4f6f9;color:#152034;
 font:13.5px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
h1{font-size:17px;margin:0 0 6px;color:#12283f}h1 span{color:#2f6fb0}
.head{background:#fff;border:1px solid var(--line);border-radius:12px;padding:11px 14px;
 font-size:12.5px;color:#5b6675;margin-bottom:10px}
.head b{color:#152034}.up{color:var(--up);font-weight:600}.dn{color:var(--dn);font-weight:600}
table{width:100%%;border-collapse:collapse;background:#fff;border:1px solid var(--line);
 border-radius:10px;overflow:hidden;font-size:12.5px}
th{background:#eef2f7;color:#33445c;text-align:right;padding:8px;position:sticky;top:0}
th:first-child,th:nth-child(2){text-align:left}
td{padding:7px 8px;border-top:1px solid var(--line);text-align:right;white-space:nowrap;
 font-variant-numeric:tabular-nums}
td:first-child,td:nth-child(2){text-align:left}
td.n{font-weight:650}.m{color:#8792a6}.w{color:var(--up);font-weight:600}
.note{background:#fff;border:1px solid var(--line);border-left:3px solid #b8860b;
 border-radius:10px;padding:11px 14px;margin-top:10px;font-size:11.5px;color:#5b6675;line-height:1.9}
.note b{color:#b8860b}.note .ww{color:#b03a3a}
.foot{margin-top:10px;font-size:11px;color:#8792a6}
@media(max-width:760px){td,th{padding:6px}}
</style></head><body>
<h1>📊 <span>区间统计</span> · %(label)s</h1>
<div class="head">%(head)s</div>
<table><thead><tr><th>#</th><th>名称</th><th>区间涨跌幅</th><th>区间成交额</th>
<th>区间振幅</th><th>量价强度</th><th>资金动能(估算)</th><th>交易日/样本</th></tr></thead>
<tbody>%(rows)s</tbody></table>
<div class="note"><b>指标口径：</b>
区间涨跌幅=区间末收盘÷区间前一交易日收盘−1；成交额=区间累加；振幅=(区间最高−区间最低)÷区间首日收盘
<span class="m">（%(label)s无日K → 振幅 N/A）</span>；量价强度=涨跌幅×量能倍数（区间日均额÷区间前60日日均额），
自定义近似；<span class="ww">资金动能=成交额(亿)×涨跌幅，为估算，非真实主力净额</span>。
</div>
<div class="foot">数据来源：本地库 t_daily_bar / 面板缓存｜导出时间 %(gen)s｜仅供研究复盘，不构成投资建议</div>
</body></html>""" % {
        "label": label, "s": esc(meta.get("start")), "e": esc(meta.get("end")),
        "head": head, "rows": "".join(rows) or '<tr><td colspan="8" class=m>该区间没有数据</td></tr>',
        "gen": gen,
    }
    fn = "区间统计_%s_%s_%s.html" % (str(meta.get("start")).replace("-", ""),
                                    str(meta.get("end")).replace("-", ""), label)
    return fn, html.encode("utf-8")


def panel_info() -> Dict[str, Any]:
    return RD.panel_info()
