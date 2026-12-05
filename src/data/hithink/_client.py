# -*- coding: utf-8 -*-
"""同花顺官方 API —— 基础客户端（常量 / 异常 / get / 代码转换）。

契约（逐条来自官方文档）：
    Base URL : https://fuyao.aicubes.cn
    Auth     : Header X-api-key（环境变量 HITHINK_FINANCE_API_KEY 或 Key 文件）
    成功判断 : HTTP 200 且响应体 code == 0
    限流     : HTTP 429 或 code=4001 → 降并发 + 退避
    代码格式 : thscode 带后缀（600519.SH / 000001.SZ / 830799.BJ / 886042.TI）
错误码：1001 缺参 / 1002 格式错 / 1003 越界 / 1004 参数冲突 /
        2001 未认证 / 2003 无权限 / 3001 标的不存在 / 3002 数据未就绪 /
        3004 类型不支持 / 4001 限流 / 5001~5003 服务端
"""
from __future__ import annotations

import datetime as dt
import os
import time
from typing import Any, Dict, Optional

import requests

BASE = os.environ.get("HITHINK_BASE", "https://fuyao.aicubes.cn")
KEY_ENV = "HITHINK_FINANCE_API_KEY"
UA = {"User-Agent": "Graphic-analysis/1.0"}
TZ = dt.timezone(dt.timedelta(hours=8))

_SH = ("600", "601", "603", "605", "688", "689", "50", "51", "52", "56", "58")
_SZ = ("000", "001", "002", "003", "300", "301", "15", "16", "18")
_BJ = ("43", "82", "83", "87", "88", "89", "92")


class HithinkUnavailable(RuntimeError):
    """未配置 Key（调用方应回退抓取）。"""


class HithinkError(RuntimeError):
    """业务错误（code != 0）。code 为负表示传输层错误。"""

    def __init__(self, code: int, message: str, request_id: str = ""):
        super().__init__("hithink code=%s message=%s request_id=%s" % (code, message, request_id))
        self.code, self.message, self.request_id = code, message, request_id

    @property
    def is_permission(self) -> bool:
        return self.code == 2003

    @property
    def is_rate_limited(self) -> bool:
        return self.code == 4001


def _key_file() -> str:
    cands = []
    envp = (os.environ.get("HITHINK_FINANCE_API_KEY_FILE") or "").strip()
    if envp:
        cands.append(envp)
    cands.append(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))), ".hithink_key"))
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
    """任意日期写法 → 'yyyy-MM-dd'。"""
    s = str(date).replace("-", "")
    return dt.datetime.strptime(s[:8], "%Y%m%d").strftime("%Y-%m-%d")


def get(path: str, params: Optional[Dict[str, Any]] = None,
        timeout: int = 20, retries: int = 2) -> Dict[str, Any]:
    """统一 GET：校验 HTTP 200 + code==0，返回 data。限流按文档退避重试。"""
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
    """最小连通性检查：返回业务码（0 正常 / 2001 未认证 / 2003 无权限）。"""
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
