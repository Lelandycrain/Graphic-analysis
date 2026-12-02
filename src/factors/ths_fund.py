# -*- coding: utf-8 -*-
"""同花顺资金面数据（**无需登录**，服务端渲染表格）：
    概念资金流 data.10jqka.com.cn/funds/gnzjl/
    行业资金流 data.10jqka.com.cn/funds/hyzjl/
    龙虎榜     data.10jqka.com.cn/market/longhu/

设计：纯函数解析（便于单测）+ 取数函数（失败返回空，不抛）。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

import requests

UA = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
      "Referer": "https://data.10jqka.com.cn/"}
BASE = "https://data.10jqka.com.cn"
FUND_URL = {"concept": BASE + "/funds/gnzjl/", "industry": BASE + "/funds/hyzjl/",
            "stock": BASE + "/funds/ggzjl/"}
LONGHU_URL = BASE + "/market/longhu/"
PERIODS = (0, 3, 5, 10, 20)   # 0=即时，其余为「N 日」档（URL：/board/N/）


def _txt(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def _num(s: str, *, money: bool = False):
    """'8.89亿' / '-7300.48万' / '9.54%' → float（money=True 时统一换算为**亿元**）。"""
    s = (_txt(s) or "").replace(",", "").replace("%", "")
    if not s or s in ("-", "--"):
        return None
    unit = 1.0
    if money:
        if s.endswith("亿"):
            s, unit = s[:-1], 1.0
        elif s.endswith("万"):
            s, unit = s[:-1], 1e-4
        else:
            unit = 1e-8          # 元 → 亿
    try:
        return float(s) * unit
    except Exception:  # noqa: BLE001
        return None


def _yi(s: str):
    """资金流表金额（**表内单位就是亿元**，可能带"亿/万"后缀）→ 亿元 float。"""
    t = (_txt(s) or "").replace(",", "")
    if not t or t in ("-", "--"):
        return None
    if t.endswith("亿"):
        return _num(t[:-1])
    if t.endswith("万"):
        v = _num(t[:-1])
        return None if v is None else v * 1e-4
    return _num(t)


def parse_fund_table(html: str) -> List[Dict[str, Any]]:
    """概念/行业资金流表 → [{name,index,pct,inflow,outflow,net,n_company,leader,leader_pct}]。

    列：序号｜行业(概念)｜行业指数｜涨跌幅｜流入资金(亿)｜流出资金(亿)｜净额(亿)｜公司家数｜领涨股｜涨跌幅｜当前价
    """
    out: List[Dict[str, Any]] = []
    for block in re.findall(r"<table[^>]*>(.*?)</table>", html or "", re.S):
        if "净额" not in block:
            continue
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", block, re.S):
            cells = [_txt(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            if len(cells) < 8 or not cells[0].isdigit():
                continue
            out.append({
                "name": cells[1], "index": _num(cells[2]), "pct": _num(cells[3]),
                "inflow": _yi(cells[4]), "outflow": _yi(cells[5]), "net": _yi(cells[6]),
                "n_company": int(_num(cells[7]) or 0),
                "leader": cells[8] if len(cells) > 8 else "",
                "leader_pct": _num(cells[9]) if len(cells) > 9 else None,
            })
    return out


def parse_longhu(html: str) -> List[Dict[str, Any]]:
    """龙虎榜明细 → [{code,name,price,pct,amount,net_buy}]，金额统一**亿元**。

    列：序号(空)｜代码｜名称｜现价｜涨跌幅｜成交金额｜净买入额
    """
    out, seen = [], set()
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html or "", re.S):
        cells = [_txt(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < 7:
            continue
        code = next((c for c in cells if re.fullmatch(r"\d{6}", c)), "")
        if not code or code in seen:
            continue
        idx = cells.index(code)
        rest = cells[idx + 1:]
        name = next((c for c in rest if c and not re.fullmatch(r"[\d.%\-]+", c)), "")
        vals = [c for c in rest if c != name]
        price = _num(vals[0]) if vals else None
        pct = next((_num(c) for c in vals if c.endswith("%")), None)
        money = [_num(c, money=True) for c in vals if c.endswith(("亿", "万"))]
        seen.add(code)
        out.append({"code": code, "name": name, "price": price, "pct": pct,
                    "amount": money[0] if money else None,
                    "net_buy": money[1] if len(money) > 1 else None})
    out.sort(key=lambda x: -(x["net_buy"] or 0))
    return out


def fetch_fund_flow(kind: str = "concept", pages: int = 1,
                    order: str = "desc", field: str = "je",
                    period: int = 0) -> List[Dict[str, Any]]:
    """取 **个股 / 概念 / 行业** 资金流（服务端渲染，免登录）。

    kind   : `stock`（个股）/ `concept`（概念）/ `industry`（行业）
    period : `0`=即时；`3/5/10/20`=N 日档（URL `/board/N/`，**只有净额与连续换手率**）
    order  : `desc` 净流入最大 / `asc` 净流出最大
    field  : 排序字段，默认 `je`（净额）

    ⚠️ 排序很重要：默认页是**按涨跌幅**排的，要「净额最大/最小」必须带 `field/je/order/...`。
    实测 2026-12-02：`/funds/ggzjl/` = 11 列（含换手率/成交额/大单流入）；
    `/funds/ggzjl/board/3/` = 7 列（阶段涨跌幅/连续换手率/资金流入净额）。
    """
    if kind not in FUND_URL:
        raise ValueError("kind ∈ %s" % tuple(FUND_URL))
    rows: List[Dict[str, Any]] = []
    for p in range(1, max(1, pages) + 1):
        u = fund_url(kind, period, field, order, p)
        try:
            r = requests.get(u, headers=UA, timeout=10)
            r.encoding = "gbk"
            if int(period) > 0:
                part = parse_period_fund(r.text)
            elif kind == "stock":
                part = parse_stock_fund(r.text)
            else:
                part = parse_fund_table(r.text)
        except Exception:  # noqa: BLE001
            break
        if not part:
            break
        rows += part
    return rows


def _clean(s: str) -> str:
    """去掉 HTML 注释残渣（同花顺单元格里偶有 `--> <!--`）。"""
    return re.sub(r"<!--.*?-->", "", s or "")


def _first_table(html: str):
    """返回 (header, rows)；取第一张有表头且有数据的表。"""
    for block in re.findall(r"<table[^>]*>(.*?)</table>", html or "", re.S):
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", block, re.S)
        if not rows:
            continue
        header = [_txt(_clean(c)) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", rows[0], re.S)]
        data = [[_txt(_clean(c)) for c in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
                for r in rows[1:]]
        data = [d for d in data if any(d)]
        if header and data:
            return header, data
    return [], []


def _col(header: List[str], *names: str):
    """按列名（包含匹配）找列号；找不到返回 None。"""
    for n in names:
        for i, h in enumerate(header):
            if n in h:
                return i
    return None


def _cell(row: List[str], i) -> str:
    return row[i] if (i is not None and 0 <= i < len(row)) else ""


def parse_stock_fund(html: str) -> List[Dict[str, Any]]:
    """个股资金流（即时）表 → [{code,name,price,pct,turnover,inflow,outflow,net,amount}]。

    表头实测：序号｜股票代码｜股票简称｜最新价｜涨跌幅｜换手率｜流入资金(元)｜
              流出资金(元)｜净额(元)｜成交额(元)｜大单流入(元)
    单位：金额统一**亿元**；`pct`/`turnover` 为**百分数原值**（20.03 表示 20.03%）。
    """
    header, rows = _first_table(html)
    if not header:
        return []
    i_code, i_name = _col(header, "股票代码", "代码"), _col(header, "股票简称", "名称")
    i_price, i_pct, i_turn = _col(header, "最新价"), _col(header, "涨跌幅"), _col(header, "换手率")
    i_in, i_out = _col(header, "流入资金"), _col(header, "流出资金")
    i_net, i_amt = _col(header, "净额"), _col(header, "成交额")
    out: List[Dict[str, Any]] = []
    for r in rows:
        code = _cell(r, i_code)
        if not re.fullmatch(r"\d{6}", code or ""):
            continue
        out.append({"code": code, "name": _cell(r, i_name),
                    "price": _num(_cell(r, i_price)), "pct": _num(_cell(r, i_pct)),
                    "turnover": _num(_cell(r, i_turn)),
                    "inflow": _yi(_cell(r, i_in)), "outflow": _yi(_cell(r, i_out)),
                    "net": _yi(_cell(r, i_net)), "amount": _yi(_cell(r, i_amt))})
    return out


def parse_period_fund(html: str) -> List[Dict[str, Any]]:
    """N 日档（/board/N/）资金流表 → [{code,name,price,pct,cum_turnover,net}]。

    两种表头（实测 2026-12-02）：
      · 个股：序号｜股票代码｜股票简称｜最新价｜阶段涨跌幅｜连续换手率｜资金流入净额(元)
      · 板块：序号｜行业(概念)｜公司家数｜行业指数｜阶段涨跌幅｜流入资金(亿)｜流出资金(亿)｜净额(亿)
        —— **没有代码列、没有连续换手率**，按「名称」识别行。
    """
    header, rows = _first_table(html)
    if not header:
        return []
    i_code = _col(header, "股票代码", "代码")
    i_name = _col(header, "股票简称", "行业", "概念", "板块", "名称")
    i_price = _col(header, "最新价", "行业指数")
    i_pct = _col(header, "阶段涨跌幅", "涨跌幅")
    i_turn = _col(header, "连续换手率", "换手率")
    i_net = _col(header, "资金流入净额", "净额")
    out: List[Dict[str, Any]] = []
    for r in rows:
        code = _cell(r, i_code)
        name = _cell(r, i_name)
        if i_code is not None:
            if not re.fullmatch(r"\d{6}", code or ""):
                continue
        elif not name:
            continue
        out.append({"code": code, "name": name,
                    "price": _num(_cell(r, i_price)), "pct": _num(_cell(r, i_pct)),
                    "cum_turnover": _num(_cell(r, i_turn)),
                    "net": _yi(_cell(r, i_net))})
    return out


def fund_url(kind: str, period: int = 0, field: str = "je", order: str = "desc",
             page: int = 1) -> str:
    """资金流 URL：即时走 `field/je/order/...`，N 日档走 `board/N/`。"""
    base = FUND_URL[kind].rstrip("/")
    if int(period) > 0:
        return "%s/board/%d/field/%s/order/%s/page/%d/" % (base, int(period), field, order, page)
    return "%s/field/%s/order/%s/page/%d/" % (base, field, order, page)


def fetch_longhu() -> List[Dict[str, Any]]:
    try:
        r = requests.get(LONGHU_URL, headers=UA, timeout=15)
        r.encoding = "gbk"
        return parse_longhu(r.text)
    except Exception:  # noqa: BLE001
        return []
