# -*- coding: utf-8 -*-
"""产业链知识资产 → 当日标注（涨停 / 炸板 / 跌停 / 普通）。

设计（P1）：
    · 产业链是**人工维护的配置文件**（`config/chains/*.json`），不是代码；
    · 标注按**证券代码**交叉（不用名称：重名/更名/ST 前后缀会错配）；
    · 数据一律**库优先**（query），库缺才现场取；不编造。
"""
from __future__ import annotations

import datetime as dt
import json
import os
from typing import Any, Dict, List, Optional

CHAINS_DIR = os.path.join("config", "chains")


def list_chains() -> List[str]:
    if not os.path.isdir(CHAINS_DIR):
        return []
    return sorted(f[:-5] for f in os.listdir(CHAINS_DIR) if f.endswith(".json"))


def load_chain(key: str) -> Dict[str, Any]:
    with open(os.path.join(CHAINS_DIR, "%s.json" % key), encoding="utf-8") as f:
        data = json.load(f)
    cfg = data.get(key) or {}
    cfg.setdefault("key", key)
    return cfg


def _code6(code: str) -> str:
    return str(code).split(".")[0].zfill(6)


def _norm(code: str) -> str:
    c = str(code).strip().upper()
    if "." in c:
        return c
    if c.startswith(("6", "9")):
        return c + ".SH"
    if c.startswith(("4", "8")):
        return c + ".BJ"
    return c + ".SZ"


def _is_today(date: str) -> bool:
    return str(date).replace("-", "") == dt.date.today().strftime("%Y%m%d")


def _with_timeout(fn, seconds: float = 8.0, default=None):
    """给可能挂住的网络调用加超时（报告不能被单个请求拖死）。"""
    import threading

    box = {}

    def _run():
        try:
            box["v"] = fn()
        except Exception:  # noqa: BLE001
            box["v"] = default

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(seconds)
    return box.get("v", default)


def _pool_maps(date: str):
    """涨停/炸板/跌停池 → {code6: row}（库优先；库空且为当日才取官方）。"""
    from src.data import query as Q

    def _map(df):
        out = {}
        try:
            for r in (df.to_dict("records") if df is not None and len(df) else []):
                out[_code6(r.get("code"))] = r
        except Exception:  # noqa: BLE001
            pass
        return out

    up, br, dn = (_map(Q.limit_up_pool_df(date)), _map(Q.limit_break_pool_df(date)),
                  _map(Q.limit_down_pool_df(date)))
    if not (up or br or dn) and _is_today(date):
        from src.data import hithink as H
        if H.enabled():
            up = {_code6(r.get("thscode")): r for r in (H.limit_up_pool(date) or [])}
            br = {_code6(r.get("thscode")): r for r in (H.limit_break_pool(date) or [])}
            dn = {_code6(r.get("thscode")): r for r in (H.limit_down_pool(date) or [])}
    return up, br, dn


def _pct_map(codes: List[str], date: str) -> Dict[str, Optional[float]]:
    """当日涨跌幅（%）：**只读库** t_daily_bar（不触发补数），当天缺则实时快照兜底。"""
    from sqlalchemy import text as _sql

    from src.data import db as _db
    from src.data import query as Q

    out: Dict[str, Optional[float]] = {}
    d = str(date).replace("-", "")[:8]
    try:
        prev = str(Q.prev_trade_date(d)).replace("-", "")[:8]
    except Exception:  # noqa: BLE001
        prev = ""
    if not prev:
        return out
    c6s = [_code6(c) for c in codes]
    if not c6s:
        return out
    marks = ",".join("'%s'" % c for c in c6s)
    sql = ("SELECT code, close, adjust FROM t_daily_bar WHERE trade_date=:d "
           "AND code IN (%s)" % marks)
    try:
        with _db.get_engine().connect() as c:
            cur = {str(r[0]).zfill(6): float(r[1]) for r in
                   c.execute(_sql(sql), {"d": d}).fetchall() if r[1] is not None}
            pre = {str(r[0]).zfill(6): float(r[1]) for r in
                   c.execute(_sql(sql), {"d": prev}).fetchall() if r[1] is not None}
        for k, v in cur.items():
            if pre.get(k):
                out[k] = round((v / pre[k] - 1) * 100, 2)
    except Exception:  # noqa: BLE001
        pass

    missing = [_norm(c) for c in codes if _code6(c) not in out]
    if missing and _is_today(date):
        from src.data import hithink as H
        if H.enabled():
            try:
                snap = _with_timeout(lambda: H.snapshot(missing), 8.0, {}) or {}
                for c, r in snap.items():
                    try:
                        p = (r or {}).get("price_change_ratio_pct")
                        if p is None:
                            p = (r or {}).get("pct")
                        if p is not None:
                            out[_code6(c)] = round(float(p), 2)
                    except Exception:  # noqa: BLE001
                        continue
            except Exception:  # noqa: BLE001
                pass
    return out


def chain_snapshot(key: str, date: str) -> Dict[str, Any]:
    """按产业链配置 + 当日行情/池子，输出分层标注（供报告 / 落库）。"""
    cfg = load_chain(key)
    layers = cfg.get("layers") or []
    codes = [s["code"] for L in layers for nd in (L.get("nodes") or [])
             for s in (nd.get("stocks") or [])]
    up, br, dn = _pool_maps(date)
    pct = _pct_map(codes, date)

    layers_out: List[Dict[str, Any]] = []
    stat_rows: List[Dict[str, Any]] = []
    n_up = n_br = n_dn = 0
    pcts: List[float] = []

    for L in layers:
        l = {"layer": L.get("layer", ""), "desc": L.get("desc", ""), "nodes": []}
        for nd in (L.get("nodes") or []):
            seg = {"seg": nd.get("seg", ""), "stocks": []}
            for s in (nd.get("stocks") or []):
                c6 = _code6(s["code"])
                p = pct.get(c6)
                if p is not None:
                    pcts.append(p)
                row = {"name": s.get("name", ""), "code": s["code"],
                       "role": s.get("role", ""), "pct": p, "status": "—"}
                if c6 in up:
                    x = up[c6]
                    n_up += 1
                    boards = x.get("continue_day_cnt") or 1
                    row.update(status="涨停", boards=boards, boards_text="%s板" % boards,
                               seal_yi=round(float(x.get("seal_money") or 0) / 1e8, 2),
                               reason=x.get("limit_up_reason") or "",
                               time=str(x.get("limit_up_time") or ""))
                elif c6 in br:
                    x = br[c6]
                    n_br += 1
                    row.update(status="炸板", open_times=x.get("open_times"),
                               reason=x.get("limit_up_reason") or "")
                elif c6 in dn:
                    n_dn += 1
                    row.update(status="跌停")
                seg["stocks"].append(row)
                stat_rows.append({
                    "trade_date": str(date).replace("-", ""), "chain": key,
                    "layer": l["layer"], "seg": nd.get("seg", ""),
                    "code": c6, "name": row["name"], "status": row["status"],
                    "pct": p, "boards": row.get("boards"),
                    "seal_money": (float(row["seal_yi"]) * 1e8) if row.get("seal_yi") else None})
            l["nodes"].append(seg)
        layers_out.append(l)

    avg = round(sum(pcts) / len(pcts), 2) if pcts else None
    return {"key": key, "name": cfg.get("name") or key, "desc": cfg.get("desc") or "",
            "date": str(date), "layers": layers_out,
            "summary": {"total": len(codes), "limit": n_up, "break": n_br,
                        "down": n_dn, "avg_pct": avg, "with_pct": len(pcts)},
            "rows": stat_rows}


def snapshot_rows(key: str, date: str) -> List[Dict[str, Any]]:
    """落库用：扁平行（t_chain_daily）。"""
    return chain_snapshot(key, date)["rows"]


# ================= 主线匹配（只展示与当日主线相关的链） =================
def mainline_terms(date: str, top_sectors: int = 20, top_words: int = 20) -> List[str]:
    """当日「主线词」：板块涨幅前列名 + 涨停原因高频词（**只读库**，不触发补数/联网）。"""
    from sqlalchemy import text as _sql

    from src.data import db as _db

    d = str(date).replace("-", "")[:8]
    terms: List[str] = []
    try:
        with _db.get_engine().connect() as c:
            rows = c.execute(_sql(
                "SELECT name FROM t_sector_rank_daily WHERE trade_date=:d "
                "AND pct IS NOT NULL AND tag IN ('industry','cn_concept') "
                "AND name NOT LIKE '%昨日%' "
                "ORDER BY pct DESC LIMIT :n"),
                {"d": d, "n": int(top_sectors)}).fetchall()
        terms += [str(r[0]) for r in rows if r[0]]
    except Exception:  # noqa: BLE001
        pass
    try:
        with _db.get_engine().connect() as c:
            rows = c.execute(_sql(
                "SELECT limit_up_reason FROM t_limit_up_pool "
                "WHERE trade_date=:d AND limit_up_reason IS NOT NULL"), {"d": d}).fetchall()
        import re
        from collections import Counter

        cnt: Counter = Counter()
        for (s,) in rows:
            for w in re.split(r"[、,，;；/\s]+", str(s)):
                w = w.strip()
                if 2 <= len(w) <= 12:
                    cnt[w] += 1
        terms += [w for w, _n in cnt.most_common(top_words)]
    except Exception:  # noqa: BLE001
        pass
    seen, out = set(), []
    for t in terms:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def match_chains(terms: List[str]) -> List[tuple]:
    """按 keywords 命中数给每条链打分：[(key, score, hits)]（score>0，降序）。"""
    out = []
    blob = "|".join(terms)
    for key in list_chains():
        try:
            cfg = load_chain(key)
        except Exception:  # noqa: BLE001
            continue
        hits = []
        for kw in (cfg.get("keywords") or []):
            if kw and kw in blob and kw not in [h for h, _ in hits]:
                hits.append((kw, 1))
        score = len(hits)
        if score:
            out.append((key, score, [h for h, _ in hits]))
    out.sort(key=lambda x: -x[1])
    return out


def busiest_chains(date: str, n: int = 2) -> List[str]:
    """兜底：当日涨停命中数最多的链（不依赖主线匹配）。"""
    scored = []
    for key in list_chains():
        try:
            sm = chain_snapshot(key, date)["summary"]
            scored.append((key, sm["limit"] * 10 + sm["break"]))
        except Exception:  # noqa: BLE001
            continue
    scored.sort(key=lambda x: -x[1])
    return [k for k, s in scored[:n] if s > 0]


def chain_history(key: str, end_date: str, n: int = 5) -> List[Dict[str, Any]]:
    """近 n 个交易日该链的强弱演进（库 t_chain_daily：涨停/炸板家数 + 平均涨幅）。"""
    from sqlalchemy import text as _sql

    from src.data import db as _db

    d = str(end_date).replace("-", "")[:8]
    try:
        with _db.get_engine().connect() as c:
            rows = c.execute(_sql(
                "SELECT trade_date, "
                "SUM(status='涨停') AS lim, SUM(status='炸板') AS brk, "
                "AVG(pct) AS avgp FROM t_chain_daily "
                "WHERE chain=:k AND trade_date<=:d "
                "GROUP BY trade_date ORDER BY trade_date DESC LIMIT :n"),
                {"k": key, "d": d, "n": int(n)}).fetchall()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for td, lim, brk, avgp in reversed(rows):
        out.append({"date": str(td).replace("-", ""), "limit": int(lim or 0),
                    "break": int(brk or 0),
                    "avg_pct": (round(float(avgp), 2) if avgp is not None else None)})
    return out


def sync_members() -> int:
    """把 config/chains/*.json 的成员写入 t_chain_member（知识资产入库）。"""
    import pandas as pd

    from src.data import db as _db
    from src.data import store as _store

    rows = []
    for key in list_chains():
        cfg = load_chain(key)
        for L in (cfg.get("layers") or []):
            for nd in (L.get("nodes") or []):
                for s in (nd.get("stocks") or []):
                    rows.append({"chain": key, "layer": L.get("layer"), "seg": nd.get("seg"),
                                 "code": _code6(s["code"]), "name": s.get("name"),
                                 "role": s.get("role"), "source": "config"})
    if not rows:
        return 0
    return _store.upsert_df(_db.get_engine(), "t_chain_member",
                            pd.DataFrame(rows), ("chain", "code"))



