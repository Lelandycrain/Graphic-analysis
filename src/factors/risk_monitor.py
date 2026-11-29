# -*- coding: utf-8 -*-
"""X7 严重异动 / 重点监控：**官方名单 ∪ 本项目自算**（v7.05）。

为什么取并集：
    同花顺 App / 官方接口的「重点监控」名单**会遗漏**（交易所口径调整、数据延迟、
    只收交易所点名而漏掉价格类触发），而本项目自算的 dev10/dev30 只能覆盖**有日线**的票。
    两边各有盲区 → 必须**并列展示**，谁也不是唯一真相。

口径（官方）：`monitor_type` 1、2 = 严重异动，其余 = 重点监控（见官方文档）。
口径（自算）：`max(dev10/100%, dev30/200%)` ≥ 0.8 判「贴线」，≥1.0 判「越线」。
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

SEVERE_TYPES = (1, 2)
HIT_LEVELS = ("严重异动", "重点监控")


def classify_type(t: Any) -> str:
    """官方 monitor_type → 中文等级。"""
    try:
        return "严重异动" if int(t) in SEVERE_TYPES else "重点监控"
    except Exception:  # noqa: BLE001
        return "重点监控"


def _ymd(ms: Any) -> str:
    """毫秒戳 → 'MM-DD'（展示用；解析失败返回 '-'）。"""
    try:
        import datetime as dt

        return dt.datetime.fromtimestamp(int(ms) / 1000,
                                         tz=dt.timezone(dt.timedelta(hours=8))).strftime("%m-%d")
    except Exception:  # noqa: BLE001
        return "-"


def official(state: str = "current") -> List[Dict[str, Any]]:
    """官方名单（需 API Key；未配置返回空列表，不抛异常）。"""
    try:
        from src.data import hithink as H

        if not H.enabled():
            return []
        rows = H.abnormal_monitor(state)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for x in rows:
        code = str(x.get("ticker") or x.get("thscode") or "").split(".")[0].zfill(6)
        if not code or code == "000000":
            continue
        out.append({
            "code": code,
            "name": x.get("name") or "",
            "level": x.get("monitor_label") or classify_type(x.get("monitor_type")),
            "start": _ymd(x.get("start_date_ms")),
            "end": _ymd(x.get("end_date_ms")),
            "source": "官方",
        })
    return out


def from_review_rows(rows: Iterable[Dict[str, Any]], thr: float = 0.80,
                     up10: float = 100.0, up30: float = 200.0,
                     down10: float = 50.0, down30: float = 70.0) -> List[Dict[str, Any]]:
    """本项目自算名单（**双向**）：rows 需含 dev10/dev30（可选 red.ratio）。

    交易所严重异动是**双向**的：10 日 +100% / **−50%**、30 日 +200% / **−70%**（主板口径；
    创业板/科创板/北交所阈值不同，由调用方传参覆盖）。
    旧实现只看涨，导致「跌出来的严重异动」（如奥精医疗 dev30 −66%）被漏掉。
    """
    out = []
    for r in rows or []:
        d10, d30 = r.get("dev10"), r.get("dev30")
        if d10 is None and d30 is None:
            continue
        up = max([x for x in ((d10 or 0) / up10, (d30 or 0) / up30) if x is not None] or [0.0])
        dn = max([x for x in ((-(d10 or 0)) / down10, (-(d30 or 0)) / down30)] or [0.0])
        ratio = max(up, dn)
        if ratio < thr:
            continue
        dirn = "涨" if up >= dn else "跌"
        out.append({
            "code": str(r.get("code")).zfill(6),
            "name": r.get("name") or "",
            "level": ("%s·越线" % dirn if ratio >= 1.0
                      else ("%s·贴线" % dirn if ratio >= 0.80 else "%s·未贴线" % dirn)),
            "ratio": ratio,
            "dir": dirn,
            "dev10": d10,
            "dev30": d30,
            "source": "自算",
        })
    return out


def merge(off: List[Dict[str, Any]], ours: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按代码合并，标注「双方 / 仅官方 / 仅我们」。"""
    idx: Dict[str, Dict[str, Any]] = {}
    for x in off:
        idx.setdefault(x["code"], {"code": x["code"], "name": x["name"],
                                   "official": None, "ours": None})
        idx[x["code"]]["official"] = x
        if x.get("name"):
            idx[x["code"]]["name"] = x["name"]
    for x in ours:
        idx.setdefault(x["code"], {"code": x["code"], "name": x["name"],
                                   "official": None, "ours": None})
        idx[x["code"]]["ours"] = x
        if x.get("name") and not idx[x["code"]]["name"]:
            idx[x["code"]]["name"] = x["name"]
    out = []
    for v in idx.values():
        v["tag"] = ("双方" if (v["official"] and v["ours"])
                    else ("仅官方" if v["official"] else "仅我们"))
        v["rank"] = 0 if v["tag"] == "双方" else (1 if v["tag"] == "仅官方" else 2)
        out.append(v)
    out.sort(key=lambda v: (v["rank"], -(v["ours"]["ratio"] if v["ours"] else 0)))
    return out


def format_lines(merged: List[Dict[str, Any]], limit: int = 40) -> List[str]:
    """报告用：先汇总计数，再逐只列（官方等级/期间 + 自算偏离占比）。"""
    if not merged:
        return ["  严重异动/重点监控：**两侧都为空**（官方未返回 + 自算无贴线）"]
    n = {k: sum(1 for v in merged if v["tag"] == k) for k in ("双方", "仅官方", "仅我们")}
    L = ["  共 %d 只｜双方都列出 %d｜仅官方 %d｜**仅我们 %d**（官方可能漏）"
         % (len(merged), n["双方"], n["仅官方"], n["仅我们"])]
    for v in merged[:limit]:
        o, u = v["official"], v["ours"]
        o_txt = ("%s(%s~%s)" % (o["level"], o["start"], o["end"])) if o else "—"
        u_txt = ("%s %.1f%%" % (u["level"], 100 * u["ratio"])) if u else "—"
        L.append("     [%s] %s %-6s｜官方 %s｜自算 %s"
                 % (v["tag"], v["code"], v.get("name") or "", o_txt, u_txt))
    if len(merged) > limit:
        L.append("     …另有 %d 只未列" % (len(merged) - limit))
    return L
