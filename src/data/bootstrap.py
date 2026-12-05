# -*- coding: utf-8 -*-
"""启动补齐入口：软件/网页启动时第一件事补齐数据库（后台线程，不阻塞主流程）。

用法：
    from src.data.bootstrap import ensure_data
    ensure_data(background=True)   # app_server / main 启动时调用
"""
from __future__ import annotations


def ensure_data(background: bool = True, log=print) -> None:
    def _run():
        try:
            from . import repo
            s = repo.startup_backfill()
            log("[data] startup_backfill: %s" % s)
        except Exception as e:  # noqa: BLE001
            log("[data] startup_backfill skipped: %s" % e)

    if background:
        import threading
        threading.Thread(target=_run, daemon=True).start()
    else:
        _run()
