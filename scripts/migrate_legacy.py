# -*- coding: utf-8 -*-
"""迁移旧缓存文件入数据库（阶段 C）。一次性脚本，幂等（upsert）。

用法：
    py scripts/migrate_legacy.py                 # 全部（含日K，较慢）
    py scripts/migrate_legacy.py --skip-daily    # 跳过日K（快）
"""
from __future__ import annotations

import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd  # noqa: E402

from src.data import db, store  # noqa: E402

C = os.path.join("data", "cache")
ENG = db.get_engine()


def _dstr(v) -> str | None:
    if v is None:
        return None
    if hasattr(v, "date"):
        return v.date().isoformat()
    s = str(int(v)) if isinstance(v, (int, float)) else str(v)
    s = s.replace("-", "")[:8]
    return "%s-%s-%s" % (s[:4], s[4:6], s[6:8]) if len(s) >= 8 else None


def mig_sec_info():
    p = os.path.join(C, "all_a_names.json")
    if not os.path.exists(p):
        print("sec_info: missing"); return
    with open(p, encoding="utf-8") as f:
        names = json.load(f)
    df = pd.DataFrame([{"code": c, "name": n, "market": None, "board": None,
                        "list_date": None, "is_st": 1 if "ST" in str(n).upper() else 0,
                        "delisted": 0, "source": "legacy"} for c, n in names])
    print("sec_info:", store.upsert_df(ENG, "t_sec_info", df, ("code",)))


def mig_calendar():
    p = os.path.join(C, "trade_dates.pkl")
    if not os.path.exists(p):
        print("calendar: missing"); return
    idx = pd.read_pickle(p)
    df = pd.DataFrame([{"trade_date": _dstr(d), "is_open": 1, "source": "legacy"} for d in idx])
    print("trade_calendar:", store.upsert_df(ENG, "t_trade_calendar", df, ("trade_date",)))


def mig_valuation():
    p = os.path.join(C, "pe_history.csv")
    if not os.path.exists(p):
        print("valuation: missing"); return
    src = pd.read_csv(p)
    rows = [{"trade_date": _dstr(r["date"]), "code": str(int(r["code"])).zfill(6),
             "pe_ttm": r["pe_ttm"], "pb_mrq": r["pb"], "source": "legacy"}
            for _, r in src.iterrows()]
    print("valuation:", store.upsert_df(ENG, "t_valuation_snapshot", pd.DataFrame(rows),
                                        ("trade_date", "code")))


def mig_limit_up_stat():
    rows = []
    for fname, src_tag in (("pool_history_ths.json", "legacy_web"),
                           ("pool_history_official.json", "legacy_off")):
        p = os.path.join(C, fname)
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        for r in data:
            if r.get("error") or not r.get("date"):
                continue
            rows.append({"trade_date": _dstr(r["date"]), "seal_rate": r.get("seal_rate"),
                         "zt_count": r.get("zt"), "dt_count": r.get("dt"), "zb_count": r.get("zb"),
                         "max_board": r.get("max_board"),
                         "lianban_count": r.get("lianban") or r.get("lianban_cnt"),
                         "source": src_tag})
    if rows:
        print("limit_up_stat:", store.upsert_df(ENG, "t_limit_up_stat", pd.DataFrame(rows),
                                                ("trade_date",)))


def mig_fin_metrics():
    p = os.path.join(C, "fin_metrics.json")
    if not os.path.exists(p):
        print("fin_metrics: missing"); return
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    rows = []
    for code, v in data.items():
        fin = (v or {}).get("fin") or {}
        period = fin.get("period")
        if not period:
            continue
        for k, val in fin.items():
            if k == "period":
                continue
            try:
                vnum = float(val) if isinstance(val, (int, float)) else None
            except Exception:  # noqa: BLE001
                vnum = None
            rows.append({"code": str(code).zfill(6), "report": str(period), "ability": "fin",
                         "indicator": k, "value_str": str(val) if val is not None else None,
                         "value_num": vnum, "source": "legacy"})
    if rows:
        print("fin_metrics:", store.upsert_df(ENG, "t_financial_indicator", pd.DataFrame(rows),
                                              ("code", "report", "ability", "indicator")))


def mig_concepts():
    p = os.path.join(C, "ths_stock_concepts.json")
    if not os.path.exists(p):
        print("concepts: missing"); return
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    d = (data or {}).get("data") or {}
    rows = []
    for code, v in d.items():
        for c in (v.get("c") or []):
            rows.append({"code": code, "sector_code": str(c)[:16], "type": "concept",
                         "level": None, "source": "legacy"})
        r = v.get("r")
        if r:
            rows.append({"code": code, "sector_code": str(r)[:16], "type": "region",
                         "level": None, "source": "legacy"})
        for hk in ("h1", "h2", "h3"):
            h = v.get(hk)
            if h:
                rows.append({"code": code, "sector_code": str(h)[:16], "type": "industry",
                             "level": hk, "source": "legacy"})
    if rows:
        print("concepts:", store.upsert_df(ENG, "t_stock_sector_map", pd.DataFrame(rows),
                                           ("code", "sector_code", "type", "level")))


def mig_pool_zt():
    p = os.path.join(C, "pool_history_ths.json")
    if not os.path.exists(p):
        print("pool_zt: missing"); return
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    rows = []
    for r in data:
        d = r.get("date")
        if not d:
            continue
        td = _dstr(d)
        for code in (r.get("zt_codes") or []):
            rows.append({"trade_date": td, "code": str(code).zfill(6), "name": None,
                         "limit_up_time": None, "limit_up_reason": None, "continue_day_cnt": None,
                         "seal_money": None, "max_seal_money": None, "open_times": None,
                         "is_st": 0, "is_new": 0, "turnover_pct": None, "source": "legacy_web"})
    if rows:
        print("pool_zt:", store.upsert_df(ENG, "t_limit_up_pool", pd.DataFrame(rows),
                                          ("trade_date", "code")))


def mig_daily_bar():
    files = glob.glob(os.path.join(C, "bulk", "*.pkl"))
    total, buf = 0, []
    for i, p in enumerate(files):
        code = os.path.basename(p).split("_")[0]
        try:
            df = pd.read_pickle(p)
        except Exception:  # noqa: BLE001
            continue
        for _, r in df.iterrows():
            v = r.get("volume")
            buf.append({"trade_date": _dstr(r.get("date")), "code": code, "adjust": "forward",
                        "open": r.get("open"), "high": r.get("high"), "low": r.get("low"),
                        "close": r.get("close"),
                        "volume": int(v) if pd.notna(v) else None,
                        "amount": r.get("amount"), "turnover_pct": r.get("turnover"),
                        "source": "legacy"})
        if len(buf) >= 5000:
            total += store.upsert_df(ENG, "t_daily_bar", pd.DataFrame(buf),
                                     ("trade_date", "code", "adjust"))
            buf = []
        if (i + 1) % 500 == 0:
            print("daily_bar progress %d/%d rows=%d" % (i + 1, len(files), total), flush=True)
    if buf:
        total += store.upsert_df(ENG, "t_daily_bar", pd.DataFrame(buf),
                                 ("trade_date", "code", "adjust"))
    print("daily_bar total:", total)


def main() -> int:
    mig_sec_info()
    mig_calendar()
    mig_valuation()
    mig_limit_up_stat()
    mig_fin_metrics()
    mig_concepts()
    mig_pool_zt()
    if "--skip-daily" not in sys.argv:
        mig_daily_bar()
    print("MIGRATE_DONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
