"""F10 数据与研究过程审计实测。

用法: py run_data_audit.py 400 150 5
输出: output/data_audit.txt
"""
import copy
import glob
import os
import random
import sys

import pandas as pd

from src.backtest.engine import BacktestEngine
from src.config import CONFIG
from src.research.data_audit import (
    aggregate_audit,
    audit_frame,
    bonferroni,
    effect_vs_noise,
    lookahead_scan,
    sample_dispersion,
)
from src.research.overlay import build_ths_cap
from src.research.universe import sample_codes
from src.strategy.entry_scan import scan_entries

N_POOL = int(sys.argv[1]) if len(sys.argv) > 1 else 400
N_DRAW = int(sys.argv[2]) if len(sys.argv) > 2 else 150
DRAWS = int(sys.argv[3]) if len(sys.argv) > 3 else 5
START, END = "2024-01-01", "2026-11-06"
NEW = "data/cache/bulk/{c}_20240101_20261106.pkl"
OLD = "data/cache/bulk_hist/{c}.pkl"

rows = []


def flush():
    open("output/data_audit.txt", "w", encoding="utf-8").write("\n".join(rows) + "\n")
    print("\n".join(rows), flush=True)


def load(codes):
    out = {}
    for c in codes:
        for p in (NEW.format(c=c), OLD.format(c=c)):
            if not os.path.exists(p):
                continue
            try:
                d = pd.read_pickle(p)
            except Exception:  # noqa: BLE001
                continue
            if d is None or d.empty:
                continue
            d = d.copy()
            d["date"] = pd.to_datetime(d["date"])
            d = d[(d["date"] >= START) & (d["date"] <= END)]
            if len(d) >= 60:
                out[c] = d.reset_index(drop=True)
                break
    return out


POOL = sample_codes(N_POOL)
daily_pool = load(POOL)
CAL = sorted(set().union(*[set(d["date"]) for d in daily_pool.values()]))
rows.append(f"股票池 {len(daily_pool)} 只（universe_{N_POOL}）| 交易日 {len(CAL)}")
flush()

# ---------- A. 数据质量 ----------
rows.append("")
rows.append("A. 数据质量审计")
audits = [audit_frame(d, calendar=CAL) for d in daily_pool.values()]
agg = aggregate_audit(audits)
rows.append(f"行数 {agg['rows']:.0f} | 重复日期率 {agg['dup_rate']:.4%} | "
            f"涨跌幅不一致率 {agg['pct_mismatch_rate']:.2%}")
rows.append(f"零成交率 {agg['zero_volume_rate']:.4%} | 非正收盘价 {agg['nonpos_close']:.0f} | "
            f"平均缺失交易日 {agg['missing_days_mean']:.1f} / {len(CAL)}")
flush()

# ---------- B. 前视偏差静态扫描 ----------
rows.append("")
rows.append("B. 前视偏差扫描（src/ 与 main.py）")
paths = glob.glob("src/**/*.py", recursive=True) + ["main.py"]
hits = lookahead_scan(paths)
by_file = {}
for h in hits:
    by_file.setdefault(h["file"], []).append(h)
rows.append(f"可疑写法 {len(hits)} 处，涉及 {len(by_file)} 个文件")
for f, hs in sorted(by_file.items(), key=lambda kv: -len(kv[1]))[:8]:
    rows.append(f"  {f}: {len(hs)} 处（{hs[0]['label']}）")
flush()

# ---------- C. 样本抽样离散度（同一策略 × 不同样本） ----------
rows.append("")
rows.append(f"C. 样本离散度（同配置：弱转强3-5% / hold5 / stop8% / TP50% / 池 {len(daily_pool)}）")
rows.append(f"{'抽样':<6} | {'股票':>4} | {'信号':>4} | {'交易':>4} | {'收益':>8} | {'回撤':>8} | {'PF':>5}")
CAP = build_ths_cap(pd.read_csv("output/ths_hist.csv"), mode="blend")
CFG = copy.deepcopy(CONFIG)
CFG["position"]["max_positions"] = 2
rets = []
pool_codes = list(daily_pool.keys())
for seed in range(1, DRAWS + 1):
    pick = random.Random(seed).sample(pool_codes, min(N_DRAW, len(pool_codes)))
    sub = {c: daily_pool[c] for c in pick}
    sig = scan_entries(sub, top_k=3, gap_range=(0.03, 0.05), state_gate=False,
                       market_filter=False)
    if sig.empty:
        rows.append(f"seed{seed:<2} | {len(sub):>4} | {0:>4} | {'—':>4} | {'—':>8} | {'—':>8} | {'—':>5}")
        continue
    price = {c: sub[c] for c in set(sig["code"]) if c in sub}
    res = BacktestEngine(CFG).run(price_data=price, signals=sig, daily_cycle=None,
                                  max_hold_days=5, stop_loss_pct=0.08,
                                  take_profit_pct=0.50, block_limit_up_buy=True,
                                  cap_series=CAP)
    m = res.metrics
    rets.append(float(m["total_return"]))
    rows.append(f"seed{seed:<2} | {len(sub):>4} | {len(sig):>4} | {int(m['n_trades']):>4} | "
                f"{m['total_return']:>8.2%} | {m['max_drawdown']:>8.2%} | "
                f"{m['profit_factor']:>5.2f}")
    flush()
disp = sample_dispersion(rets)
rows.append(f"离散：均值 {disp['mean']:+.2%} | 标准差 {disp['std']:.2%} | "
            f"极差 {disp['range']:.2%} | 符号翻转 {int(disp['sign_flips'])}/{int(disp['n'])}")
flush()

# ---------- D. 多重检验 ----------
rows.append("")
rows.append("D. 多重检验")
TRIALS = {
    "v1 参数扫描": 5, "v2 执行×情绪 2×2": 4, "v3 出场 18 组": 18,
    "v3 因子 IC 8 个": 8, "v3 walk-forward 4 窗": 4,
    "F2 四型×状态 + gap 切片": 20, "F3 6 种离场": 6,
    "F1 overlay 13 变体 × 3 成本": 39, "F5 打分/否决 A/B": 6,
    "F6 4 变体 × 2 期": 8, "F7 成本 4 × hold 3 + 3 表": 15,
    "F8 3 成交假设 + 5 表": 8, "F9 9 个标记 + 组间": 11,
}
total = sum(TRIALS.values())
for k, v in TRIALS.items():
    rows.append(f"  {k}: {v}")
rows.append(f"合计约 {total} 次试验 → Bonferroni 阈值 α'={bonferroni(total):.5f}；"
            f"按 α=0.05 预期假阳性 ≈ {0.05 * total:.1f} 个")
flush()

# ---------- E. 效应 vs 噪声 ----------
rows.append("")
rows.append("E. 效应量 vs 样本噪声")
EFFECTS = {"F1 分位温度（v2）": 0.046, "F8 次日开盘 vs 收盘": 0.126,
           "F3 止损 8%→12%（事件级）": 0.0117, "F7 hold2→hold10": 0.47}
for k, e in EFFECTS.items():
    rows.append(f"  {k}: 效应 {e:+.1%} | 效应/噪声 = {effect_vs_noise(e, disp['std']):.2f}")
rows.append("判读：效应/噪声 < 1 → 该结论无法与抽样抖动区分；> 2 才算稳健。")
flush()

