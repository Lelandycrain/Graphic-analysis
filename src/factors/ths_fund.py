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
FUND_URL = {"concept": BASE + "/funds/gnzjl/", "industry": BASE + "/funds/hyzjl/"}
LONGHU_URL = BASE + "/market/longhu/"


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
                    order: str = "desc", field: str = "je") -> List[Dict[str, Any]]:
    """取概念/行业资金流（**服务端渲染，免登录**）。

    ⚠️ 排序很重要：默认页 `/funds/gnzjl/` 是**按涨跌幅**排的，
    要「净额最大/最小」必须用 `field/je/order/{desc|asc}/page/N/`
        desc → 净流入最大（实测首行 高股息精选 +48.06亿）
        asc  → 净流出最大（实测首行 融资融券 −401.02亿）
    """
    rows: List[Dict[str, Any]] = []
    for p in range(1, max(1, pages) + 1):
        u = "%s/field/%s/order/%s/page/%d/" % (FUND_URL[kind].rstrip("/"), field, order, p)
        try:
            r = requests.get(u, headers=UA, timeout=10)
            r.encoding = "gbk"
            part = parse_fund_table(r.text)
        except Exception:  # noqa: BLE001
            break
        if not part:
            break
        rows += part
    return rows


def fetch_longhu() -> List[Dict[str, Any]]:
    try:
        r = requests.get(LONGHU_URL, headers=UA, timeout=15)
        r.encoding = "gbk"
        return parse_longhu(r.text)
    except Exception:  # noqa: BLE001
        return []
