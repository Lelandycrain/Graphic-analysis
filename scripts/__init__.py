# -*- coding: utf-8 -*-
"""命令行脚本集合（可执行入口）。

这些脚本原本平铺在仓库根目录，现按「可执行 CLI」归类到此包：
    * 复盘 / 数据运维 / 研究回测 / 一手数据下载 / 重建缓存

**统一从仓库根的 `run.py` 调用**（它会处理 cwd、sys.path 与互相 import）：

    py run.py --list
    py run.py review_auto 20261127

直接 `py scripts/run_xxx.py` 也能跑，但要求当前目录是仓库根且手工设置 PYTHONPATH；
推荐始终用 `run.py`。

`legacy/` 存放已不再维护、仅作参考的旧脚本。
"""
