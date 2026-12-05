# -*- coding: utf-8 -*-
"""库优先、旧文件兜底的兼容读取层（阶段 D 过渡）。

返回与旧缓存文件「同结构」，报告脚本只需替换读取源、业务逻辑不变。
库里有数据 → 用库；库里空 → 读旧文件（可回退，不破坏现有复盘）。
"""
from __future__ import annotations

import json
import os

import pandas as pd

from . import db, store

C = os.path.join("data", "cache")


def _eng():
    return db.get_engine()


def _ds(td) -> str:
    return td.strftime("%Y%m%d") if hasattr(td, "strftime") else str(td).replace("-", "")


def all_a_names_list():
    """[[code, name], ...]：优先库 t_sec_info，空则 all_a_names.json。"""
    try:
        df = store.load_df(_eng(), "t_sec_info")
        if not df.empty:
            return [[r["code"], r["name"]] for _, r in df.iterrows() if r.get("name")]
    except Exception:  # noqa: BLE001
        pass
    p = os.path.join(C, "all_a_names.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return []


def load_pool_history_list(kind: str = "ths"):
    """pool_history 结构 list（date/zt/zb/dt/seal_rate/max_board/lianban/zt_codes…）。

    优先库 t_limit_up_stat（+ t_limit_up_pool 的 zt_codes），空则旧 JSON。
    """
    try:
        stat = store.load_df(_eng(), "t_limit_up_stat")
        if not stat.empty:
            pool = store.load_df(_eng(), "t_limit_up_pool")
            by_date = {}
            if not pool.empty:
                for code, td in zip(pool["code"], pool["trade_date"]):
                    by_date.setdefault(_ds(td), []).append(code)
            out = []
            for _, r in stat.iterrows():
                ds = _ds(r["trade_date"])
                out.append({"date": ds, "zt": r.get("zt_count"), "zb": r.get("zb_count"),
                            "dt": r.get("dt_count"), "seal_rate": r.get("seal_rate"),
                            "zhaban_rate": None, "max_board": r.get("max_board"),
                            "lianban": r.get("lianban_count"),
                            "zt_codes": by_date.get(ds, [])})
            return out
    except Exception:  # noqa: BLE001
        pass
    fname = {"ths": "pool_history_ths.json", "official": "pool_history_official.json"}.get(kind)
    p = os.path.join(C, fname) if fname else None
    if p and os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return []


def load_fin_metrics_dict():
    """{code: {fin: {period, 指标…}}}：优先库 t_financial_indicator，空则 fin_metrics.json。"""
    try:
        df = store.load_df(_eng(), "t_financial_indicator")
        if not df.empty:
            out = {}
            for _, r in df.iterrows():
                code = r["code"]
                fin = out.setdefault(code, {}).setdefault("fin", {})
                fin["period"] = r["report"]
                val = r.get("value_num")
                fin[r["indicator"]] = val if pd.notna(val) else r.get("value_str")
            return out
    except Exception:  # noqa: BLE001
        pass
    p = os.path.join(C, "fin_metrics.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}


def load_pe_history() -> pd.DataFrame:
    """DataFrame(date, code, pe_ttm, pb)：优先库 t_valuation_snapshot，空则 pe_history.csv。"""
    try:
        df = store.load_df(_eng(), "t_valuation_snapshot")
        if not df.empty:
            d = df.rename(columns={"trade_date": "date", "pb_mrq": "pb"})
            d = d[["date", "code", "pe_ttm", "pb"]].copy()
            d["date"] = d["date"].astype(str).str.replace("-", "")
            return d
    except Exception:  # noqa: BLE001
        pass
    p = os.path.join(C, "pe_history.csv")
    if os.path.exists(p):
        return pd.read_csv(p)
    return pd.DataFrame()
