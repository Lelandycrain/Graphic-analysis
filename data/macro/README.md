# data/macro —— 宏观/事件「手工层」数据（M1 / M3 / M6 / I2 用）

自动源取不到的少量读数，人工维护成 CSV 放在这里。**除 `manual.csv` 外都在库内**，
每条都有代码在读，改完即生效（无需重建索引）。

| 文件 | 谁在读 | 列 | 说明 |
|---|---|---|---|
| `events.csv` | `src/factors/events.py` | `date,type,severity,note` | M6 事件日历（政策/会议/外部冲击），用于事件压力与模式白名单 |
| `policy.csv` | `src/factors/policy.py` | `date,grade,target,direction,note` | M3 政策定级（利好/利空、力度、指向板块） |
| `nev_penetration_history.csv` | `src/factors/trend_stage.py` | `month,nev_pct,source,note` | I2 新能源车渗透率历史（手工补 2019 年前，S 曲线六阶段判定） |
| `manual.csv`（**本文件不入库**，由使用者自建） | `src/factors/macro.py` | `date,dxy,vix` | M1 的美元指数 DXY / VIX；缺省时程序自动跳过并标注「缺 DXY」 |

## 为什么有手工层

M1 的 4 个读数里，**美债 10Y / 人民币中间价 / QVIX** 可由 akshare 自动取（Tier A）；
**美元指数 DXY 与美股 VIX 没有稳定免费源**（东财 `push2` 限流、新浪键值不对），所以走手工层。

## manual.csv 格式与怎么填（每天 1 分钟）

```csv
date,dxy,vix
2026-11-18,106.42,16.8
2026-11-19,106.55,17.2
2026-11-20,106.31,16.5
```

- `date`：YYYY-MM-DD（当日收盘/最新值即可）
- `dxy`：美元指数收盘
- `vix`：CBOE VIX 收盘（可选；缺列不影响）

同花顺 APP 搜 `美元指数`、`VIX`（或 `恐慌指数`），把收盘值抄进 CSV 最后一行即可。
不填也能跑：M1 会用「人民币 20 日变化」作 DXY 的高相关代理，并在 `reasons` 里标注「缺 DXY」。

## 校验

```bash
py -m pytest tests/test_events.py tests/test_core.py -q
```
