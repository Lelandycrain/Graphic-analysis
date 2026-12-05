# -*- coding: utf-8 -*-
"""功能清单（唯一事实来源）：手机端「功能介绍」与文档共用。

为什么放后端而不是前端写死：
    * 前端（安卓壳 / PWA / GitHub Pages）是同一套静态文件，写死会三处漂移；
    * 新增一个 `run_xxx.py` 只需在这里加一行，App 自动出现（或标注"仅电脑端"）。

字段：key（对应 tasks.KINDS）/ name / desc / entry / cli / est
"""
from __future__ import annotations

import io
import json
import os
from typing import Any, Dict, List

POOL_HIST = os.path.join("data", "cache", "pool_history_ths.json")

# ---------------------------------------------------------------------------
# A 层：复盘（可在手机一键跑）
# ---------------------------------------------------------------------------
_REVIEW: List[Dict[str, Any]] = [
    {"key": "review", "name": "每日复盘", "desc": "官方源 + 26 因素（M/I/C/X）",
     "entry": "scripts/run_review_auto.py", "est": "3~7 分钟",
     "cli": "py run.py run_review_auto {date}"},
    {"key": "review_fast", "name": "快速复盘", "desc": "用本地缓存，跳过补数",
     "entry": "scripts/run_review_auto.py --fast", "est": "1~2 分钟",
     "cli": "py run.py run_review_auto {date} --fast"},
    {"key": "hist", "name": "历史日复盘", "desc": "指定历史日重跑",
     "entry": "scripts/run_review_hist.py", "est": "2~5 分钟",
     "cli": "py run.py run_review_hist {date}"},
    {"key": "weekly", "name": "本周复盘", "desc": "情绪演进 + 概念命中 + 汇总",
     "entry": "scripts/run_weekly_review.py", "est": "2~4 分钟",
     "cli": "py run.py run_weekly_review {date}"},
    {"key": "weekly_rank", "name": "本周涨幅榜", "desc": "全市场区间涨幅 + dev 红线",
     "entry": "scripts/run_weekly_rank.py", "est": "1~3 分钟",
     "cli": "py run.py run_weekly_rank {date}"},
    {"key": "intraday", "name": "盘中实时", "desc": "盘中情绪 / 结构快照",
     "entry": "scripts/run_intraday_main.py", "est": "30 秒~2 分钟",
     "cli": "py run.py run_intraday_main"},
    {"key": "paper_step", "name": "纸面账户", "desc": "盯市 + 风控离场（会写账本）",
     "entry": "scripts/run_paper_step.py", "est": "20~60 秒",
     "cli": "py run.py run_paper_step {date}   # 加 --enter 才建仓"},
    {"key": "news_red", "name": "红字 / 要闻", "desc": "同花顺红字 + 财联社电报（24h）",
     "entry": "scripts/run_news_red.py", "est": "20~60 秒",
     "cli": "py run.py run_news_red 24"},
    {"key": "name_meme", "name": "字辈检验", "desc": "名称梗命中率 vs 全 A 基准",
     "entry": "scripts/run_name_meme_check.py", "est": "1~2 分钟",
     "cli": "py run.py run_name_meme_check {date}"},
    {"key": "pool_history", "name": "数据补齐（库）", "desc": "按 11 段预取规则补齐数据库（不再写 JSON）",
     "entry": "scripts/run_backfill.py", "est": "1~5 分钟",
     "cli": "py run.py backfill"},
    {"key": "fin_metrics", "name": "财务指标（库）", "desc": "C1~C4 + PE 快照直写数据库（t_financial_indicator/t_valuation_snapshot）",
     "entry": "scripts/run_fin_metrics.py", "est": "2~6 分钟",
     "cli": "py run.py fin_metrics --date {date}"},
    {"key": "dryrun", "name": "计划（dry-run）", "desc": "只打印复盘计划，不抓数据",
     "entry": "scripts/run_review_auto.py --dry-run", "est": "5 秒",
     "cli": "py run.py run_review_auto --dry-run"},
]

# ---------------------------------------------------------------------------
# B 层：研究 / 因子（重任务，电脑端）
# ---------------------------------------------------------------------------
_RESEARCH: List[Dict[str, Any]] = [
    {"key": "backtest", "name": "回测引擎", "desc": "日线 / T+1 / 涨跌停 / 费用 / 滑点",
     "entry": "src/backtest/engine.py", "cli": "py main.py backtest --hold 3"},
    {"key": "walkforward", "name": "样本内外", "desc": "IS/OOS 切分 + 多重检验",
     "entry": "scripts/run_walkforward.py", "cli": "py run.py run_walkforward"},
    {"key": "factor_sign", "name": "因子 IC", "desc": "逐个因子方向与显著性",
     "entry": "src/research/factor_ic.py", "cli": "py main.py factor-sign --limit 300 --sample"},
    {"key": "pullback", "name": "回踩实测", "desc": "G4 缩量回踩有没有超额",
     "entry": "scripts/run_pullback_study.py", "cli": "py run.py run_pullback_study 300"},
    {"key": "first_board", "name": "首板分档", "desc": "低位/中位/高位·反包 + 偏离红线",
     "entry": "src/factors/status.py", "cli": "（复盘 C6 段自动输出）"},
    {"key": "joint_rank", "name": "联合排序", "desc": "13.2 反向分 × G4 回踩",
     "entry": "src/signal/joint_rank.py", "cli": "（复盘 C7 段自动输出）"},
    {"key": "attribution", "name": "事后归因", "desc": "止损统计 / 回撤归因 / 集中度",
     "entry": "src/risk/post_attribution.py", "cli": "（复盘 I7 段自动输出）"},
    {"key": "cost", "name": "成本与容量", "desc": "往返费率 / 最低佣金 / 冲击 / 容量",
     "entry": "src/research/cost_model.py", "cli": "py -c \"from src.research.cost_model import total_cost\""},
]

# ---------------------------------------------------------------------------
# C 层：数据运维（电脑端，跑一次管很多天）
# ---------------------------------------------------------------------------
_DATA: List[Dict[str, Any]] = [
    {"key": "hist_dl", "name": "下载历史 K 线", "desc": "2019-2023 / 2024-2026 前复权",
     "entry": "download_hist_*.py", "cli": "py download_hist_2024_2026.py 300"},
    {"key": "prefetch", "name": "数据预取（补日线/指数/名称）",
     "desc": "补日线 + 基准指数 + 全A名称（不产报告）",
     "entry": "scripts/run_review_prefetch.py", "cli": "py run.py run_review_prefetch {date}"},
    {"key": "hithink_sync", "name": "官方 K 校正", "desc": "用官方 dump 校正本地最新 K",
     "entry": "scripts/run_hithink_sync.py", "cli": "py run.py run_hithink_sync {date} --reuse"},
    {"key": "hithink_dump", "name": "官方全量 dump", "desc": "daily-k / 复权因子（10 年）",
     "entry": "scripts/run_hithink_dump.py", "cli": "py run.py run_hithink_dump --kind daily-k --check"},
    {"key": "sectors", "name": "板块映射", "desc": "5,584 只 × 概念/行业/地域（≈6 分钟）",
     "entry": "scripts/run_hithink_sectors.py", "cli": "py run.py run_hithink_sectors"},
    {"key": "ths_concepts", "name": "个股三字段反查", "desc": "概念/地域/三级行业（5657 只）",
     "entry": "scripts/run_ths_concepts.py", "cli": "py run.py run_ths_concepts --workers 3"},
    {"key": "chain", "name": "产业链成分", "desc": "chain_map 标签 → 成分股（THS 优先）",
     "entry": "scripts/run_chain_fetch.py", "cli": "py run.py run_chain_fetch --source hithink"},
    {"key": "index", "name": "基准指数", "desc": "000002/399107/399102/000688/899050",
     "entry": "scripts/legacy/run_review_index.py", "cli": "py run.py review_index"},
]

# ---------------------------------------------------------------------------
# D 层：研究结论 / 文档
# ---------------------------------------------------------------------------
_DOCS: List[Dict[str, Any]] = [
    {"key": "doc_main", "name": "知识底座", "desc": "26 因素体系 + 阈值 + 代码落点",
     "entry": "docs/A股短线交易知识问答.md", "cli": "打开文档"},
    {"key": "doc_plan", "name": "任务模块映射", "desc": "65 项任务 ↔ 模块 ↔ 状态",
     "entry": "docs/任务模块映射表.md", "cli": "打开文档"},
    {"key": "doc_rules", "name": "官方依据", "desc": "三所《交易规则》原文 + 判据对照",
     "entry": "docs/官方依据/", "cli": "打开目录"},
    {"key": "doc_scripts", "name": "复盘脚本说明", "desc": "每条命令 / 每步产物",
     "entry": "docs/复盘脚本说明.md", "cli": "打开文档"},
    {"key": "doc_app", "name": "手机 APP 说明", "desc": "安装 / 界面 / 排查",
     "entry": "docs/手机APP使用说明.md", "cli": "打开文档"},
    {"key": "doc_online", "name": "外网部署", "desc": "GitHub Pages + Cloudflare Tunnel",
     "entry": "docs/外网部署.md", "cli": "打开文档"},
]


def trading_days(limit: int = 30) -> List[str]:
    """最近交易日（倒序）。取自 `pool_history_ths.json`；缺失返回空列表。"""
    try:
        rows = json.load(io.open(POOL_HIST, encoding="utf-8"))
        ds = sorted({str(x.get("date")) for x in rows if x.get("date")}, reverse=True)
        return ds[:max(int(limit), 1)]
    except Exception:  # noqa: BLE001
        return []


def as_json() -> Dict[str, Any]:
    """给 `/api/features` 用：标注每项在手机端是否可一键运行（以 KINDS 为准）。"""
    from src.web.tasks import KINDS

    def pack(items):
        out = []
        for it in items:
            k = it.get("key")
            app_ok = bool(k and k in KINDS)
            label = (KINDS.get(k) or {}).get("label") if k else None
            out.append({**it, "app": app_ok, "label": label or it.get("name")})
        return out

    return {
        "groups": [
            {"key": "review", "name": "复盘", "hint": "手机可一键跑",
             "items": pack(_REVIEW)},
            {"key": "research", "name": "研究 / 因子", "hint": "重任务，电脑端执行",
             "items": pack(_RESEARCH)},
            {"key": "data", "name": "数据运维", "hint": "跑一次管很多天，电脑端执行",
             "items": pack(_DATA)},
            {"key": "docs", "name": "研究结论", "hint": "文档与规范", "items": pack(_DOCS)},
        ],
        "trading_days": trading_days(30),
    }
