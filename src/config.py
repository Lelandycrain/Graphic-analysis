"""配置加载模块。

读取 config/config.yaml，提供默认值与常量访问。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import yaml

# 项目根目录
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "config.yaml"

# ------------------------------------------------------------------
# 硬编码常量：偏离值基准指数（A股口径，固定写死）
#   偏离值 = 个股区间涨跌幅 - 基准指数区间涨跌幅（同期）
# ------------------------------------------------------------------
DEVIATION_BENCHMARK: Dict[str, str] = {
    "sh_main": "000002",   # 沪市主板 -> 上证A股指数
    "sz_main": "399107",   # 深市主板 -> 深证A股指数
    "bse": "899050",       # 北交所   -> 北证50成份指数
    "chinext": "399102",   # 创业板   -> 创业板综合指数
    "star": "000688",      # 科创板   -> 上证科创板50成份指数
}

BENCHMARK_EXCHANGE: Dict[str, str] = {
    "sh_main": "sh",
    "sz_main": "sz",
    "bse": "bj",
    "chinext": "sz",
    "star": "sh",
}

# 板块中文名
BOARD_NAMES: Dict[str, str] = {
    "sh_main": "沪市主板",
    "sz_main": "深市主板",
    "bse": "北交所",
    "chinext": "创业板",
    "star": "科创板",
    "unknown": "未知",
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "paths": {
        "data_dir": "data",
        "cache_dir": "data/cache",
        "output_dir": "output",
    },
    "data": {
        "request_interval": 0.5,
        "start_date": "20220101",
        "end_date": "",
    },
    "tushare": {"token": ""},
    "deviation_benchmark": dict(DEVIATION_BENCHMARK),
    "benchmark_exchange": dict(BENCHMARK_EXCHANGE),
    "risk": {
        "severe_deviation_10d": 1.00,
        "severe_deviation_30d": 2.00,
        # 兼容旧口径：等效于 warning_levels.orange
        "warning_ratio": 0.80,
        # 预警区四级（doc 12.3.3）：达到阈值的比例
        "warning_levels": {"red": 0.90, "orange": 0.80, "yellow": 0.65},
        # 偏离值计算方法：interval=区间涨跌幅相减（交易所公告口径，默认）/ daily=逐日差值累加（研究对照，低估复利）
        "deviation_method": "interval",
        # 下跌方向同样构成严重异动（doc 12.2：+100%/-50%、+200%/-70%）
        "severe_drop_10d": -0.50,
        "severe_drop_30d": -0.70,
        # 板块差异（官方原文见 docs/官方依据/）：
        #   北交所 5.4.3(二)(三)：10 日 +150%（-60%）、30 日 +300%（-75%）
        #   沪/深主板、创业板、科创板：+100%/-50%、+200%/-70%
        "severe_by_board": {
            "bse": {"up_10d": 1.50, "up_30d": 3.00, "down_10d": -0.60, "down_30d": -0.75},
        },
        # 3 日异动（异常波动）只提示不否决
        "abnormal_deviation_3d": {
            "sh_main": 0.20,
            "sz_main": 0.20,
            "chinext": 0.30,
            "star": 0.30,
            "bse": 0.40,
        },
        "st_abnormal_3d": 0.15,   # 已废弃（2026 修订取消 ST 5%）；保留仅为兼容旧配置
        # 无价格涨跌幅限制（原文：三所 5.4.5「无价格涨跌幅限制的股票不纳入…计算」）
        #   first_days：免涨跌幅限制的交易日数（沪深主板/创业板/科创板前 5 个交易日；北交所仅首日）
        #     —— 原文：上交所 3.3.13 / 深交所 3.3.13 / 北交所 3.3.12（v7.32 沪深主板 1 → 5）
        #   excess_tolerance：数据旁证容差（当日涨跌幅超板块限制 + 该容差 → 判为无限制）
        "no_price_limit": {"first_days": {"sh_main": 5, "sz_main": 5, "chinext": 5,
                                          "star": 5, "bse": 1},
                           "excess_tolerance": 0.005},
        # 换手率异常（原文：上交所 5.4.2(二)/深交所 5.4.3(二)：3 日均换手/前 5 日均换手 ≥30 倍
        #   且 3 日累计换手 ≥20% → 异常波动）。需要 turnover 列；本地缓存多为 None
        "turnover_abnormal": {"ratio": 30.0, "cum": 0.20},
        # 严重异动的第 3 条触发线（doc 12.2，官方原文见 docs/官方依据/原文/）：
        #   沪/深主板：连续 10 个交易日内 **4 次**同向异常波动（上交所 5.4.3(一)、深交所 5.4.4(一)）
        #   创业板：连续 10 个交易日内 **3 次**（深交所 5.4.4(一)）
        #   科创板：连续 10 个交易日内 **3 次**（上交所 6.11(一)）
        #   北交所：**3 次（推断，未取得原文）** —— 见 docs/官方依据/README.md 待补清单
        "severe_abnormal": {"lookback": 10,
                            "times": {"sh_main": 4, "sz_main": 4, "chinext": 3,
                                      "star": 3, "bse": 3}},
        # 次日跌停风险分（doc 12.3.4）
        "limit_down_score": {"warn_10d": 0.85, "warn_30d": 0.85, "block": 0.60, "reduce": 0.40},
        # 四事件排雷（doc 12.1；减持/质押沿用 governance.*，此处只定义解禁与商誉）
        "events": {"unlock_30d": 0.10, "goodwill": 0.30},
        # 盘中/持仓风控（阶段 6；src/risk/in_trade.py）——口径经用户确认：
        #   单日 -20% 停机（计划书）与净值 15%/25%（portfolio.drawdown_scale）并存，取更严；
        #   连亏 3 笔暂停 1 个交易日（doc 14.4-4）；持仓上限含库存股。
        "in_trade": {
            "float_loss_stop": 0.10,
            "daily_halt": -0.20,
            "consecutive_loss": {"n": 3, "pause_days": 1},
            "participation_cap": 0.01,
            "negative_keywords": ["立案", "问询", "关注函", "减持", "违规", "处罚",
                                  "退市", "冻结", "质押爆仓", "业绩预亏", "商誉减值"],
        },
    },
    # 纸面交易（阶段 7；src/paper/paper_broker.py）
    "paper": {"min_fee": 5.0},
    # 信号合成（阶段 4；src/signal/combiner.py / joint_rank.py）
    "signal": {
        "joint_rank": {
            "weights": {"strong": 0.7, "pullback": 0.3},
            "direction": "reverse",
            "min_strong_used": 0.0,
        },
    },
    "pattern": {
        "volume_window": 5,
        "pos_short": 20,
        "pos_long": 60,
        "pct_threshold": 0.005,
        "vol_high": 1.2,
        "vol_low": 0.8,
        "vol_spike": 1.5,
        "upper_shadow_threshold": 0.01,
        "pctile_window": 250,
        "pctile_min_periods": 60,
        "pctile_low": 0.10,
        "pctile_high": 0.95,
        "pos_high": 0.80,
        "pos_low": 0.20,
        "trend_pos_max": 0.70,
        "confirm_window": 3,
    },
    "sector_stage": {
        "retreat_pct": -0.02,
        "retreat_zt_max": 1,
        "rotation_pct_abs": 0.01,
        "rotation_zt_max": 2,
        "rotation_board_max": 1,
        "oscillation_leader_pct": 0.02,
        "oscillation_zt_min": 3,
        "rise_board_min": 3,
        "rise_zt_min": 5,
        "rise_breadth_min": 0.60,
        "start_zt_min": 1,
        "start_zt_max": 3,
        "start_board_max": 2,
        "confirm_days": 3,
    },
    "fundamental": {
        "roe_min": 0.15,
        "cash_to_profit_min": 0.80,
        "debt_ratio_max": 0.60,
        "growth_min": 0.15,
        "cache_dir": "data/cache/fin",
        "start_year": "2021",
        "blowup_window_days": 5,
    },
    # M1 全球流动性与风险偏好（见 docs/因素专项_M1_全球流动性与风险偏好.md）
    "macro": {
        "lookback": 20,
        "dxy_chg_strong": 0.02,      # 20 日美元升值 > 2% 视为收紧
        "us10y_bp_strong": 30.0,     # 20 日美债10Y 上行 > 30bp
        "cny_dep_strong": 0.015,     # 20 日人民币贬值 > 1.5%
        "qvix_high": 25.0,           # QVIX 高于 25 开始扣分
        "qvix_panic": 35.0,          # QVIX >= 35 直接 risk_off
        "cny_dep_panic": 0.025,      # 20 日贬值 >= 2.5% 直接 risk_off
        "us10y_bp_panic": 50.0,      # 20 日上行 >= 50bp 直接 risk_off
        "qvix_jump": 5.0,            # 5 日跳升 >= 5 且汇率/美元走弱 -> 至少 caution
        "weights": {"dxy": 0.30, "us10y": 0.30, "cny": 0.20, "qvix": 0.20},
        # 实测校准（2026-11-21；200 只/1627 事件 与 600 只/5522 事件，2019–2023）：
        #   risk_off 打板 T+1 期望 -2.19% ~ -3.50%，胜率 33%~38%（p=0.003）-> 强证据，压到 0.2
        #   caution  打板 T+1 期望 +3.63%（600只样本，p=0.003）：**不降反升** -> 不缩减、不限模式
        #   neutral  无稳定方向（T+1 略好、T+3/T+5 略差）-> 1.0
        "cap_mult": {"risk_on": 1.0, "neutral": 1.0, "caution": 1.0, "risk_off": 0.2},
    },
    # E 层：事件与黑天鹅（覆盖层，见 docs/因素专项_M1_全球流动性与风险偏好.md §11）
    "events": {
        "calendar_path": "data/macro/events.csv",
        "before_days": 1,             # 事件前 N 天进入提示（隔夜敞口）
        "after_days": 0,
        # 实测分位（2019–2023）：QVIX 1 日 p99=+4.21、5 日 p99=+10.05、人民币 1 日 p99=+0.66%
        "qvix_1d_major": 4.0,
        "qvix_5d_major": 10.0,
        "qvix_5d_crisis": 15.0,
        # 绝对水平（只用跳变抓不到危机：2020-02-03 单日 QVIX 就 32.5）
        "qvix_level_major": 30.0,
        "qvix_level_crisis": 38.0,
        "cny_1d_major": 0.006,
        "us10y_1d_relief_bp": -15.0,  # 避险买债（如 2023-03-10 硅谷银行 -23bp）
        "cap_mult": {"none": 1.0, "euphoria": 1.0, "minor": 1.0, "major": 1.0, "crisis": 0.2},
    },
    # M3 交易制度硬约束（见 docs/因素专项_M3_政策与交易制度.md）
    "rules": {
        "t_plus": 1,                       # 股票 T+1（ETF/可转债在代码里按品种放开）
        "lot_size": 100,                   # 买入最小 100 股整数倍
        "stamp_duty": 0.0005,              # 2023-08-28 起卖出单边 0.05%
        "st_buy_daily_limit": 500000,      # ST 单日单只买入上限
        "new_listing_free_days": {         # 新股上市前 N 个交易日无涨跌幅限制
            "sh_main": 5, "sz_main": 5, "chinext": 5, "star": 5, "bse": 1,
        },
        "permissions": [],                 # 已开通板块：chinext / star / bse
    },
    "policy": {
        "policy_path": "data/macro/policy.csv",
        "half_life_days": 20,              # 政策效应半衰期（自然日）[可调参数]
        "lookback_days": 30,               # 日报展示的"近期事件"窗口
    },
    # M4 经济与盈利周期（见 docs/因素专项_M4_经济与盈利周期.md）
    "econ": {
        "pmi_mid": 50.0,                   # PMI 荣枯线
        "trend_window": 3,                 # 趋势窗口（月）
        # 公布滞后（自然日）：统计期末 + lag = 可用日（消除未来函数）
        "release_lag_days": {"pmi": 1, "ppi": 12, "ind": 12, "gdp": 20},
        # 持有期提示（交易日）：仅"提示"，不强制；由 cluster 检验稳健的差异驱动
        "hold_hint_days": {"recovery": 5, "expansion": 3, "slowdown": 2, "contraction": 3},
    },
    # M5 时间日历（见 docs/因素专项_M5_时间日历.md）
    "calendar": {
        "cache_path": "data/cache/trade_dates.pkl",
        "pre_holiday_days": 2,             # 长假前 N 个交易日进入提示
        "post_holiday_days": 1,            # 长假后 N 个交易日提示
        "disclosure_warn_days": 5,         # 距财报截止 <= N 个交易日 => 扎堆期
        "futures_expiry_weekday": 4, "futures_expiry_nth": 3,     # 第三个周五
        "option_expiry_weekday": 2, "option_expiry_nth": 4,       # 第四个周三
        "rebalance_months": [6, 12], "rebalance_weekday": 4, "rebalance_nth": 2,
    },
    # I1 产业景气与供需（见 docs/因素专项_I1_产业景气与供需.md）
    "industry": {
        "cache_dir": "data/cache",
        "mom_short": 20, "mom_long": 60,       # 价格动量窗口（期货交易日）
        "inv_window": 260,                      # 库存分位窗口（周频≈5 年 / 日频≈1 年）
        "inv_chg_win": 20,                      # 库存变化窗口
        "mom_thr": 0.05,                        # "价格强"阈值（20 日涨幅）
        "inv_low": 0.30, "inv_mid": 0.50, "inv_high": 0.80,   # 库存分位阈值
    },
    # I2 产业趋势阶段（见 docs/因素专项_I2_产业趋势阶段.md）
    "trend": {
        "cache_dir": "data/cache",
        "threshold_s1": 0.05,      # 导入期 <5%
        "threshold_s2": 0.20,      # 加速期 5%~20%
        "threshold_s3": 0.50,      # 渗透中 20%~50%；>50% 成熟
        "attention_hot": 2.5,      # 拥挤阈值（敏感性：2.0 处无效，2.2~3.0 单调变差）
        "attention_cold": 0.5,     # 冷清阈值（**无稳定证据**，仅作展示）
    },
    # I3 估值与拥挤度（见 docs/因素专项_I3_估值与拥挤度.md）
    "valuation": {
        "cache_dir": "data/cache",
        "window": 60,              # 分位窗口（月频 = 5 年）
        "very_low": 0.10, "low": 0.30, "high": 0.70, "very_high": 0.90,
        "margin_window": 250,      # 杠杆分位窗口（日频 = 1 年）
        "margin_growth_win": 20,
    },
    # I5 板块宽度与梯队（见 docs/因素专项_I5_板块宽度与梯队.md）
    "breadth": {
        "narrow": 0.40,            # 上涨占比 <40% 宽度窄
        "wide": 0.60,              # >=60% 普涨
        "euphoric": 0.75,          # >=75% 极好
        "zt_euphoric": 80,         # 或涨停家数 >=80 也算极好
    },
    # I6 增量资金（见 docs/因素专项_I6_增量资金.md）
    #   两融归 I3（杠杆拥挤度），本层只做 新发基金 / 宽基ETF / 北向（历史）
    "capital_flow": {
        "cache_dir": "data/cache",
        "etf_in": 0.02,            # 宽基ETF月度份额 +2% -> 一票流入
        "etf_out": -0.02,          # -2% -> 一票流出
        "fund_pct_high": 0.70,     # 新发基金 3 月合计分位 >=70% -> 一票流入
        "fund_pct_low": 0.30,
        "stale_days": 45,          # ETF/北向 采样点超过 45 天 -> 判为过期，不参与投票
    },
    # C3 个股估值与安全边际（见 docs/因素专项_C3_估值与安全边际.md）
    #   I3 做市场级（无效），C3 做个股自身历史分位（均值回归，机制不同）
    "stock_valuation": {
        "cache_dir": "data/cache/valuation",
        "window": 750,             # 3 年滚动分位（日频）
        "very_cheap": 0.10, "cheap": 0.30, "high": 0.70, "very_high": 0.90,
    },
    # C4 治理与股东回报（见 docs/因素专项_C4_治理与股东回报.md）
    #   口径为[规则]，未经回测；事件数据（减持/回购）本机接口不可用
    "governance": {
        "cache_dir": "data/cache/governance",
        "pledge_watch": 0.50,      # 质押占总股本 >=50% -> watch
        "pledge_block": 0.70,      # >=70% -> block
        "reduction_big": 0.02,     # 减持 >=2% -> block
    },
    # X4 仓位与风险预算（见 docs/因素专项_X4_仓位与风险预算.md）
    "risk_budget": {
        "max_single": 0.30,           # 单票上限（30%）
        "max_risk_per_trade": 0.01,   # 单笔风险上限（1% 资金）
    },
    # M2 国内货币与信用条件（见 docs/因素专项_M2_国内货币与信用.md）
    "credit": {
        "lookback": 20,
        "fr007_bp_2": 30.0,          # FR007 20 日 +30bp -> 2 分
        "fr007_bp_1": 15.0,
        "fr007_high": 2.5,           # 绝对水平 >= 2.5% 再加 1 分
        "m1_m2_gap_2": -5.0,         # M1−M2 剪刀差 <= -5pct -> 2 分
        "m1_m2_gap_1": -2.0,
        "m2_yoy_2": 7.0,             # M2 同比 <= 7% -> 2 分（中枢已下移到 7~9%）
        "m2_yoy_1": 9.0,
        "tsf_yoy_2": -5.0,           # 社融 12M 滚动同比（3 期平滑）<= -5% -> 2 分
        "tsf_yoy_1": 0.0,
        # 实测校准（2026-11-21，见 M2 专项 §10）：
        #   tight 对涨停次日 T+1 不显著（p=0.118）、T+3 反而显著更好（p=0.006）
        #   credit_crunch T+1 显著更好（+0.50%，p=0.016）但 T+3 显著更差（−0.98%，p=0.010）
        #   -> 两者都**不该砍仓位**：改"缩短持有期"（credit_crunch 最多 2 日）
        "cap_mult": {"easy": 1.0, "neutral": 1.0, "tight": 1.0, "credit_crunch": 1.0},
        "max_hold_days": {"credit_crunch": 2},
    },
    "sentiment": {
        "limit_up_down_ratio_strong": 3.0,
        "limit_up_down_ratio_weak": 0.5,
        "max_board_high": 6,
        "max_board_low": 2,
        "zhaban_rate_high": 0.40,
        "zhaban_rate_low": 0.20,
        "premium_strong": 0.05,
        "premium_weak": -0.02,
        # 情绪温度（分位数口径，见 docs/短线收益率因素与分析框架.md F1）
        "temperature": {
            "window": 60,
            "min_periods": 20,
            "delta_lookback": 3,
            "weights": {
                "zt_count": 25,
                "max_board": 20,
                "prev_zt_premium": 20,
                "zhaban_rate": 15,
                "limit_up_down_ratio": 10,
                "damian_ratio": 10,
            },
            "ice_max": 20,
            "repair_max": 45,
            "divergence_min": 55,
            "fermentation_max": 70,
            "climax_min": 80,
            "zhaban_rate_climax": 0.20,
            "zhaban_rate_fermentation": 0.30,
            "retreat_max": 45,
            "retreat_drop": -10,
        },
        # 情绪拐点信号（doc 7.7）
        "turning_point": {"zt_bottom_max": 20, "zt_streak": 3,
                          "board_top": 7, "zhaban_top": 0.35},
    },
    "selection": {
        "min_pct_chg_5d": 0.10,
        "min_turnover": 0.05,
        "max_turnover": 0.35,
        "min_amount": 2.0e8,
        "max_float_mktcap": 3.0e10,
        "new_high_window": 60,
        "ma_periods": [5, 10, 20, 30, 60, 90, 120, 250],
        # 选股综合打分权重（自动归一化）。
        # 注意：v3 因子检验显示动量/换手/成交额类在 1~5 日为负 IC，
        # 这里的先验权重只保证"可配置、可审计"，方向性重构需单独回测。
        "weights": {"technical": 0.5, "leader": 0.3, "sector": 0.2},
    },
    "position": {
        "total_capital": 1000000,
        "max_single_position": 0.30,
        "max_positions": 4,
        "stop_loss_pct": 0.05,
        "max_loss_per_trade": 0.02,
        # 单一参数源：5 档仓位（992 分位口径，实盘/回测共用）
        "bucket_cap": {1: 0.20, 2: 0.30, 3: 0.50, 4: 0.70, 5: 0.80},
        # 6 阶段（温度口径，仅作为无 THS 数据时的本地替代）
        "cycle_cap": {
            "ice": 0.20,
            "repair": 0.30,
            "fermentation": 0.70,
            "climax": 0.80,
            "divergence": 0.40,
            "retreat": 0.00,
        },
    },
    # C6 地位：首板质量分档（把"首板"拆成 低位/中位/高位·反包）
    "status": {
        "first_board": {"pos_high": 0.80, "pos_mid": 0.50, "pct20_hot": 0.50,
                        "lu20_hot": 3, "hist_board_hot": 2, "dev_warn_ratio": 0.80},
    },
    # 强势股 11 因子评分（doc 13.2；缺失项自动剔除并归一）
    "strong_score": {
        "open_threshold": 60,
        # raw=原分（越高越强）/ reverse=反向分（100−原分）；实测三期 IC 均为负 → 默认 reverse
        "direction": "reverse",
        "weights": {"A1": 0.15, "A2": 0.15, "A3": 0.10, "A4": 0.15, "A5": 0.10,
                    "A6": 0.10, "A7": 0.05, "A8": 0.05, "A9": 0.05, "A10": 0.05, "A11": 0.05},
        "vol_high": 1.2,
        "pct_5d_cap": 0.20,
        "seal_ratio_cap": 0.02,
        "turnover_band": [0.05, 0.20],
        "popularity_rank_max": 100,
        "grade": {"S": 80, "A": 60, "B": 40},
        "theme_purity": {"industry": 1.0, "industry_chain": 1.0, "concept_tech": 0.8,
                         "concept_policy": 0.6, "concept_science": 0.25,
                         "name_meme": 0.0, "unknown": 0.5},
    },
    # 板块综合强度分（sec_strength_score / sec_counter_score）
    "sector_score": {
        "weights": {"rs_5d": 0.40, "pct_chg_5d": 0.30,
                    "volume_change_5d": 0.20, "max_drawdown_20d": 0.10},
        "counter_w_rs": 0.6,
        "counter_w_pct": 0.4,
    },
    # 买点补充：缩量回踩不破（G4）
    "entry": {"vol_pullback": {"ma_window": 5, "vol_low": 0.8, "touch_tol": 0.01}},
    # 三账户隔离（doc 1.6.4）
    "accounts": {
        "split": {"core": 0.60, "swing": 0.30, "emotion": 0.10},
        "allow_transfer": False,
    },
    "backtest": {
        "commission_rate": 0.00025,
        "stamp_duty": 0.0005,
        "slippage": 0.001,
        "limit_up_pct": {
            "sh_main": 0.10,
            "sz_main": 0.10,
            "chinext": 0.20,
            "star": 0.20,
            "bse": 0.30,
        },
    },
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """递归合并字典，override 覆盖 base。"""
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config(path: str | Path | None = None) -> Dict[str, Any]:
    """加载配置，与默认值深度合并后返回。"""
    config_path = Path(path) if path else DEFAULT_CONFIG_PATH
    config = dict(DEFAULT_CONFIG)
    if config_path.exists():
        with open(config_path, "r", encoding="utf-8") as f:
            user_config = yaml.safe_load(f) or {}
        config = _deep_merge(config, user_config)
    return config


# 模块级默认可直接导入
CONFIG: Dict[str, Any] = load_config()
