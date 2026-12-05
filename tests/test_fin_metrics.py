# -*- coding: utf-8 -*-
"""C1~C4 解析（新浪财务 / 腾讯估值 / THS 解禁与大事）。"""
import io

import pandas as pd

from src.data.fin_metrics import (append_pe_snapshot, parse_sina_fin, parse_tencent_quotes,
                                  parse_ths_events, parse_ths_unlock, pe_percentile)

SINA = """
<table><tr><th>报告期</th><th>2026-09-30</th><th>2026-06-30</th></tr>
<tr><td>净资产收益率(%)</td><td>-3.97</td><td>-2.11</td></tr>
<tr><td>净利润增长率(%)</td><td>-820.84</td><td>--</td></tr>
<tr><td>营业收入增长率(%)</td><td>12.35</td><td>8.10</td></tr>
<tr><td>资产负债率(%)</td><td>60.75</td><td>59.02</td></tr>
<tr><td>摊薄每股收益(元)</td><td>-0.1962</td><td>--</td></tr></table>
"""

def _tencent_line(code="002579", name="中京电子", close="17.82",
                  pe="-101.63", circ="103.97", mktcap="117.55", pb="3.97"):
    f = ["0"] * 60
    f[0], f[1], f[2], f[3] = "51", name, code, close
    f[39], f[44], f[45], f[46] = pe, circ, mktcap, pb
    return "v_sz%s=\"%s\";" % (code, "~".join(f))


TENCENT = _tencent_line()


def test_parse_sina_fin_period_and_values():
    d = parse_sina_fin(SINA)
    assert d["period"] == "2026-09-30"          # 取最近报告期，不是上市日
    assert d["roe"] == -3.97
    assert d["profit_yoy"] == -820.84           # 跳过 '--'
    assert d["debt_ratio"] == 60.75
    assert d["eps"] == -0.1962
    assert "gross_margin" not in d              # 该页没有此指标 → 不臆造


def test_parse_sina_fin_ignores_non_quarter_dates():
    html = "<td>上市日期</td><td>2005-04-08</td><td>2026-09-30</td>" + SINA
    assert parse_sina_fin(html)["period"] == "2026-09-30"


def test_parse_tencent_quotes_fields():
    d = parse_tencent_quotes(TENCENT)
    assert "002579" in d
    v = d["002579"]
    assert v["name"] == "中京电子"
    assert v["close"] == 17.82
    assert v["pe_ttm"] == -101.63
    assert v["mktcap_yi"] == 117.55


def test_parse_ths_unlock_sorted_and_units():
    html = """
    <tr><td>2011-05-06</td><td>9735.00万</td></tr>
    <tr><td>2027-04-21</td><td>4231.03万</td></tr>
    <tr><td>合计</td><td>--</td></tr>"""
    rows = parse_ths_unlock(html)
    assert [r["date"] for r in rows] == ["2011-05-06", "2027-04-21"]
    assert rows[1]["shares_wan"] == 4231.03


def test_pe_snapshot_append_and_override(tmp_path, monkeypatch):
    import src.data.fin_metrics as FM

    def _boom(*a, **k):
        raise RuntimeError("db off")

    monkeypatch.setattr(FM, "_upsert_val_db", _boom)   # 强制走 CSV 回退分支
    p = str(tmp_path / "pe.csv")
    val1 = {"000001": {"pe_ttm": 10.0, "pb": 1.0}, "000002": {"pe_ttm": 20.0, "pb": 2.0}}
    s1 = append_pe_snapshot("20261124", val1, path=p)
    assert s1["n"] == 2 and s1["pe_median"] == 15.0        # 只统计 PE>0，取中位 (10+20)/2
    s2 = append_pe_snapshot("20261125", {"000001": {"pe_ttm": 12.0, "pb": 1.1}}, path=p)
    assert s2["n"] == 1
    # 同日重跑应覆盖，不重复
    append_pe_snapshot("20261125", {"000001": {"pe_ttm": 13.0, "pb": 1.2}}, path=p)
    txt = io.open(p, encoding="utf-8").read().strip().splitlines()
    assert len(txt) == 4                                   # header + 2 只(11-24) + 1 只(11-25)
    assert sum(1 for ln in txt if ln.startswith("20261125,")) == 1
    assert not any("13.0" in ln and ln.startswith("20261124") for ln in txt)


def test_pe_percentile_needs_history(tmp_path, monkeypatch):
    import pandas as pd

    import src.data.fin_metrics as FM

    def _boom(*a, **k):
        raise RuntimeError("db off")

    monkeypatch.setattr(FM, "_upsert_val_db", _boom)
    monkeypatch.setattr("src.data.query.pe_history_df", lambda: pd.DataFrame())
    p = str(tmp_path / "pe.csv")
    for d in ("20261120", "20261121", "20261124"):
        append_pe_snapshot(d, {"000001": {"pe_ttm": 10.0 + int(d[-1]), "pb": 1.0}}, path=p)
    assert pe_percentile(12.5, "20261125", path=p) is None   # 历史 < 5 日 → 不给分位
    for i in range(6):
        append_pe_snapshot("2026111%d" % i, {"000001": {"pe_ttm": 10.0 + i, "pb": 1.0}}, path=p)
    r = pe_percentile(20.0, "20261125", path=p)
    assert r is not None and r["pct"] == 100.0               # 高于所有历史
    assert pe_percentile(1.0, "20261125", path=p)["pct"] == 0.0


def test_parse_ths_events_clean_text():
    html = """
    <tr><td>2026-11-26</td><td>发布公告： 更多&gt;&gt; 《股票交易异常波动公告》</td></tr>
    <tr><td>无日期</td><td>噪音</td></tr>"""
    rows = parse_ths_events(html)
    assert len(rows) == 1
    assert "异常波动" in rows[0]["text"] and "&gt;" not in rows[0]["text"]
    assert "更多>>" not in rows[0]["text"]
