# -*- coding: utf-8 -*-
"""启动补齐：扫描 t_fetch_task 的 pending/missing 并回补（第 7 步）。

用法：  py scripts/run_backfill.py
接入主程序：在 main.py / app_server.py 启动流程调用 `repo.startup_backfill()`。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.data import repo  # noqa: E402


def main() -> int:
    summary = repo.startup_backfill()
    print("startup_backfill:", summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
