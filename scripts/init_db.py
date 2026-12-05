# -*- coding: utf-8 -*-
"""建库 + 建表：执行 src/data/schema.sql（幂等，CREATE ... IF NOT EXISTS）。

用法：  py scripts/init_db.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pymysql  # noqa: E402

from src.data import db  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(ROOT, "src", "data", "schema.sql")


def split_sql(text: str):
    """按分号拆分语句，跳过整行 -- 注释与空行（DDL 的 COMMENT 内无分号）。"""
    buf = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("--"):
            continue
        buf.append(line)
    body = "\n".join(buf)
    return [x.strip() for x in body.split(";") if x.strip()]


def connect(with_db: bool = False):
    return pymysql.connect(
        host=db.DB_HOST, port=db.DB_PORT, user=db.DB_USER,
        password=db.password(), charset="utf8mb4", autocommit=True,
        database=db.DB_NAME if with_db else None,
    )


def main() -> int:
    with open(SCHEMA, encoding="utf-8") as f:
        stmts = split_sql(f.read())
    conn = connect(with_db=False)
    try:
        cur = conn.cursor()
        for st in stmts:
            cur.execute(st)
        print("已执行语句数:", len(stmts))
    finally:
        conn.close()

    conn = connect(with_db=True)
    try:
        cur = conn.cursor()
        cur.execute("SHOW TABLES")
        tables = sorted(r[0] for r in cur.fetchall())
        print("表数量:", len(tables))
        for t in tables:
            print("  -", t)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
