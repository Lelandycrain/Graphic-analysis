# -*- coding: utf-8 -*-
"""【一条命令】自动复盘：判交易日 → 补数据 → 出复盘。

用法：
    py run_review_auto.py                  # 自动选「最近一个交易日」
    py run_review_auto.py 20261125         # 指定日期
    py run_review_auto.py --dry-run        # 只打印计划，不执行
    py run_review_auto.py --skip-fin       # 跳过 C1~C4 抓取（用缓存）
    py run_review_auto.py --weekly         # 复盘后追加「周涨幅榜 + 本周复盘」

交易日判定（**不硬编码节假日**，用真实数据验证）：
    1) 读 data/cache/pool_history_ths.json 里已有日期；
    2) 从「今天」往前最多 20 天，逐日用 THS 涨停池接口试探
       （status=0 且 total>0 → 该日是交易日）；
    3) 命中即作为复盘日；周末/节假日自动回退到上一交易日。

执行步骤（每步失败不中断，最后统一报告）：
    ① run_pool_history.py --days 8        # 保证 T/ΔT 不断档（含最新日）
    ② run_fin_metrics.py --date <T>       # C1~C4 + PE 快照（I3 累积）
    ③ run_review_ths.py <T>               # 出复盘
产物：output/review_<T>_ths.txt
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import subprocess
import sys

try:                                  # v7.13b：必须在 import sys 之后（原来写在前面永远失效）
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

import requests

UA = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
      "Referer": "https://data.10jqka.com.cn/"}
POOL_URL = ("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool"
            "?page=1&limit=1&field=199112,10,9001&filter=HS,GEM2STAR"
            "&order_field=330324&order_type=0&date=%s")
HIST = os.path.join("data", "cache", "pool_history_ths.json")
OUT_LOG = os.path.join("output", "review_auto.log")


def is_trading_day(date: str, cache_days: set) -> bool:
    """真实数据验证：当天池子 total>0 才算交易日（不用节假日表，避免漏更新）。"""
    if date in cache_days:
        return True
    try:
        js = requests.get(POOL_URL % date, headers=UA, timeout=10).json() or {}
        d = js.get("data") or {}
        total = int((d.get("page") or {}).get("total") or 0)
        return js.get("status_code") == 0 and total > 0
    except Exception:  # noqa: BLE001
        return False


def pick_date(arg: str | None) -> tuple[str, str]:
    """返回 (复盘日, 说明)。"""
    if arg:
        return arg, "命令行指定"
    cache_days = set()
    try:
        from src.data import query as _q
        cache_days = {x["date"] for x in _q.pool_history_list("ths")}
    except Exception:  # noqa: BLE001
        pass
    today = dt.date.today()
    for back in range(0, 21):
        d = today - dt.timedelta(days=back)
        s = d.strftime("%Y%m%d")
        if is_trading_day(s, cache_days):
            wd = "周" + "一二三四五六日"[d.weekday()]
            if back == 0:
                why = "今天"
            elif today.weekday() >= 5:
                why = "%s，周末回退" % wd
            else:
                why = "%s，今日未收盘/非交易日，回退 %d 天" % (wd, back)
            return s, "%s（%s）" % (s, why)
    return today.strftime("%Y%m%d"), "无法确认为交易日（按今天处理）"


def run(cmd: list, name: str, log) -> bool:
    log.write("\n$ %s\n" % " ".join(cmd))
    log.flush()
    try:
        _env = dict(os.environ, PYTHONIOENCODING="utf-8")   # v7.19：否则子进程 GBK 遇到 ⚠️/📰 会崩
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=900,
                           encoding="utf-8", errors="replace", env=_env)
        out = (p.stdout or "") + (p.stderr or "")
        log.write(out[-1500:])
        log.flush()
        if p.returncode != 0:
            log.write("\n[FAIL] %s 返回码 %d\n" % (name, p.returncode))
            return False
        return True
    except Exception as e:  # noqa: BLE001
        log.write("\n[FAIL] %s 异常 %s\n" % (name, type(e).__name__))
        return False


def main() -> None:
    args = sys.argv[1:]
    dry = "--dry-run" in args
    skip_fin = "--skip-fin" in args
    skip_prefetch = "--skip-prefetch" in args
    fast = "--fast" in args          # 透传给主复盘（C5 用本地 pkl，零网络）
    # v7.13：板块/概念是**周级**数据（全量 sectors ≈6 分钟），默认不进日常链路；
    #        每周跑一次 `py run_review_auto.py --with-sectors` 即可。
    with_sectors = "--with-sectors" in args
    # v7.16：官方快讯每天入库（约 30 秒）；复盘只读缓存，缺了会提示
    skip_news = "--skip-news" in args
    arg = next((a for a in args if a.isdigit() and len(a) == 8), None)
    date, why = pick_date(arg)

    os.makedirs("output", exist_ok=True)
    log = io.open(OUT_LOG, "a", encoding="utf-8")
    log.write("\n" + "=" * 60 + "\n%s 复盘任务｜目标日 %s（%s）\n"
              % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), date, why))

    steps = [([sys.executable, "run.py", "pool_history", "--days", "8"],
              "① 抓取池历史（严格连板/晋级率要 zt_codes）"),
             # v7.12：**必须**刷新官方池历史，否则 run_review_ths 的 T/ΔT 会静默退回抓取口径
             #        （官方一年窗口 + --only-missing 只补缺日；无 Key 时脚本自身返回非 0 → 记 FAIL 但不阻断）
             #        v7.31：脚本内置盘中守卫，未到 15:05 不写当日（避免残缺炸板家数翻转 ΔT 符号）
             ([sys.executable, "run.py", "pool_history_official", date, "--only-missing", "--with-dt"],
              "①' 官方池历史（T/ΔT 官方序列）"),
             # v7.30：收盘口径池回补（special-data/*-pool）——T/ΔT 的最高优先级来源。
             #        增量合并（默认保留 60 日窗口），--days 3 只刷新最近 3 日 → 约 50 批取价。
             ([sys.executable, "run.py", "pool_backfill", "--days", "3"],
              "①'' 收盘口径池回补（T/ΔT 用收盘数据）")]
    if not skip_prefetch:
        steps.append(([sys.executable, "run.py", "review_prefetch", date],
                      "② 补数据：个股日线（同花顺）+ 基准指数 + 全A名称"))
        # ②' 用官方 dump 校验/校正本地 pkl 的最新 K（v7.05；无 Key 时自动跳过）
        steps.append(([sys.executable, "run.py", "hithink_sync", date, "--reuse"],
                      "②' 官方 dump 校正最新 K（--reuse 复用本地 dump）"))
    if with_sectors:
        steps.insert(1, ([sys.executable, "run.py", "chain_fetch", "--source", "hithink"],
                        "S1 产业链成分（官方概念，17 个板块）"))
        steps.insert(2, ([sys.executable, "run.py", "hithink_sectors"],
                        "S2 板块映射（官方，5584 只）"))
    if not skip_news:
        steps.append(([sys.executable, "run.py", "news_flash", date],
                      "2c 官方快讯入库（与涨停原因交叉）"))
    if not skip_fin:
        steps.append(([sys.executable, "run.py", "fin_metrics", "--date", date], "③ C1~C4 + PE 快照"))
    # v7.56：统一走 run_review.py（review_build → 单文件 HTML），主引擎 run_review_ths 已归档 legacy
    _rv = ([sys.executable, "run.py", "review", date, "--phase", "post", "--deep", "--quiet"]
           + (["--fast"] if fast else []))
    steps.append((_rv, "④ 主复盘（数据已备好 → 图文 HTML）"))
    # v7.2x（开发计划「阶段 9」）：--weekly 追加周复盘（周涨幅榜 + 本周复盘）
    if "--weekly" in args:
        steps.append(([sys.executable, "run.py", "weekly_rank", date],
                      "⑤ 周涨幅榜（区间口径 + dev 红线）"))
        steps.append(([sys.executable, "run.py", "weekly_review", date],
                      "⑥ 本周复盘（情绪/概念/涨幅榜汇总）"))

    # v7.48：盘后自动预生成近 5 日报告（手机切日秒开）
    # 触发条件（三者同时满足才做）：
    #   ① 本次 review_auto 真的执行（手动 / 计划任务 / 手机「每日复盘」按钮都会跑到这里）
    #   ② 当前**已收盘**（review_build.detect_phase()=="post"，即 15:05 之后；盘中/盘前跑会跳过）
    #      ——想强制做，加 --force-days
    #   ③ 没有加 --skip-days
    skip_days = "--skip-days" in args
    force_days = "--force-days" in args
    prefetch_note = ""
    try:
        from src.output import review_build as _RB
        _phase_now = _RB.detect_phase()
    except Exception:  # noqa: BLE001
        _phase_now = "post"
    if skip_days:
        prefetch_note = "跳过（--skip-days）"
    elif _phase_now != "post" and not force_days:
        prefetch_note = "跳过（当前非盘后：%s，加 --force-days 可强制）" % _phase_now
    else:
        steps.append(([sys.executable, "run.py", "review_days", "--days", "5", "--date", date],
                      "⑦ 预生成近 5 日报告（切日秒开）"))

    print("复盘日：%s（%s）" % (date, why))
    for cmd, name in steps:
        print("  - %s：%s" % (name, " ".join(cmd)))
    if prefetch_note:
        print("  · 预生成近 5 日：%s" % prefetch_note)
    if dry:
        print("（--dry-run，不执行）")
        log.close()
        return

    ok = {}
    for cmd, name in steps:
        ok[name] = run(cmd, name, log)

    out = os.path.join("output", "review_%s_ths.txt" % date)
    size = os.path.getsize(out) if os.path.exists(out) else 0
    log.write("\n结果：%s\n产物：%s（%d 字节）\n"
              % ("；".join("%s=%s" % (k, "OK" if v else "FAIL") for k, v in ok.items()),
                 out, size))
    log.close()

    print("\n结果：" + "；".join("%s=%s" % (k, "OK" if v else "FAIL") for k, v in ok.items()))
    print("产物：%s（%d 字节）" % (out, size))
    # 键名含「主复盘」即为最后一步（v6.88 修正：原先写死 ok.get("主复盘") 永取不到 → 恒假失败）
    main_ok = next((v for k, v in ok.items() if "主复盘" in k), False)
    if not main_ok:
        print("[FAIL] 主复盘失败（返回码非 0，可能为数据源违规=2），详见 output/review_auto.log")
        sys.exit(1)
    print("[OK] 复盘完成：%s" % out)


if __name__ == "__main__":
    main()
