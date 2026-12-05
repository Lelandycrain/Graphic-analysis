# -*- coding: utf-8 -*-
"""同花顺官方金融数据 API 客户端（包；拆分自单文件 hithink.py）。

对外保持原 API：  from src.data import hithink as H;  H.limit_up_pool(...)
新增端点（期货/期权/基金/资讯补充）在各自子模块，见 futures / options / fund_info。
"""
from __future__ import annotations

from ._client import (
    BASE, KEY_ENV, UA, TZ, HithinkUnavailable, HithinkError,
    api_key, enabled, to_thscode, to_ticker, _ms, _ymd, _key_file, get, ping,
)
from .meta import ticker_search, tickers_list, all_a_share_codes, trading_days
from .prices import (
    snapshot, history, history_batch, index_snapshot,
    index_history, index_history_batch, valuations,
)
from .index import index_catalog, index_constituents, sector_memberships
from .pools import (
    limit_up_pool, limit_down_pool, limit_break_pool,
    limit_up_ladder, limit_up_statistics,
)
from .dragon_tiger import (
    dragon_tiger, dragon_tiger_institution,
    dragon_tiger_department, dragon_tiger_department_history,
)
from .hot_anomaly import (
    hot_stock_list, skyrocket_list, hot_stock_history, hot_stock_rank_trend,
    anomaly_analysis_stock, anomaly_analysis_list, abnormal_monitor,
    auction_snapshot, auction_benchmark, auction_opportunities,
    auction_opportunity_dates,
)
from .financials import financials, financials_batch, financial_indicators
from .ipo import ipo_calendar
from .news import (
    news_flash, news_seq_from_url, news_detail_by_url,
    news_article_detail, news_anomaly_analysis,
    news_flash_refresh, notice_detail, stock_timeline_list, topic_hot_list,
)
from .dump import dump_url, dump_meta
from .fund import fund_snapshot
from .corporate_actions import adjustment_factors
from .hk_ipo import application_list, calendar_list, issue_detail
from . import futures, options   # 期货/期权：同名函数(varieties_list等)经子模块访问 H.futures.xxx / H.options.xxx
from . import fund_info, fund_mgr   # 基金全量：H.fund_info.xxx / H.fund_mgr.xxx（配合 H.fund_snapshot）

__all__ = [
    "HithinkUnavailable", "HithinkError", "api_key", "enabled", "to_thscode",
    "to_ticker", "get", "ping",
    "ticker_search", "tickers_list", "all_a_share_codes", "trading_days",
    "snapshot", "history", "history_batch", "index_snapshot",
    "index_history", "index_history_batch", "valuations",
    "index_catalog", "index_constituents", "sector_memberships",
    "limit_up_pool", "limit_down_pool", "limit_break_pool",
    "limit_up_ladder", "limit_up_statistics",
    "dragon_tiger", "dragon_tiger_institution",
    "dragon_tiger_department", "dragon_tiger_department_history",
    "hot_stock_list", "skyrocket_list", "hot_stock_history", "hot_stock_rank_trend",
    "anomaly_analysis_stock", "anomaly_analysis_list", "abnormal_monitor",
    "auction_snapshot", "auction_benchmark", "auction_opportunities",
    "financials", "financials_batch", "financial_indicators",
    "ipo_calendar",
    "news_flash", "news_seq_from_url", "news_detail_by_url",
    "news_article_detail", "news_anomaly_analysis",
    "dump_url", "dump_meta", "fund_snapshot",
    "auction_opportunity_dates",
    "news_flash_refresh", "notice_detail", "stock_timeline_list", "topic_hot_list",
    "adjustment_factors", "application_list", "calendar_list", "issue_detail",
    "futures", "options", "fund_info", "fund_mgr",
]
