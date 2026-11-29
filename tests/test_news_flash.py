# -*- coding: utf-8 -*-
"""官方快讯入库 + 涨停原因交叉（v7.16）：纯函数测试（离线）。"""
import json

from src.factors import news_flash as NF


def test_split_reasons_dedup_and_stopwords():
    c = NF.split_reasons([
        "存储设备集采+算力服务+国企",
        "算力租赁+华为昇腾",
        "回购+业绩增长",           # 全是停用词 → 不计
    ])
    assert c["算力服务"] == 1 and c["算力租赁"] == 1
    assert "国企" not in c and "回购" not in c and "业绩增长" not in c
    assert all(len(k) >= 2 for k in c)


def test_split_reasons_separators():
    c = NF.split_reasons(["人形机器人｜减速器、丝杠"], drop_stop=False)
    assert set(c) >= {"人形机器人", "减速器", "丝杠"}


def test_match_scores_by_length_and_count():
    kws = NF.split_reasons(["人形机器人+人形机器人+算力"], drop_stop=False)
    items = [
        {"id": "1", "title": "优必选发布新一代人形机器人", "create_time_ms": 2},
        {"id": "2", "title": "某公司拿地", "create_time_ms": 3},
        {"id": "3", "title": "算力订单大增", "create_time_ms": 1},
    ]
    m = NF.match(items, kws, limit=5)
    assert [x["id"] for x in m][0] == "1"          # 「人形机器人」×2 加权最高
    assert "2" not in [x["id"] for x in m]        # 不命中
    assert m[0]["hits"][0].startswith("人形机器人×2")


def test_format_lines_empty_and_hit():
    assert "无命中" in "\n".join(NF.format_lines([], 10, 5))
    m = NF.match([{"id": "1", "title": "人形机器人新品", "create_time_ms": 1}],
                 NF.split_reasons(["人形机器人"], drop_stop=False))
    txt = "\n".join(NF.format_lines(m, 10, 5))
    assert "命中 1 条" in txt and "人形机器人×1" in txt


def test_match_by_stock_picks_best_per_stock():
    """按股票交叉：每只票只贴自己命中最好的那条；不命中的票不出现。"""
    items = [
        {"id": "n1", "title": "优必选发布人形机器人 Walker S3", "create_time_ms": 2},
        {"id": "n2", "title": "算力订单大增，算力租赁需求旺", "create_time_ms": 3},
        {"id": "n3", "title": "公司获批土地", "create_time_ms": 1},
    ]
    stocks = [
        {"code": "002579", "name": "中京电子", "reason": "人形机器人+高阶HDI"},
        {"code": "603960", "name": "克来机电", "reason": "算力租赁+工业机器人"},
        {"code": "600000", "name": "浦发银行", "reason": "国企+回购"},     # 全是停用词
    ]
    m = NF.match_by_stock(stocks, items, max_per=1)
    assert set(m) == {"002579", "603960"}
    assert m["002579"][0]["title"].startswith("优必选")
    assert m["603960"][0]["title"].startswith("算力订单")
    assert len(m["002579"]) == 1


def test_match_by_stock_max_per_and_dedup():
    """max_per 生效；同一条新闻被两个词命中只出现一次。"""
    items = [
        {"id": "n1", "title": "人形机器人 与 谐波减速器 双双放量", "create_time_ms": 2},
        {"id": "n2", "title": "人形机器人再获订单", "create_time_ms": 1},
    ]
    stocks = [{"code": "002164", "name": "宁波东力", "reason": "人形机器人+谐波减速器"}]
    m = NF.match_by_stock(stocks, items, max_per=2)
    rows = m["002164"]
    assert len(rows) == 2
    assert len({r["id"] for r in rows}) == 2          # 去重
    assert rows[0]["id"] == "n1"                       # 双词命中排第一
    assert len(rows[0]["hits"]) == 2


def test_match_by_stock_idf_downweights_generic_words():
    """IDF 降权：板块级词（覆盖 >share_soft）得分被压；具体词胜出。"""
    items = [
        {"id": "g", "title": "机器人板块集体走强", "create_time_ms": 2},
        {"id": "s", "title": "人形机器人再获订单", "create_time_ms": 1},
    ]
    # 10 只票里 9 只都含 “机器人板块” → 覆盖 90% → 降权
    stocks = [{"code": "%06d" % (100000 + i), "reason": "机器人板块+算力"} for i in range(9)]
    stocks.append({"code": "300001", "reason": "机器人板块+人形机器人"})
    m = NF.match_by_stock(stocks, items, min_len=4, share_soft=0.30)
    # 300001 应优先贴具体词那条（人形机器人 score 更高）
    assert m["300001"][0]["id"] == "s"
    # 其余只含泛词的票，得分应被降权（< 未降权时的 4+1=5）
    assert m["100000"][0]["score"] < 5


def test_match_by_stock_strict_max_share_drops_words():
    """max_share 严格模式：覆盖超阈值的词直接不参与。"""
    items = [{"id": "g", "title": "机器人板块走强", "create_time_ms": 1}]
    stocks = [{"code": "%06d" % (200000 + i), "reason": "机器人板块"} for i in range(5)]
    stocks.append({"code": "300002", "reason": "机器人板块"})
    assert NF.match_by_stock(stocks, items, min_len=4, max_share=0.30) == {}
    assert NF.match_by_stock(stocks, items, min_len=4, max_share=1.0) != {}


def test_match_by_stock_empty_inputs():
    assert NF.match_by_stock([], [{"id": "1", "title": "x"}]) == {}
    assert NF.match_by_stock([{"code": "600519", "reason": "白酒"}], []) == {}


def test_save_and_load_daily_dedup(tmp_path, monkeypatch):
    monkeypatch.setattr(NF, "NEWS_DIR", str(tmp_path))
    items = [{"id": "a", "title": "t1"}, {"id": "b", "title": "t2"}]
    msg = NF.save_daily(items, "20261127")
    assert "新增 2" in msg
    msg2 = NF.save_daily(items + [{"id": "c", "title": "t3"}], "20261127")
    assert "新增 1" in msg2 and "累计 3" in msg2
    got = NF.load_daily("20261127")
    assert {x["id"] for x in got} == {"a", "b", "c"}
    assert NF.load_daily("20260101") == []


def test_collect_paginates_with_seq(monkeypatch):
    """用假 H.news_flash 验证：按「末条 seq」翻页、按 id 去重、min_ms 提前停。"""
    import src.data.hithink as H

    pages = {
        "0": [{"id": "1", "seq": "s1", "create_time_ms": 300},
              {"id": "2", "seq": "s2", "create_time_ms": 200}],
        "s2": [{"id": "3", "seq": "s3", "create_time_ms": 100},
               {"id": "2", "seq": "s2", "create_time_ms": 200}],   # 重复
    }
    monkeypatch.setattr(H, "news_flash", lambda tag, seq="0": pages.get(seq, []))
    got = NF.collect((21103,), max_pages=3)
    assert [x["id"] for x in got] == ["1", "2", "3"]      # 降序 + 去重
    assert all(x["_tag"] == 21103 for x in got)

    got2 = NF.collect((21103,), max_pages=3, min_ms=150)
    assert [x["id"] for x in got2] == ["1", "2"]          # 早于 150 的不再翻
