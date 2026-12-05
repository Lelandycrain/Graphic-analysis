"""短线量化模型入口。

用法:
    python main.py demo                     # 离线合成数据自检（无需联网）
    python main.py report --date 20240102   # 联网生成某日信号报告
    python main.py backtest                 # 用演示数据跑回测
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date

import numpy as np
import pandas as pd

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("main")


def _make_daily(seed: int, n: int = 120, drift: float = 0.0, vol: float = 0.02,
                start_price: float = 10.0) -> pd.DataFrame:
    """合成日线，schema 与真实数据一致。"""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(end=date.today(), periods=n)
    rets = rng.normal(drift, vol, n)
    close = start_price * np.cumprod(1 + rets)
    open_ = close * (1 + rng.normal(0, 0.005, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.01, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.01, n)))
    volume = rng.integers(1_000_000, 5_000_000, n).astype(float)
    amount = volume * close
    pct = pd.Series(close).pct_change().fillna(0).values * 100
    turnover = rng.uniform(0.03, 0.15, n)
    return pd.DataFrame({
        "date": dates, "open": open_, "high": high, "low": low, "close": close,
        "volume": volume, "amount": amount, "pct_chg": pct, "turnover": turnover,
    })


def _fake_zt_pool() -> pd.DataFrame:
    return pd.DataFrame({
        "代码": ["600000", "000001", "300750", "002594"],
        "名称": ["浦发银行", "平安银行", "宁德时代", "比亚迪"],
        "连板数": [3, 2, 4, 1],
        "封板资金": [3e8, 1.5e8, 5e8, 6e7],
        "首次封板时间": ["092500", "093500", "092500", "104500"],
        "炸板次数": [0, 1, 0, 2],
        "所属行业": ["银行", "银行", "新能源", "新能源"],
        "涨跌幅": [10.0, 10.0, 20.0, 10.0],
    })


def _build_demo_data():
    strong = _make_daily(seed=1, drift=0.012, vol=0.025)   # 强势
    weak = _make_daily(seed=2, drift=-0.002, vol=0.02)    # 弱势
    rocket = _make_daily(seed=3, drift=0.05, vol=0.03)    # 暴涨（易触发异动）
    index = _make_daily(seed=9, drift=0.001, vol=0.01)    # 指数
    return {"600000": strong, "000001": weak, "300750": rocket}, index


def cmd_demo(args):
    from src.factors.leader import rank_leaders
    from src.factors.risk_filter import check_severe_deviation
    from src.factors.technical import technical_score
    from src.strategy.entry_exit import generate_entry_signal

    data, index = _build_demo_data()
    print("\n=== 技术面 ===")
    for code, df in data.items():
        sc = technical_score(df)
        print(f"{code}: 技术分={sc['score']} details={sc['details']}")

    print("\n=== 严重异动检查 ===")
    for code, df in data.items():
        r = check_severe_deviation(code, df, index)
        print(f"{code} 板块={r['board_name']} 基准={r['benchmark']} "
              f"10日偏离={r['dev10']} 30日偏离={r['dev30']} level={r['level']}")

    print("\n=== 龙头梯队 ===")
    ladder = rank_leaders(_fake_zt_pool())
    print(ladder[["code", "name", "board_count", "role", "leader_score"]].to_string(index=False))

    print("\n=== 入场信号 ===")
    for code, df in data.items():
        print(f"{code}: {generate_entry_signal(df)}")

    print("\n=== 回测 ===")
    _run_demo_backtest(data, index)


def cmd_backtest(args):
    data, _index = _build_demo_data()
    _run_demo_backtest(data, _index)


def _run_demo_backtest(data, index):
    from src.backtest.engine import BacktestEngine
    from src.output.visualize import plot_equity_curve

    strong = data["600000"]
    dates = list(strong["date"])
    signals = []
    if len(dates) > 30:
        signals.append({"date": dates[25], "code": "600000", "action": "buy"})
        signals.append({"date": dates[30], "code": "600000", "action": "sell"})
    if len(dates) > 50:
        signals.append({"date": dates[45], "code": "300750", "action": "buy"})
        signals.append({"date": dates[50], "code": "300750", "action": "sell"})
    sig = pd.DataFrame(signals)

    cycles = pd.DataFrame({
        "date": pd.bdate_range(end=date.today(), periods=len(strong)),
        "cycle": ["fermentation"] * len(strong),
    })
    result = BacktestEngine().run(data, sig, daily_cycle=cycles)
    print("绩效:", result.metrics)
    path = plot_equity_curve(result.equity_curve, "output/demo_equity.png")
    print("净值曲线:", path)
    return result


def cmd_report(args):
    from src.data.fetcher import DataFetcher
    from src.output.signal_report import DailySignalGenerator, save_report

    fetcher = DataFetcher()
    date_str = args.date or fetcher.get_latest_trade_date()
    gen = DailySignalGenerator(fetcher)
    report = gen.generate(date_str, top_n=args.top_n, max_universe=args.max_universe)
    print(DailySignalGenerator.format_report(report))
    out = f"output/report_{date_str}.txt"
    save_report(report, out)
    print(f"\n报告已保存: {out}")


def _fmt_metrics(m: dict) -> str:
    """单行绩效摘要，便于 optimistic / executable 并排比较。"""
    return (
        f"收益 {m.get('total_return', 0.0):+.2%} | 年化 {m.get('annual_return', 0.0):+.2%} | "
        f"回撤 {m.get('max_drawdown', 0.0):.2%} | 夏普 {m.get('sharpe', 0.0):.2f} | "
        f"胜率 {m.get('win_rate', 0.0):.2%} | PF {m.get('profit_factor', 0.0):.2f} | "
        f"交易 {int(m.get('n_trades', 0))} | 均持 {m.get('avg_hold_days', 0.0):.2f}天"
    )


def _load_daily_map(args):
    """按清单（可等距抽样）加载缓存日线，返回 (daily_map, codes)。"""
    from pathlib import Path

    from src.data.bulk import BulkDownloader

    manifest = Path(args.manifest)
    if not manifest.exists():
        print(f"找不到股票池清单: {manifest}（请先生成缓存与清单）")
        return None
    codes = [c.strip() for c in manifest.read_text(encoding="utf-8").splitlines() if c.strip()]
    if args.limit and args.limit > 0:
        if getattr(args, "sample", False) and len(codes) > args.limit:
            step = len(codes) / float(args.limit)
            codes = [codes[int(i * step)] for i in range(args.limit)]
        else:
            codes = codes[: args.limit]
    bd = BulkDownloader(start_date=args.start, end_date=args.end, max_workers=1)
    daily_map = {c: bd.load_cached(c) for c in codes}
    daily_map = {c: d for c, d in daily_map.items() if d is not None and not d.empty}
    return daily_map, codes


def cmd_backtest_real(args):
    """真实日 K 回测（读取股票池缓存清单）。"""
    import json

    import pandas as pd

    from src.backtest.replay import run_replay, run_replay_compare
    from src.output.visualize import plot_equity_curve

    loaded = _load_daily_map(args)
    if loaded is None:
        return 1
    daily_map, codes = loaded
    print(f"加载 {len(daily_map)} 只日线 | 情绪口径={args.cycle_mode} | 执行假设={args.exec_mode} | "
          f"止损模式={args.stop_mode} | 仓位源={args.cap_source}")

    cap_series = None
    state_by_date = None
    if args.cap_source == "ths" or args.signal_mode == "entry":
        from pathlib import Path as _Path

        ths_path = _Path("output/ths_hist.csv")
        if not ths_path.exists():
            print("缺少 output/ths_hist.csv，请先运行: py main.py ths-download --start-year 2022")
            return 1
        ths_panel = pd.read_csv(ths_path)
        if args.cap_source == "ths":
            from src.research.overlay import build_ths_cap

            cap_series = build_ths_cap(ths_panel, mode=args.cap_mode)
            print(f"[cap] THS 仓位: {len(cap_series)} 天 | 均值 {cap_series['cap'].mean():.2f} | "
                  f"模式 {args.cap_mode}")
        if args.signal_mode == "entry":
            from src.strategy.entry_scan import state_from_992

            state_by_date = state_from_992(ths_panel)
            print(f"[entry] 情绪状态: {len(state_by_date)} 天 | "
                  f"分布 {state_by_date.value_counts().to_dict()}")

    if args.validate and args.validate > 0:
        from src.data.validate import quality_verdict, validate_sample

        print(f"[质检] 抽样 {args.validate} 只做 新浪×东财 交叉校验 ...")
        vdf = validate_sample(codes, args.start, args.end, sample_n=args.validate)
        v = quality_verdict(vdf)
        print("[质检]", v)
        if not v.get("passed"):
            if args.strict:
                print("质检未通过，终止回测（--strict）")
                return 2
            print("质检未通过，仅告警，继续回测")

    entry_gap = None
    if args.entry_gap:
        try:
            lo, hi = [float(x) for x in args.entry_gap.split(",")]
            entry_gap = (lo / 100.0, hi / 100.0)
            print(f"[entry] 弱转强高开区间: {lo:.1f}%~{hi:.1f}%")
        except ValueError:
            print("--entry-gap 格式应为 3,5")
            return 1

    common = dict(
        top_k=args.top_k, min_board=args.min_board, max_hold_days=args.hold,
        stop_loss_pct=args.stop_loss, take_profit_pct=args.take_profit,
        cycle_mode=args.cycle_mode, stop_mode=args.stop_mode,
        atr_k=args.atr_k, tp_r=args.tp_r, time_stop_days=args.time_stop,
        cap_series=cap_series, signal_mode=args.signal_mode,
        state_by_date=state_by_date, entry_gap=entry_gap,
        state_gate=not args.entry_no_state_gate,
    )
    if args.exec_mode == "both":
        res = run_replay_compare(daily_map, **common)
    else:
        res = run_replay(
            daily_map, block_limit_up_buy=(args.exec_mode == "executable"), **common
        )
    if res is None:
        print("回测无数据")
        return 1

    # 情绪阶段分布：验证 F1 分位数重标定是否解决了 repair 一家独大
    sentiment = res["sentiment"]
    if "cycle" in sentiment.columns:
        print("[情绪阶段分布]", sentiment["cycle"].value_counts().to_dict())
    if args.cycle_mode == "temperature" and "cycle_legacy" in sentiment.columns:
        print("[对照·固定阈值]", sentiment["cycle_legacy"].value_counts().to_dict())
    if "temperature" in sentiment.columns:
        print(f"[情绪温度] 均值 {sentiment['temperature'].mean():.1f} | "
              f"最新 {sentiment['temperature'].iloc[-1]:.1f} "
              f"(ΔT {sentiment['temperature_delta'].iloc[-1]})")

    if args.exec_mode == "both":
        variants = res["variants"]
        print("\n=== 执行假设对比（同一信号集）===")
        for name, label in (("optimistic", "乐观(v1口径：收盘买封板)"),
                            ("executable", "可成交(封板视为买不进)")):
            print(f"  {label}: {_fmt_metrics(variants[name].metrics)}")
        print(f"  执行偏差(可成交-乐观): {res['execution_gap']:+.2%}"
              f"  → {'乐观假设高估收益' if res['execution_gap'] < 0 else '无显著影响'}")
        bench = res.get("benchmark") or {}
        if bench.get("total_return") is not None:
            ex = res.get("excess") or {}
            print(f"  基准(同池等权买入持有): {bench['total_return']:+.2%} | "
                  f"{pd.Timestamp(bench['start']).date()}~{pd.Timestamp(bench['end']).date()} | "
                  f"{bench.get('n_stocks', 0)}只")
            print(f"  超额: 乐观 {ex.get('optimistic', 0.0):+.2%} | "
                  f"可成交 {ex.get('executable', 0.0):+.2%}")
        cmp_df = pd.DataFrame([
            {"variant": name, **r.metrics} for name, r in variants.items()
        ])
        cmp_df.to_csv(f"output/backtest_real_exec_compare_{args.cycle_mode}.csv",
                      index=False, encoding="utf-8-sig")
        r = variants["executable"]
    else:
        r = res["result"]
        print("绩效:", json.dumps(r.metrics, ensure_ascii=False, indent=2))

    out_png = plot_equity_curve(r.equity_curve, "output/backtest_real_equity.png")
    r.trades.to_csv("output/backtest_real_trades.csv", index=False, encoding="utf-8-sig")
    sentiment.to_csv("output/backtest_real_sentiment.csv", index=False, encoding="utf-8-sig")
    print("净值曲线:", out_png)
    print("信号数:", len(res["signals"]), "成交数:", len(r.trades))
    return 0


def cmd_tune_exit(args):
    """F3 参数平台扫描：固定止损 vs ATR 止损 × R 倍数止盈（同一批信号，可成交口径）。"""
    import pandas as pd

    from src.backtest.engine import BacktestEngine
    from src.backtest.replay import _prepare_replay, equal_weight_benchmark

    loaded = _load_daily_map(args)
    if loaded is None:
        return 1
    daily_map, _codes = loaded
    print(f"加载 {len(daily_map)} 只日线 | 情绪口径={args.cycle_mode} | 执行=可成交")

    prep = _prepare_replay(daily_map, top_k=args.top_k, min_board=args.min_board,
                           cycle_mode=args.cycle_mode)
    if prep is None:
        print("回测无数据")
        return 1

    bench = equal_weight_benchmark(daily_map)
    bench_ret = float(bench.get("total_return", 0.0)) if bench else 0.0
    if bench:
        print(f"基准(同池等权买入持有): {bench_ret:+.2%}")

    grid = []
    for stop in (0.03, 0.05, 0.07):
        for r in (1.5, 2.0, 3.0):
            grid.append({"stop_mode": "fixed", "stop_loss_pct": stop,
                         "take_profit_pct": round(stop * r, 4), "atr_k": 0.0, "tp_r": r})
    for k in (1.5, 2.0, 2.5):
        for r in (1.5, 2.0, 3.0):
            grid.append({"stop_mode": "atr", "stop_loss_pct": 0.05,
                         "take_profit_pct": 0.10, "atr_k": k, "tp_r": r})

    rows = []
    for i, g in enumerate(grid, 1):
        eng = BacktestEngine()
        r = eng.run(
            price_data=daily_map, signals=prep["signals"], daily_cycle=prep["cycle_frame"],
            max_hold_days=args.hold, stop_loss_pct=g["stop_loss_pct"],
            take_profit_pct=g["take_profit_pct"], stop_mode=g["stop_mode"],
            atr_k=g["atr_k"] or 2.0, tp_r=g["tp_r"], time_stop_days=args.time_stop,
            block_limit_up_buy=True,
        )
        m = r.metrics
        rows.append({
            "stop_mode": g["stop_mode"], "atr_k": g["atr_k"], "tp_r": g["tp_r"],
            "stop_loss_pct": g["stop_loss_pct"], "take_profit_pct": g["take_profit_pct"],
            "time_stop_days": args.time_stop,
            "total_return": m["total_return"], "annual_return": m["annual_return"],
            "max_drawdown": m["max_drawdown"], "sharpe": m["sharpe"],
            "win_rate": m["win_rate"], "profit_factor": m["profit_factor"],
            "n_trades": m["n_trades"], "avg_hold_days": m["avg_hold_days"],
            "excess": m["total_return"] - bench_ret,
        })
        print(f"  [{i}/{len(grid)}] {g['stop_mode']:5s} k={g['atr_k']:.1f} {g['tp_r']:.1f}R "
              f"-> {m['total_return']:+.2%} (回撤 {m['max_drawdown']:.2%}, "
              f"交易 {int(m['n_trades'])})", flush=True)

    df = pd.DataFrame(rows).sort_values("total_return", ascending=False)
    out = "output/tune_exit.csv"
    df.to_csv(out, index=False, encoding="utf-8-sig")
    print("\n=== 参数扫描 Top 8（按可成交收益）===")
    cols = ["stop_mode", "atr_k", "tp_r", "total_return", "max_drawdown",
            "sharpe", "win_rate", "profit_factor", "n_trades", "excess"]
    print(df.head(8)[cols].to_string(index=False))
    print(f"\n明细: {out}  （参数平台：邻域内仍为正才算稳健，单点最优不可信）")
    return 0


def cmd_factor_ic(args):
    """F4/F5 因子检验：Rank IC + 分层收益（同日均值超额）。"""
    from src.research.factor_ic import (
        add_excess_forward,
        build_factor_panel,
        ic_summary,
        layer_table,
    )

    loaded = _load_daily_map(args)
    if loaded is None:
        return 1
    daily_map, _codes = loaded
    print(f"加载 {len(daily_map)} 只 | 构建因子面板 ...")
    panel = build_factor_panel(daily_map, min_rows=args.min_rows)
    if panel.empty:
        print("因子面板为空（样本不足）")
        return 1
    panel = add_excess_forward(panel, (1, 3, 5))
    print(f"面板行数 {len(panel)} | 交易日 {panel['date'].nunique()}")

    ic = ic_summary(panel, horizons=(1, 3, 5), min_n=max(10, args.min_n))
    layers = layer_table(panel, horizon=args.horizon)
    if ic.empty:
        print("IC 无法计算（横截面样本不足）")
        return 1

    ic.to_csv("output/factor_ic.csv", index=False, encoding="utf-8-sig")
    layers.to_csv("output/factor_layers.csv", index=False, encoding="utf-8-sig")

    print("\n=== Rank IC（标签=同日均值超额收益）===")
    print(ic.to_string(index=False))
    if not layers.empty:
        print(f"\n=== 分层平均超额（未来 {args.horizon} 日；q1 最低、q5 最高）===")
        print(layers.to_string(index=False))
    print("\n明细: output/factor_ic.csv / output/factor_layers.csv")
    print("判读：|mean_ic| > 0.02 且 |t| > 2 才算有效；分层必须单调，否则视为噪声。")
    return 0


def cmd_factor_sign(args):
    """因子方向体检：IC + 分层单调性 → 正向/反向/无效，并给出是否保留。"""
    from src.research.factor_ic import add_excess_forward, build_factor_panel
    from src.research.factor_sign import sign_study, summarize_by_factor

    loaded = _load_daily_map(args)
    if loaded is None:
        return 1
    daily_map, _codes = loaded
    print(f"加载 {len(daily_map)} 只 | 构建因子面板 ...")
    panel = build_factor_panel(daily_map, min_rows=args.min_rows)
    if panel.empty:
        print("因子面板为空（样本不足）")
        return 1
    horizons = tuple(int(h) for h in str(args.horizons).split(",") if str(h).strip())
    panel = add_excess_forward(panel, horizons)
    print(f"面板行数 {len(panel)} | 交易日 {panel['date'].nunique()}")

    study = sign_study(panel, horizons=horizons, min_n=max(10, args.min_n), q=args.q)
    if study.empty:
        print("IC 无法计算（横截面样本不足）")
        return 1
    summary = summarize_by_factor(study)

    study.to_csv("output/factor_sign.csv", index=False, encoding="utf-8-sig")
    summary.to_csv("output/factor_sign_summary.csv", index=False, encoding="utf-8-sig")

    print("\n=== 因子方向体检（逐周期）===")
    print(study.to_string(index=False))
    print("\n=== 跨周期汇总（一致性越高越可信）===")
    print(summary.to_string(index=False))
    print("\n明细: output/factor_sign.csv / output/factor_sign_summary.csv")
    print("判读：|mean_ic|>0.02 且 |t|>2 才算有效；direction=反向 时打分必须取负号。")
    return 0


def cmd_macro_study(args):
    """M1 分档验证：regime 是否解释「涨停次日溢价」与「市场次日收益」。"""
    from src.factors.macro import fetch_macro_panel

    loaded = _load_daily_map(args)
    if loaded is None:
        return 1
    daily_map, _codes = loaded
    horizons = tuple(int(h) for h in str(args.horizons).split(",") if str(h).strip())

    print(f"加载 {len(daily_map)} 只 | 拉取 M1 面板 {args.start}~{args.end} ...")
    panel = fetch_macro_panel(start_date=args.start, end_date=args.end)
    if panel is None or panel.empty:
        print("M1 面板为空（网络/限流）；可手工维护 data/macro/manual.csv 后再跑")
        return 1
    print(f"M1 面板: {panel.index.min():%Y-%m-%d} ~ {panel.index.max():%Y-%m-%d} | 列={list(panel.columns)}")

    from src.research.macro_regime_study import run_study

    res = run_study(daily_map, panel, horizons=horizons, shift_bars=args.shift,
                    n_perm=max(200, int(args.perm)))
    print("regime 天数:", res["regime_counts"])
    print(f"涨停事件: {res['event_count']}")

    frames = []
    for h in horizons:
        perf = res["performance"].get(h)
        if perf is None or perf.empty:
            continue
        print(f"\n=== T+{h} 涨停次日（按 M1 分档；regime 已滞后 {args.shift} 日）===")
        print(perf.to_string(index=False))
        print("结论:", res["verdicts"][h])
        frames.append(perf.assign(horizon=h))

    if not res["market_stats"].empty:
        print("\n=== 全样本等权日收益（按 M1 分档）===")
        print(res["market_stats"].to_string(index=False))

    out = args.out or "output/macro_study.csv"
    import os
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    if frames:
        import pandas as pd
        pd.concat(frames, ignore_index=True).to_csv(out, index=False, encoding="utf-8-sig")
        print(f"\n明细: {out}")
        print(f"市场分档: {out.replace('.csv', '_market.csv')}")
        if not res["market_stats"].empty:
            res["market_stats"].to_csv(out.replace(".csv", "_market.csv"),
                                       index=False, encoding="utf-8-sig")
    return 0


def cmd_walk_forward(args):
    """F10 样本外：滚动训练/测试，训练段选出场参数、测试段评估。"""
    import json

    from src.backtest.walkforward import walk_forward_exit

    loaded = _load_daily_map(args)
    if loaded is None:
        return 1
    daily_map, _codes = loaded
    print(f"加载 {len(daily_map)} 只 | 训练 {args.train_months}M / 测试 {args.test_months}M / "
          f"步长 {args.step_months}M | 情绪={args.cycle_mode}")

    df, summary = walk_forward_exit(
        daily_map,
        train_months=args.train_months, test_months=args.test_months,
        step_months=args.step_months, max_hold_days=args.hold,
        top_k=args.top_k, min_board=args.min_board,
        cycle_mode=args.cycle_mode, block_limit_up_buy=True,
    )
    if df is None or df.empty:
        print("窗口不足，无法做 walk-forward（需要更长历史）")
        return 1

    df.to_csv("output/walkforward.csv", index=False, encoding="utf-8-sig")
    cols = ["train_start", "train_end", "test_start", "test_end", "best_param",
            "oos_return", "oos_excess", "oos_sharpe", "oos_trades", "baseline_return", "benchmark"]
    print("\n=== Walk-forward 明细（可成交口径）===")
    print(df[cols].to_string(index=False))
    print("\n=== 汇总 ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("\n明细: output/walkforward.csv")
    print("判读：pos_excess_ratio = 样本外正超额窗口比例（KPI > 60%）；参数过度集中=不稳定。")
    return 0


def cmd_emotion_check(args):
    """F1 验证：情绪阶段 → 次日赚钱效应（阶段单调性检验）。"""
    import pandas as pd

    from src.factors.sentiment import stage_performance

    path = args.sentiment
    df = pd.read_csv(path)

    # 默认用分位温度口径（F1 当前默认）；legacy 则直接用 CSV 里的固定阈值 cycle
    if args.mode == "temperature":
        from src.factors.sentiment import attach_temperature, classify_cycle_temperature

        df = attach_temperature(df)
        df["cycle"] = [classify_cycle_temperature(r) for _, r in df.iterrows()]

    table = stage_performance(df)
    if table.empty:
        print("情绪面板为空或缺少必要列（至少需要 date/cycle 或温度指标）")
        return 1

    print(f"面板: {path} | 交易日 {len(df)} | 口径={args.mode}")
    print("\n=== 情绪阶段 → 次日赚钱效应 ===")
    print(table.to_string(index=False))

    attrs = table.attrs
    print("\n单调链:", " > ".join(attrs.get("monotonic_chain", [])))
    print("实测值:", attrs.get("monotonic_values"))
    print("是否单调:", attrs.get("monotonic_ok"))
    if "spearman_T_premium" in attrs:
        print(f"温度(t-1) 与次日溢价的秩相关: {attrs['spearman_T_premium']}")
    table.to_csv("output/emotion_stages.csv", index=False, encoding="utf-8-sig")
    print("\n明细: output/emotion_stages.csv")
    return 0


def cmd_emotion_ths(args):
    """F1 实战：由同花顺 3~4 个读数生成仓位与打板权限，并追加历史。"""
    import os

    import pandas as pd

    from src.factors.ths_proxy import ths_gate

    g = ths_gate(args.daban, args.zhaban, zt=args.zt, extreme=args.extreme)
    date_str = args.date or pd.Timestamp.today().strftime("%Y-%m-%d")

    print("=== 同花顺代理面板（F1）===")
    print(f"883992 昨日非ST打板 : {g['daban']:+.2f}%")
    print(f"883987 昨日非ST炸板 : {g['zhaban']:+.2f}%")
    if g["zt"] is not None:
        print(f"883986 昨日非ST涨停 : {g['zt']:+.2f}%   -> 一字溢价 {g['yizi_premium']:+.2f}pp")
    if g["extreme"] is not None:
        print(f"883404 情绪指数     : {g['extreme']:+.2f}%")
    print(f"打板赔率            : {g['board_odds']:+.2f}pp")
    print("-" * 44)
    print(f"状态: {g['stage']}（{g['stage_label']}） | cap {g['cap']:.2f} | "
          f"允许打板: {'是' if g['allow_daban'] else '否'} | 仓位系数 {g['size_factor']:.1f}")
    for n in g["notes"]:
        print(f"  · {n}")

    row = {"date": date_str}
    row.update({k: v for k, v in g.items() if k != "notes"})
    row["notes"] = "；".join(g["notes"])
    out = args.out
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    header = not os.path.exists(out)
    pd.DataFrame([row]).to_csv(out, mode="a", header=header, index=False, encoding="utf-8-sig")
    print(f"\n已追加: {out}")
    return 0


def cmd_emotion_cycle(args):
    """F1 周期诊断：ACF / 频谱 / 正弦上限 / 状态停留 / AR 样本外 / 次日区间。"""
    import pandas as pd

    from src.research.cycle_model import cycle_report, markov

    df = pd.read_csv(args.series)
    if args.column not in df.columns:
        print(f"列不存在: {args.column}，可选: {[c for c in df.columns][:15]}")
        return 1
    s = pd.to_numeric(df[args.column], errors="coerce").dropna()
    rep = cycle_report(s, p=args.ar_order)

    print(f"序列: {args.column} | n={rep['n']}")
    print("\n=== 自相关 ACF ===")
    ac = rep["acf"]
    print(", ".join(f"lag{k}={v:+.3f}" for k, v in list(ac.items())[:10]))

    print("\n=== 频谱主周期（功率占比越高越像钟表）===")
    for r in rep["spectrum"]:
        print(f"  {r['period_days']:>6.1f} 天   {r['power_share']:.2%}")
    print(f"  最佳单正弦: 周期 {rep['sine']['period_days']:.1f} 天, 解释方差 {rep['sine']['r2']:.2%}")

    if args.stage_column and args.stage_column in df.columns:
        order = {k: i for i, k in enumerate(sorted(df[args.stage_column].dropna().unique()))}
        st = df[args.stage_column].map(order).dropna().astype(int)
        mk = markov(st)
        print("\n=== 状态转移 ===")
        print("对角线: " + ", ".join(f"{v:.2f}" for v in mk["matrix"].diagonal()))
        print("期望停留(天): " + ", ".join(f"{v:.1f}" for v in mk["dwell"]))

    ar = rep["ar"]
    print(f"\n=== AR({args.ar_order}) 样本外（{ar['n_test']} 天）===")
    print(f"  R2: AR={ar['r2_ar']:+.4f} | 均值基线={ar['r2_mean']:+.4f}")
    print(f"  MAE: AR={ar['mae_ar']:.3f} | 均值={ar['mae_mean']:.3f} | 系数={ar['phi']}")

    fc = rep["forecast"]
    print("\n=== 次日区间（均值±1σ，仅用于仓位，不用于方向）===")
    print(f"  {fc['next']:+.2f}  [{fc['low']:+.2f}, {fc['high']:+.2f}]  (σ={fc['sigma']:.2f})")
    print("\n判读：正弦解释 <10% = 没有可用周期；AR OOS R2 <0.05 = 次日不可预测。")
    return 0


def cmd_ths_download(args):
    """下载同花顺 883xxx 指数日线并合成面板（本地缓存，增量可复用）。"""
    from src.data.ths_index import build_ths_panel, scale_check

    codes = [c.strip() for c in args.codes.split(",") if c.strip()]
    end_year = args.end_year or None
    panel = build_ths_panel(codes, start_year=args.start_year,
                            end_year=end_year, out=args.out,
                            repair=getattr(args, "repair", False))
    if panel.empty:
        print("未取到数据（检查代码或网络）")
        return 1
    print(f"面板: {len(panel)} 行 × {len(panel.columns) - 1} 个指数 | "
          f"{panel['date'].min().date()} ~ {panel['date'].max().date()}")
    cov = scale_check(panel)
    if not cov.empty:
        print("\n覆盖率 / 量级校验（reliable=日均与复刻锚点同量级）：")
        print(cov.to_string(index=False))
    print(f"\n输出: {args.out}\n名称: output/ths_names.json\n质量: output/ths_quality.json")
    return 0


def cmd_ths_stock_fill(args):
    """用同花顺补个股日线（只补缺口）：逐票下载 → 缓存 → 报告。"""
    from src.data.ths_stock import fetch_stock_daily

    codes = [c.strip() for c in str(args.codes or "").split(",") if c.strip()]
    if not codes and args.codes_file:
        from pathlib import Path

        p = Path(args.codes_file)
        if p.exists():
            codes = [x.strip() for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    if not codes:
        print("请用 --codes 或 --codes-file 指定要补的股票")
        return 1
    if args.limit:
        codes = codes[: int(args.limit)]

    end_year = args.end_year or None
    ok, empty = [], []
    for i, c in enumerate(codes, 1):
        df = fetch_stock_daily(c, start_year=args.start_year, end_year=end_year,
                               sleep=float(args.sleep))
        if df.empty:
            empty.append(c)
            print(f"[{i}/{len(codes)}] {c}: 无数据", flush=True)
        else:
            ok.append((c, len(df), str(df["date"].min().date()), str(df["date"].max().date())))
            print(f"[{i}/{len(codes)}] {c}: {len(df)} 行 "
                  f"{df['date'].min().date()}~{df['date'].max().date()}", flush=True)

    from pathlib import Path

    out = Path("output/ths_stock_fill_report.txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"补数：成功 {len(ok)} / {len(codes)}，失败 {len(empty)}",
             f"区间：{args.start_year}-01-01 起"]
    lines += [f"{c} | {n} 行 | {a}~{b}" for c, n, a, b in ok]
    if empty:
        lines.append("失败代码：" + ",".join(empty))
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n缓存目录: data/cache/ths_stock/（每票一个 CSV）\n报告: {out}")
    return 0


def cmd_download_universe(args):
    """下载日线并生成/追加回测股票池清单（支持全市场、分批、可续传）。"""
    from pathlib import Path

    from src.data.bulk import BulkDownloader, get_index_universe

    if args.all:
        codes = [c.strip() for c in Path(args.all).read_text(encoding="utf-8").splitlines() if c.strip()]
    elif args.codes_file:
        codes = [c.strip() for c in Path(args.codes_file).read_text(encoding="utf-8").splitlines() if c.strip()]
    else:
        uni = get_index_universe(args.index)
        if uni.empty:
            print(f"获取成分股失败: {args.index}")
            return 1
        codes = uni["code"].tolist()[: args.n]

    bd = BulkDownloader(
        cache_dir=args.cache_dir, start_date=args.start, end_date=args.end,
        max_workers=args.workers,
    )
    todo = [c for c in codes if bd.load_cached(c) is None]
    print(f"总代码 {len(codes)}，已缓存 {len(codes) - len(todo)}，待下载 {len(todo)}")
    if args.limit and args.limit > 0:
        todo = todo[: args.limit]
    print(f"本次下载 {len(todo)} 只（workers={args.workers}）")

    data = bd.download_many(todo, progress_path="data/cache/universe_progress.json", log_every=25)

    manifest = Path(args.manifest)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    existing = set()
    if manifest.exists():
        existing = {x.strip() for x in manifest.read_text(encoding="utf-8").splitlines() if x.strip()}
    existing |= set(data.keys())
    manifest.write_text("\n".join(sorted(existing)), encoding="utf-8")
    print(f"本次成功 {len(data)}，清单累计 {len(existing)} -> {manifest}")
    return 0


def cmd_validate_data(args):
    """日线双源质检：抽样对比 新浪 vs 东财。"""
    from pathlib import Path

    from src.data.validate import quality_verdict, validate_sample

    if args.all:
        codes = [c.strip() for c in Path(args.all).read_text(encoding="utf-8").splitlines() if c.strip()]
    elif args.codes_file:
        codes = [c.strip() for c in Path(args.codes_file).read_text(encoding="utf-8").splitlines() if c.strip()]
    else:
        manifest = Path(args.manifest)
        if not manifest.exists():
            print(f"找不到清单: {manifest}")
            return 1
        codes = [c.strip() for c in manifest.read_text(encoding="utf-8").splitlines() if c.strip()]

    print(f"股票池 {len(codes)} 只，抽样 {args.n} 只做 新浪×东财 交叉校验 ...")
    df = validate_sample(codes, args.start, args.end, sample_n=args.n)
    if df.empty:
        print("质检无结果")
        return 1
    print(df.to_string(index=False))
    v = quality_verdict(df)
    print("质检结论:", v)
    out = Path("output/data_validation.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False, encoding="utf-8-sig")
    print("明细已保存:", out)
    return 0 if v.get("passed") else 2


def _add_universe_args(p, hold_default: int = 3) -> None:
    """股票池 + 情绪口径的公共参数（backtest-real / tune-exit 共用）。"""
    p.add_argument("--manifest", default="data/cache/universe_manifest.txt")
    p.add_argument("--start", default="20240101")
    p.add_argument("--end", default="20261106")
    p.add_argument("--top-k", type=int, default=3)
    p.add_argument("--min-board", type=int, default=2)
    p.add_argument("--hold", type=int, default=hold_default)
    p.add_argument("--cycle-mode", choices=["temperature", "legacy"], default="temperature",
                   help="情绪周期口径：temperature=60日分位温度（默认）；legacy=原固定阈值")
    p.add_argument("--limit", type=int, default=0, help="只回测清单前 N 只（0=全部）")
    p.add_argument("--sample", action="store_true", help="搭配 --limit：在整个清单中等距抽样")


def main(argv=None):
    # 启动第一件事：后台补齐数据库所需数据（第 7 步；不阻塞命令执行）
    try:
        from src.data.bootstrap import ensure_data
        ensure_data(background=True)
    except Exception:  # noqa: BLE001
        pass
    parser = argparse.ArgumentParser(description="短线量化交易模型")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("demo", help="离线合成数据自检").set_defaults(func=cmd_demo)
    sub.add_parser("backtest", help="演示数据回测").set_defaults(func=cmd_backtest)

    p_rep = sub.add_parser("report", help="联网生成某日信号报告")
    p_rep.add_argument("--date", default="", help="YYYYMMDD")
    p_rep.add_argument("--top-n", type=int, default=20)
    p_rep.add_argument("--max-universe", type=int, default=20)
    p_rep.set_defaults(func=cmd_report)

    p_real = sub.add_parser("backtest-real", help="真实日K回测（读缓存股票池）")
    _add_universe_args(p_real)
    p_real.add_argument("--stop-loss", type=float, default=0.05)
    p_real.add_argument("--take-profit", type=float, default=0.10)
    p_real.add_argument("--stop-mode", choices=["fixed", "atr"], default="fixed",
                        help="止损模式：fixed=固定百分比；atr=波动率自适应（F3）")
    p_real.add_argument("--atr-k", type=float, default=2.0, help="ATR 止损倍数（默认 2.0）")
    p_real.add_argument("--tp-r", type=float, default=2.0, help="止盈 R 倍数（默认 2.0）")
    p_real.add_argument("--time-stop", type=int, default=0,
                        help="持有满 N 天仍亏损则离场（0=关闭）")
    p_real.add_argument("--cap-source", choices=["cycle", "ths"], default="cycle",
                        help="仓位来源：cycle=config 情绪阶段；ths=同花顺 992/404 仓位")
    p_real.add_argument("--cap-mode", choices=["blend", "q", "q_hyst", "s404"], default="blend",
                        help="THS 仓位模式（cap-source=ths 时生效）")
    p_real.add_argument("--signal-mode", choices=["limitup", "entry"], default="limitup",
                        help="信号源：limitup=涨停池top-k；entry=F2四型买点×情绪状态")
    p_real.add_argument("--entry-gap", default="",
                        help="仅 entry 模式：弱转强的竞价高开区间，如 3,5（单位 %%）；空=不限制")
    p_real.add_argument("--entry-no-state-gate", action="store_true",
                        help="entry 模式关闭类型×状态矩阵（用于检验样本外切片）")
    p_real.add_argument("--exec-mode", choices=["both", "executable", "optimistic"], default="both",
                        help="执行假设：both=同时跑乐观/可成交并输出偏差（默认）")
    p_real.add_argument("--validate", type=int, default=0, help="回测前抽样质检的股票数（0=不质检）")
    p_real.add_argument("--strict", action="store_true", help="质检不通过则终止回测")
    p_real.set_defaults(func=cmd_backtest_real)

    p_tune = sub.add_parser("tune-exit", help="F3 出场参数扫描（固定/ATR止损 × R倍数止盈）")
    _add_universe_args(p_tune)
    p_tune.add_argument("--time-stop", type=int, default=0, help="持有满 N 天仍亏损则离场（0=关闭）")
    p_tune.set_defaults(func=cmd_tune_exit)

    p_fi = sub.add_parser("factor-ic", help="F4/F5 因子 IC 与分层检验")
    _add_universe_args(p_fi)
    p_fi.add_argument("--min-rows", type=int, default=120, help="单只股票最少交易日")
    p_fi.add_argument("--min-n", type=int, default=20, help="每日横截面最少样本数")
    p_fi.add_argument("--horizon", type=int, default=3, choices=[1, 3, 5], help="分层使用的未来收益期")
    p_fi.set_defaults(func=cmd_factor_ic)

    p_fs = sub.add_parser("factor-sign", help="因子方向体检：正向/反向/无效（A2/A5/A6 必做）")
    _add_universe_args(p_fs)
    p_fs.add_argument("--min-rows", type=int, default=120, help="单只股票最少交易日")
    p_fs.add_argument("--min-n", type=int, default=20, help="每日横截面最少样本数")
    p_fs.add_argument("--horizons", default="1,3,5", help="未来收益期，逗号分隔")
    p_fs.add_argument("--q", type=int, default=5, help="分层组数")
    p_fs.set_defaults(func=cmd_factor_sign)

    p_ms = sub.add_parser("macro-study", help="M1 分档验证：regime 能否解释涨停次日溢价")
    _add_universe_args(p_ms)
    p_ms.add_argument("--horizons", default="1,3,5", help="未来收益期，逗号分隔")
    p_ms.add_argument("--shift", type=int, default=1,
                      help="regime 对齐滞后交易日（默认 1，防未来函数；0=不滞后）")
    p_ms.add_argument("--out", default="output/macro_study.csv", help="明细输出 CSV")
    p_ms.add_argument("--perm", type=int, default=1000, help="置换检验次数（默认 1000）")
    p_ms.set_defaults(func=cmd_macro_study)



    p_wf = sub.add_parser("walk-forward", help="F10 滚动训练/测试（样本外检验）")
    _add_universe_args(p_wf)
    p_wf.add_argument("--train-months", type=int, default=12)
    p_wf.add_argument("--test-months", type=int, default=6)
    p_wf.add_argument("--step-months", type=int, default=6)
    p_wf.set_defaults(func=cmd_walk_forward)

    p_emo = sub.add_parser("emotion-check", help="F1 验证：情绪阶段→次日赚钱效应（单调性）")
    p_emo.add_argument("--sentiment", default="output/backtest_real_sentiment.csv",
                       help="情绪面板 CSV（backtest-real 的输出）")
    p_emo.add_argument("--mode", choices=["temperature", "legacy"], default="temperature",
                       help="阶段口径：temperature=分位温度（默认）；legacy=固定阈值")
    p_emo.set_defaults(func=cmd_emotion_check)

    p_ths = sub.add_parser("emotion-ths", help="F1 实战：同花顺读数 -> 仓位/打板权限")
    p_ths.add_argument("--daban", type=float, required=True,
                       help="883992 昨日非ST打板 当日涨幅（%%）")
    p_ths.add_argument("--zhaban", type=float, required=True,
                       help="883987 昨日非ST炸板 当日涨幅（%%）")
    p_ths.add_argument("--zt", type=float, default=None,
                       help="883986 昨日非ST涨停表现（可选，用于算一字溢价）")
    p_ths.add_argument("--extreme", type=float, default=None,
                       help="883404 同花顺情绪指数（可选，用作极端资金净方向）")
    p_ths.add_argument("--date", default="", help="YYYY-MM-DD，默认今天")
    p_ths.add_argument("--out", default="output/emotion_ths.csv")
    p_ths.set_defaults(func=cmd_emotion_ths)

    p_cyc = sub.add_parser("emotion-cycle", help="F1 周期诊断：有没有周期、次日能否预测")
    p_cyc.add_argument("--series", default="output/ths_proxy_series.csv")
    p_cyc.add_argument("--column", default="S992_non_yizi")
    p_cyc.add_argument("--stage-column", default="", help="可选：阶段列，用于状态转移矩阵")
    p_cyc.add_argument("--ar-order", type=int, default=1)
    p_cyc.set_defaults(func=cmd_emotion_cycle)

    p_thsd = sub.add_parser("ths-download", help="下载同花顺 883xxx 指数日线（本地缓存）")
    p_thsd.add_argument("--codes", default="883992,883987,883986,883404,883988,883410,883418")
    p_thsd.add_argument("--start-year", type=int, default=2019)
    p_thsd.add_argument("--end-year", type=int, default=0)
    p_thsd.add_argument("--out", default="output/ths_hist.csv")
    p_thsd.add_argument("--repair", action="store_true", help="忽略缓存重新下载（补齐缺口）")
    p_thsd.set_defaults(func=cmd_ths_download)

    p_thsf = sub.add_parser("ths-stock-fill", help="用同花顺补个股日线（只补缺口，不全市场重下）")
    p_thsf.add_argument("--codes", default="", help="逗号分隔代码；留空则用 --codes-file")
    p_thsf.add_argument("--codes-file", default="", help="代码文件（每行一个）")
    p_thsf.add_argument("--start-year", type=int, default=2021)
    p_thsf.add_argument("--end-year", type=int, default=0)
    p_thsf.add_argument("--sleep", type=float, default=1.2, help="每请求间隔（秒），同花顺会限流")
    p_thsf.add_argument("--limit", type=int, default=0, help="本次最多补多少只（0=全部）")
    p_thsf.set_defaults(func=cmd_ths_stock_fill)

    p_dl = sub.add_parser("download-universe", help="下载回测股票池日线并生成清单（可续传）")
    p_dl.add_argument("--index", default="000852", help="成分股指数（默认中证1000）")
    p_dl.add_argument("--n", type=int, default=150)
    p_dl.add_argument("--all", default="", help="全市场代码文件路径（如 data/cache/all_a_codes.txt）")
    p_dl.add_argument("--codes-file", default="", help="自定义代码文件路径")
    p_dl.add_argument("--limit", type=int, default=0, help="本次最多下载多少只（0=全部待下载）")
    p_dl.add_argument("--start", default="20240101")
    p_dl.add_argument("--end", default="20261106")
    p_dl.add_argument("--workers", type=int, default=6)
    p_dl.add_argument("--cache-dir", default="data/cache/bulk")
    p_dl.add_argument("--manifest", default="data/cache/universe_manifest.txt")
    p_dl.set_defaults(func=cmd_download_universe)

    p_val = sub.add_parser("validate-data", help="日线双源质检（新浪×东财）")
    p_val.add_argument("--manifest", default="data/cache/universe_manifest.txt")
    p_val.add_argument("--all", default="", help="全市场代码文件路径")
    p_val.add_argument("--codes-file", default="", help="自定义代码文件路径")
    p_val.add_argument("--n", type=int, default=10, help="抽样数量")
    p_val.add_argument("--start", default="20240101")
    p_val.add_argument("--end", default="20261106")
    p_val.set_defaults(func=cmd_validate_data)

    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    return args.func(args) or 0


if __name__ == "__main__":
    raise SystemExit(main())

