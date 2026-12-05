# -*- coding: utf-8 -*-
"""数据库读写 helper：upsert（ON DUPLICATE KEY UPDATE，保证唯一性）/ load。"""
from __future__ import annotations

from typing import Any, List, Optional

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine


def upsert_df(engine: Engine, table: str, df: Optional[pd.DataFrame],
              unique_cols: tuple, chunk: int = 5000) -> int:
    """按业务唯一键 upsert（多值 INSERT ... ON DUPLICATE KEY UPDATE）。

    用「一条 SQL 多行 VALUES」而非逐行 execute，批量写入快很多。返回处理行数。
    """
    if df is None or df.empty:
        return 0
    df = df.copy()
    cols = list(df.columns)
    df = df.astype(object).where(pd.notna(df), None)
    col_list = ",".join("`%s`" % c for c in cols)
    ph = ",".join(["%s"] * len(cols))
    upd = [c for c in cols if c not in unique_cols]
    if upd:
        upd_clause = ",".join("`%s`=VALUES(`%s`)" % (c, c) for c in upd)
    else:  # 全是唯一键时，做一次空更新保持幂等
        c0 = unique_cols[0]
        upd_clause = "`%s`=`%s`" % (c0, c0)
    rows = [tuple(r) for r in df[cols].itertuples(index=False, name=None)]
    raw = engine.raw_connection()
    total = 0
    try:
        cur = raw.cursor()
        for i in range(0, len(rows), chunk):
            part = rows[i:i + chunk]
            values = ",".join(["(" + ph + ")"] * len(part))
            sql = "INSERT INTO `%s` (%s) VALUES %s ON DUPLICATE KEY UPDATE %s" % (
                table, col_list, values, upd_clause)
            cur.execute(sql, [v for row in part for v in row])
            total += cur.rowcount
        raw.commit()
        cur.close()
    finally:
        raw.close()
    return total


def load_df(engine: Engine, table: str, where: str = "",
            params: Optional[dict] = None) -> pd.DataFrame:
    """读表；where 用命名参数（:param）。"""
    sql = "SELECT * FROM `%s`" % table
    if where:
        sql += " WHERE " + where
    with engine.connect() as conn:
        return pd.read_sql(text(sql), conn, params=params or {})
