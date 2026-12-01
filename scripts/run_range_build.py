# -*- coding: utf-8 -*-
"""构建「区间统计」面板缓存（`data/cache/range_panel.pkl`）。

为什么单独一个脚本：构建要读 10,214 个个股 pkl（约 30~60 秒），
放成离线一步，前端拖动滚动条时才不会等。

用法：
    py run.py range_build            # 构建/重建（已有缓存则覆盖）
    py run.py range_build --info     # 只看现有缓存的范围与规模
"""
from __future__ import annotations

import io
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

from src.data import range_data as RD


def main() -> int:
    if "--info" in sys.argv[1:]:
        info = RD.panel_info()
        print(info if info.get("exists") else "尚无缓存：请运行 py run.py range_build")
        return 0
    p = RD.load_panel(rebuild=True, progress=print)
    print("完成：%d 只 × %d 个交易日（%s ~ %s）"
          % (p["n_codes"], p["n_dates"], p["dates"][0].date(), p["dates"][-1].date()))
    print("缓存文件：%s（%.1f MB）"
          % (os.path.relpath(RD.PANEL_FILE), os.path.getsize(RD.PANEL_FILE) / 1048576.0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
