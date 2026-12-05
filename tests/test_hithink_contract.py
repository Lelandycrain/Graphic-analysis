# -*- coding: utf-8 -*-
"""同花顺官方 API **契约测试**（v7.01）。

目的：把 docs/同花顺金融数据 API 文档/llms-full.txt 里的「路径 + 参数名」锁进测试，
      防止再次凭记忆写错（旧版就写错过 5 处）。
      全部离线运行：monkeypatch `H.get` 捕获 path/params，不需要 API Key。
"""
import importlib

import pytest

from src.data import hithink as H

# 注意：financials / dragon_tiger 在包里「模块名=函数名」，直接 import 拿到的是函数；
# 用 importlib 取真正的子模块对象，patch 才能命中。
_MOD_NAMES = ("_client", "meta", "prices", "index", "pools", "dragon_tiger",
              "hot_anomaly", "financials", "ipo", "news", "dump", "fund")
_MODS = [importlib.import_module("src.data.hithink." + n) for n in _MOD_NAMES]
_client = _MODS[0]


def _patch_get(monkeypatch, fake):
    """拆包后 get 分散到各子模块：逐个 patch（业务函数按定义模块查全局 get）。"""
    for m in _MODS:
        if hasattr(m, "get"):
            monkeypatch.setattr(m, "get", fake)


@pytest.fixture
def cap(monkeypatch):
    """捕获 get() 调用；box["data"] 为下次返回的 data。"""
    calls = []
    box = {"data": {}}

    def fake_get(path, params=None, **kw):
        calls.append((path, dict(params or {})))
        return box["data"]

    _patch_get(monkeypatch, fake_get)
    return calls, box


def test_thscode_mapping():
    assert H.to_thscode("600519") == "600519.SH"
    assert H.to_thscode("000001") == "000001.SZ"
    assert H.to_thscode("300033") == "300033.SZ"
    assert H.to_thscode("688981") == "688981.SH"
    assert H.to_thscode("830799") == "830799.BJ"
    assert H.to_thscode("886042.TI") == "886042.TI"      # 板块指数原样
    assert H.to_thscode("886042.ti") == "886042.TI"
    assert H.to_ticker("600519.SH") == "600519"


def test_date_helpers():
    assert H._ms("20261127") == H._ms("2026-11-27")
    assert H._ms("20261127", end=True) - H._ms("20261127") == 86400000
    assert H._ymd("20261127") == "2026-11-27"


def test_no_key_raises_unavailable(monkeypatch):
    """既没环境变量、也没有 Key 文件 → 抛 HithinkUnavailable（调用方回退抓取）。"""
    monkeypatch.delenv(H.KEY_ENV, raising=False)
    monkeypatch.setattr(_client, "_key_file", lambda: "")
    with pytest.raises(H.HithinkUnavailable):
        H.get("/api/a-share/prices/snapshot", {"thscodes": "600519.SH"})


def test_key_file_fallback(monkeypatch, tmp_path):
    """环境变量为空时从 Key 文件读取（支持 BOM、去引号）。"""
    monkeypatch.delenv(H.KEY_ENV, raising=False)
    p = tmp_path / ".hithink_key"
    p.write_bytes("\ufeffsk-test-123\n".encode("utf-8"))
    monkeypatch.setenv("HITHINK_FINANCE_API_KEY_FILE", str(p))
    assert H.api_key() == "sk-test-123"


def test_permission_error_flag():
    assert H.HithinkError(2003, "forbidden").is_permission is True
    assert H.HithinkError(2001, "no key").is_permission is False
    assert H.HithinkError(4001, "rate").is_rate_limited is True


def test_limit_up_pool_contract(cap):
    calls, box = cap
    box["data"] = {"item": [{"ticker": "600519"}], "pagination": {"total": 1}}
    H.limit_up_pool("20261127")
    path, p = calls[0]
    assert path == "/api/a-share/special-data/limit-up-pool"
    assert p["date_ms"] == H._ms("20261127")
    assert p["page"] == 1 and 1 <= p["size"] <= 200
    assert p["sort_field"] == "limit_up_time" and p["sort_dir"] == "desc"


def test_break_pool_sort_field(cap):
    calls, box = cap
    box["data"] = {"item": [], "pagination": {}}
    H.limit_break_pool("20261127")
    assert calls[0][0] == "/api/a-share/special-data/limit-break-pool"
    assert calls[0][1]["sort_field"] == "open_times"          # 文档白名单值


def test_down_pool_sort_field(cap):
    calls, box = cap
    box["data"] = {"item": [], "pagination": {}}
    H.limit_down_pool("20261127")
    assert calls[0][1]["sort_field"] == "last_limit_time"


def test_statistics_uses_ymd_date_not_ms(cap):
    """涨停统计的 date 是 yyyy-MM-dd 字符串，不是 date_ms。"""
    calls, box = cap
    box["data"] = {"seal_rate": 0.5}
    r = H.limit_up_statistics("20261127")
    path, p = calls[0]
    assert path == "/api/a-share/special-data/limit-up-statistics"
    assert p == {"date": "2026-11-27"}
    assert r["seal_rate"] == 0.5


def test_dragon_tiger_date_and_board_type(cap):
    calls, box = cap
    box["data"] = {"stock_items": [{"ticker": "002407"}], "hot_money_items": []}
    d = H.dragon_tiger("20261127", "org")
    path, p = calls[0]
    assert path == "/api/a-share/special-data/dragon-tiger-list"
    assert p == {"board_type": "org", "date": "2026-11-27"}   # 无 page/size
    assert d["stock_items"][0]["ticker"] == "002407"
def test_hot_stock_no_date_no_paging(cap):
    calls, box = cap
    box["data"] = {"item": [{"ticker": "600519"}]}
    H.hot_stock_list("hour", 50)
    path, p = calls[0]
    assert path == "/api/a-share/special-data/hot-stock-list"
    assert p == {"period": "hour", "limit": 50}               # 不带 date/page


def test_hot_stock_history_uses_date(cap):
    calls, box = cap
    box["data"] = {"item": []}
    H.hot_stock_history("20261127")
    assert calls[0][1] == {"date": "2026-11-27"}


def test_index_constituents_param_is_thscode(cap):
    calls, box = cap
    box["data"] = {"item": [{"ticker": "600519"}]}
    H.index_constituents("886042.ti")
    path, p = calls[0]
    assert path == "/api/a-share-index/constituents/ths-stock-list"
    assert p == {"thscode": "886042.TI"}                      # 参数名 thscode
    assert "index_code" not in p


def test_sector_memberships_batches_100(cap):
    calls, box = cap
    box["data"] = {"item": []}
    codes = ["%06d" % i for i in range(1, 151)]               # 150 只 → 2 批
    H.sector_memberships(codes, "industry")
    assert len(calls) == 2
    for path, p in calls:
        assert path == "/api/a-share-index/constituents/ths-index-list-by-stock"
        assert p["type"] == "industry"
        assert len(p["thscode"].split(",")) <= 100


def test_sector_memberships_parses_group(cap):
    calls, box = cap
    box["data"] = {"item": [{"thscode": "600519.SH",
                             "index_list": [{"thscode": "881273.TI", "name": "白酒",
                                             "type": "industry"}]}]}
    out = H.sector_memberships(["600519"])
    assert out["600519"][0]["name"] == "白酒"


def test_financial_indicators_needs_report(cap):
    calls, box = cap
    box["data"] = {"abilities": []}
    H.financial_indicators("300033", "2025-1")
    path, p = calls[0]
    assert path == "/api/a-share/financials/indicators"
    assert p == {"thscode": "300033.SZ", "report": "2025-1"}
    assert "limit" not in p


def test_financials_limit_vs_window_exclusive(cap):
    calls, box = cap
    box["data"] = {"item": []}
    H.financials("income", "600519", limit=4)
    _, p1 = calls[0]
    assert p1["limit"] == 4 and "start" not in p1 and "end" not in p1

    calls.clear()
    H.financials("income", "600519", start="20230101", end="20241231")
    _, p2 = calls[0]
    assert "start" in p2 and "end" in p2 and "limit" not in p2   # 互斥


def test_financials_batch_path_and_size(cap):
    calls, box = cap
    box["data"] = {"item": []}
    H.financials_batch("cashflow", ["600519", "000001", "000002"], limit=2)
    path, p = calls[0]
    assert path == "/api/a-share/financials/cash-flow-statements-batch"
    assert len(p["thscodes"].split(",")) == 3 and p["limit"] == 2


def test_valuations_keys(cap):
    calls, box = cap
    box["data"] = {"item": [{"thscode": "600519.SH", "ticker": "600519", "pe_ttm": 21.3}]}
    out = H.valuations(["600519"])
    assert calls[0][0] == "/api/a-share/valuations/snapshot"
    assert calls[0][1] == {"thscodes": "600519.SH"}
    assert out["600519"]["pe_ttm"] == 21.3


def test_news_flash_types(cap):
    calls, box = cap
    box["data"] = {"items": [{"id": "1"}]}
    H.news_flash(21103, "0")
    path, p = calls[0]
    assert path == "/api/news/flash/list"
    assert p == {"tag_id": 21103, "seq": "0"}                 # tag_id 是 int，seq 是 str


def test_news_seq_from_url():
    assert H.news_seq_from_url(
        "https://news.10jqka.com.cn/20261129/683d16369137264068f.shtml"
    ) == "683d16369137264068f"
    assert H.news_seq_from_url("https://x/y/abc.html") == "abc"
    assert H.news_seq_from_url("https://x/y/abc") == "abc"


def test_news_detail_by_url_contract(cap):
    calls, box = cap
    box["data"] = {"title": "t", "content": "<p>c</p>"}
    H.news_detail_by_url("https://news.10jqka.com.cn/20261129/deadbeef.shtml")
    path, p = calls[0]
    assert path == "/api/news/article/detail"
    assert p == {"client_type": "WEB", "encoded_seq": "deadbeef"}


def test_news_anomaly_uses_date_strings(cap):
    calls, box = cap
    box["data"] = {"items": []}
    H.news_anomaly_analysis("20261117", "20261127")
    assert calls[0][1] == {"begin_date": "2026-11-17", "end_date": "2026-11-27"}


def test_auction_snapshot_stage(cap):
    calls, box = cap
    box["data"] = {"item": [{"ticker": "600519"}]}
    H.auction_snapshot(["600519"], "live")
    path, p = calls[0]
    assert path == "/api/a-share/auction/snapshot"
    assert p["stage"] == "live" and p["thscodes"] == "600519.SH"


def test_abnormal_monitor_paging_stops_on_has_next(cap, monkeypatch):
    calls = []
    seq = [{"item": [{"thscode": "600825.SH"}], "pagination": {"has_next": True}},
           {"item": [{"thscode": "002148.SZ"}], "pagination": {"has_next": False}}]

    def fake_get(path, params=None, **kw):
        calls.append((path, dict(params or {})))
        return seq[len(calls) - 1]

    _patch_get(monkeypatch, fake_get)
    rows = H.abnormal_monitor("current", 30)
    assert [r["thscode"] for r in rows] == ["600825.SH", "002148.SZ"]
    assert [c[1]["page"] for c in calls] == [1, 2]
    assert calls[0][0] == "/api/a-share/special-data/abnormal-monitor-list"


def test_dump_url_kind_whitelist(cap):
    with pytest.raises(ValueError):
        H.dump_url("nope")


def test_dump_url_extracts_any_known_key(cap):
    calls, box = cap
    box["data"] = {"download_url": "https://example/x.parquet?sig=1"}
    assert H.dump_url("daily-k").startswith("https://example/")
    assert calls[0][0] == "/api/dump/market-dumps/daily-k/download-url"


def test_dump_meta_masks_url(cap):
    calls, box = cap
    box["data"] = {"presigned_url": "https://example/" + "x" * 100}
    m = H.dump_meta("daily-k-10d")
    assert m["presigned_url"].startswith("<url len=")          # 不泄露签名


def test_ipo_calendar_contract(cap):
    calls, box = cap
    box["data"] = {"market": "bj", "status": "subscribable",
                   "item": [{"ticker": "920285", "issue_price": 20.3,
                             "listing_date": None}]}
    rows = H.ipo_calendar("bj", "subscribable")
    path, p = calls[0]
    assert path == "/api/a-share/ipo/calendar-list"
    assert p == {"market": "bj", "status": "subscribable"}      # 必填、无分页参数
    assert rows[0]["issue_price"] == 20.3
    assert rows[0]["listing_date"] is None                      # null 原样保留


def test_ipo_calendar_validates_enums():
    for bad in (("sz", "subscribable"), ("bj", "done"), ("", "upcoming")):
        with pytest.raises(ValueError):
            H.ipo_calendar(*bad)


def test_department_classic_record_contract(cap):
    calls, box = cap
    box["data"] = {"department_id": "Q1", "classic_record": None}
    H.dragon_tiger_department("Q1")
    assert calls[0] == (
        "/api/a-share/special-data/dragon-tiger-department-classic-record",
        {"department_id": "Q1"})
    with pytest.raises(ValueError):
        H.dragon_tiger_department("")


def test_department_history_size_cap_and_paging(monkeypatch):
    calls = []
    seq = [{"item": [{"thscode": "600408.SH"}], "pagination": {"has_next": True}},
           {"item": [{"thscode": "600409.SH"}], "pagination": {"has_next": False}}]

    def fake_get(path, params=None, **kw):
        calls.append((path, dict(params or {})))
        return seq[len(calls) - 1]

    _patch_get(monkeypatch, fake_get)
    rows = H.dragon_tiger_department_history(
        "Q1", size=99, max_pages=5, min_net_buy_amount=5_000_000)
    assert [r["thscode"] for r in rows] == ["600408.SH", "600409.SH"]
    assert [c[1]["page"] for c in calls] == [1, 2]
    assert all(c[1]["size"] == 30 for c in calls)                # 上限 30
    assert calls[0][1]["min_net_buy_amount"] == 5_000_000        # 档位透传
    assert calls[0][0] == "/api/a-share/special-data/dragon-tiger-department-history"


def test_department_history_rejects_bad_amount():
    with pytest.raises(ValueError):
        H.dragon_tiger_department_history("Q1", min_net_buy_amount=12345)

