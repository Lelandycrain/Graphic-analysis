"""X4 验证：用 X2/X3 的实测参数做仓位/风险预算的蒙特卡洛。

输入（实测，见 X2/X3 专项）：
  打板 T+3：胜率 p=0.484、盈亏比 b=1.59、止损 3%
  打板 T+1：胜率 p=0.580、盈亏比 b=1.46、止损 3%
  半路 T+1：胜率 p=0.414、盈亏比 b=1.13（负期望对照）

输出：
  A) 凯利（以风险金额为单位）→ 换算成仓位，看是否超过单票上限
  B) 单笔风险扫描 → 终值 / 回撤 / 破产概率
  C) "3% 止损 + 30% 单票上限" 隐含的单笔风险
  D) 负期望（半路）在任何仓位下都亏 → 证明"先修期望，再谈仓位"
输出：output/position_study_report.txt
"""
from __future__ import annotations

import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

from src.strategy.risk_budget import (  # noqa: E402
    budget_sweep, kelly_risk, position_from_risk, recommend_risk, simulate)

OUT = ROOT / "output" / "position_study_report.txt"
OUT.parent.mkdir(parents=True, exist_ok=True)

CASES = [
    ("打板 T+3", 0.484, 1.59),
    ("打板 T+1", 0.580, 1.46),
    ("半路 T+1（负期望对照）", 0.414, 1.13),
]
STOP = 0.03

t0 = time.time()
lines = ["=" * 92, "X4 仓位与风险预算 —— 用实测胜率/盈亏比做蒙特卡洛", "=" * 92]

for name, p, b in CASES:
    k = kelly_risk(p, b)
    lines.append(f"\n### {name}：p={p:.1%}，b={b:.2f}，止损 {STOP:.0%}")
    lines.append(f"  期望（以风险金额计）= p·b − q = {p * b - (1 - p):+.4f}")
    lines.append(f"  凯利 f*（每笔风险占资金）= {k['full']:.2%}"
                 f"（半凯利 {k['half']:.2%}、1/4 凯利 {k['quarter']:.2%}）")
    pos = position_from_risk(k["full"], STOP)
    tag = f"（被单票上限截断到 {pos['weight']:.0%}）" if pos["capped"] else ""
    lines.append(f"  → 换算仓位 = f*/stop = {pos['weight_raw']:.1f}×资金{tag}")
    lines.append(f"  → 3% 止损 + 30% 单票上限，隐含单笔风险 = {0.30 * STOP:.2%}"
                 f"（凯利的 1/{k['full'] / (0.30 * STOP):.1f}）")

lines.append("\n### B) 单笔风险扫描（打板 T+3：p=48.4%、b=1.59，200 笔 / 1000 次模拟）")
lines.append("  单笔风险   终值中位   终值5%分位   回撤中位   回撤5%分位   破产率   几何均值")
for r in budget_sweep(0.484, 1.59, n_trades=200, n_sims=1000):
    lines.append(f"  {r['risk_frac']:6.2%}   ×{r['final_median']:7.2f}   "
                 f"×{r['final_p05']:9.2f}   {r['mdd_median']:8.1%}   "
                 f"{r['mdd_p05']:9.1%}   {r['ruin_prob']:6.2%}   ×{r['geo_mean']:.2f}")

lines.append("\n### C) 推荐单笔风险（约束：回撤中位数 ≤ 20%）")
rec = recommend_risk(0.484, 1.59, max_mdd=0.20)
lines.append(f"  推荐 {rec['risk_frac']:.2%}：终值中位 ×{rec['final_median']:.2f}、"
             f"回撤中位 {rec['mdd_median']:.1%}、破产率 {rec['ruin_prob']:.2%}")
lines.append(f"  （凯利给 {rec['kelly_full']:.2%}，但单票上限把它压到 0.9%）")

lines.append("\n### D) 负期望对照（半路：p=41.4%、b=1.13）")
for r in (0.005, 0.01, 0.02):
    s = simulate(0.414, 1.13, n_trades=200, risk_frac=r, n_sims=1000)
    lines.append(f"  单笔风险 {r:.2%}：终值中位 ×{s['final_median']:.3f}、"
                 f"回撤中位 {s['mdd_median']:.1%}、破产率 {s['ruin_prob']:.1%}")
lines.append("  → 负期望下任何仓位都会亏：调仓位救不了坏策略")

lines.append("\n### E) 关键结论")
s09 = simulate(0.484, 1.59, 200, 0.009, 2000)
lines.append("  1) 凯利给的是**风险比例**（16%），换算仓位会到 5×资金 → 不可执行")
lines.append("  2) 真正起作用的约束是**单票上限**：3% 止损 + 30% 上限 → 单笔风险 0.9%")
lines.append(f"  3) 0.9% 风险下：终值中位 ×{s09['final_median']:.2f}、"
             f"回撤中位 {s09['mdd_median']:.1%}、破产率 {s09['ruin_prob']:.2%}")
lines.append("  4) 风险比例超过约 5% 后破产率快速上升（先撞 −50% 回撤）")

lines.append(f"\n总耗时 {time.time()-t0:.1f}s")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("POSITION_REPORT_READY", flush=True)
