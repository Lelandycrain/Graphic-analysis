# -*- coding: utf-8 -*-
"""MySQL 连接管理（库 Graphic_analysis_data）。

密码来源优先级（不写进代码/配置）：
    1) 环境变量 DB_PASSWORD
    2) 项目根 .db_key（gitignore）
    3) 空
其余连接参数可用环境变量覆盖：DB_HOST / DB_PORT / DB_USER / DB_NAME。
"""
from __future__ import annotations

import os
from typing import Optional

from sqlalchemy import create_engine
from sqlalchemy.engine import URL

DB_HOST = os.environ.get("DB_HOST", "127.0.0.1")
DB_PORT = int(os.environ.get("DB_PORT", "3306"))
DB_USER = os.environ.get("DB_USER", "root")
DB_NAME = os.environ.get("DB_NAME", "Graphic_analysis_data")

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def password() -> str:
    pw = (os.environ.get("DB_PASSWORD") or "").strip()
    if pw:
        return pw
    for name in (".db_key",):
        p = os.path.join(_ROOT, name)
        try:
            if os.path.isfile(p):
                with open(p, "r", encoding="utf-8-sig") as f:
                    t = f.read().strip().strip('"').strip("'")
                if t:
                    return t
        except Exception:  # noqa: BLE001
            continue
    return ""


def make_url(database: Optional[str] = None, with_db: bool = True) -> URL:
    return URL.create(
        "mysql+pymysql",
        username=DB_USER,
        password=password(),
        host=DB_HOST,
        port=DB_PORT,
        database=(database or DB_NAME) if with_db else None,
        query={"charset": "utf8mb4"},
    )


def get_engine(with_db: bool = True, database: Optional[str] = None,
               echo: bool = False):
    """返回 SQLAlchemy engine（默认连 Graphic_analysis_data）。"""
    return create_engine(
        make_url(database=database, with_db=with_db),
        pool_pre_ping=True,
        pool_recycle=3600,
        future=True,
        echo=echo,
    )
