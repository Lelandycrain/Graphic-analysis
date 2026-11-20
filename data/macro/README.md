# data/macro —— M1 手工数据层（Tier B）

M1 的 4 个读数里，**美债 10Y / 人民币中间价 / QVIX** 可由 akshare 自动取（Tier A）。
**美元指数 DXY 与美股 VIX 没有稳定免费源**（东财 push2 限流、新浪键值不对），因此走手工层。

## 文件格式

`data/macro/manual.csv`（**本文件不入库**，由使用者自己维护；缺失时程序自动跳过）：

```csv
date,dxy,vix
2026-11-18,106.42,16.8
2026-11-19,106.55,17.2
2026-11-20,106.31,16.5
```

- `date`：YYYY-MM-DD（当日收盘/最新值即可）
- `dxy`：美元指数收盘
- `vix`：CBOE VIX 收盘（可选；缺列不影响）

## 怎么填（每天 1 分钟）

同花顺 APP 搜索 `美元指数`、`VIX`（或 `恐慌指数`），把收盘值抄进 CSV 最后一行即可。
不填也能跑：M1 会用「人民币 20 日变化」作 DXY 的高相关代理，并在 `reasons` 里标注"缺 DXY"。

## 谁读这个文件

`src/factors/macro.py: load_manual_panel()` → 与 Tier A 面板按日期外连接（outer join）。
