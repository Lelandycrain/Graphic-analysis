"""X5 验证：把成本算到分，并据此判断"哪些买点还活着"。

输入（X2 实测毛期望）：
  打板 T+1 +1.88% / T+3 +1.84% ｜ 半路 T+1 −0.23%
  低吸 T+1 +0.03% / T+5 +0.20% ｜ 弱转强 T+1 +0.26% / T+5 +0.48%

输出：A 成本结构 / B 四型净期望 / C 最小可行毛收益 / D 盈亏平衡滑点 / E 年摩擦率
输出文件：output/cost_study_report.txt
"""
from __future__ import annotations

import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(r"D:\VS Code workspace\Graphic analysis")
sys.path.insert(0, str(ROOT))

from src.strategy.cost_budget import (  # noqa: E402
    SLIPPAGE_BOARD, SLIPPAGE_MILD, assess, breakeven_slippage, friction_table,
    min_gross_for_share, nominal_cost, total_cost)

OUT = ROOT / "output" / "cost_study_report.txt"
OUT.parent.mkdir(parents=True, exist_ok=True)

CASES = [
    ("打板 T+1", 0.0188),
    ("打板 T+3", 0.0184),
    ("半路 T+1", -0.0023),
    ("低吸 T+1", 0.0003),
    ("低吸 T+5", 0.0020),
    ("弱转强 T+1", 0.0026),
    ("弱转强 T+5", 0.0048),
]

t0 = time.time()
lines = ["=" * 92, "X5 交易成本与换手 —— 把成本算到分，看哪些买点还活着", "=" * 92]

nom = nominal_cost()
lines.append("\n### A) 成本结构（2026 年口径，不含滑点）")
lines.append(f"  佣金（双边万2.5）      {nom['commission']:.4%}")
lines.append(f"  印花税（卖出 0.05%）   {nom['stamp']:.4%}")
lines.append(f"  过户费（双边万0.1）    {nom['transfer']:.4%}")
lines.append(f"  **名义往返合计**       **{nom['total']:.4%}**")
for name, s in (("温和（单边千1）", SLIPPAGE_MILD), ("打板抢单（单边千8）", SLIPPAGE_BOARD)):
    tc = total_cost(s)
    lines.append(f"  含滑点 {name}：往返 {tc:.3%}（毛 1% 时净 {0.01 - tc:+.3%}）")

lines.append("\n### B) 四型净期望（毛 → 净）")
lines.append("  买点          毛期望   ｜ 温和滑点 净  成本占比 ｜ 打板滑点 净  成本占比")
for name, gross in CASES:
    mild = assess(gross, SLIPPAGE_MILD)
    board = assess(gross, SLIPPAGE_BOARD)
    lines.append(f"  {name:<12s} {gross:+.2%}  ｜ {mild['net']:+.2%}   "
                 f"{mild['cost_share']:7.0%}  ｜ {board['net']:+.2%}   "
                 f"{board['cost_share']:7.0%}")

lines.append("\n### C) 规则检验：成本占毛收益 ≤ 30% → 毛收益至少要多少？")
for name, s in (("温和（单边千1）", SLIPPAGE_MILD), ("打板（单边千8）", SLIPPAGE_BOARD)):
    mg = min_gross_for_share(0.30, s)
    lines.append(f"  {name}：往返 {total_cost(s):.3%} → **最小可行毛收益 {mg:.2%}**")
lines.append("  → 温和滑点下：**只有打板（+1.88%）能过**（门槛 1.01%）")
lines.append("  → 打板滑点下：**没有任何买点能过**（门槛 5.67%，打板也只有 1.88%）")
lines.append("  → 所以这条规则在打板场景要放宽到 **≤90%**，同时**必须严控滑点**")

lines.append("\n### D) 盈亏平衡滑点（单边可承受滑点）")
for name, gross in CASES:
    be = breakeven_slippage(gross)
    flag = "OK" if be >= SLIPPAGE_BOARD else ("WARN" if be >= SLIPPAGE_MILD else "DEAD")
    lines.append(f"  {name:<12s} 毛 {gross:+.2%} → 可承受单边滑点 **{be:.2%}**  [{flag}]")
lines.append("  参考：温和假设 0.10%/边；打板抢单 0.80%/边")

lines.append("\n### E) 年摩擦率（250 交易日，30% 仓位）")
for tpd in (0.5, 1, 2, 3):
    f1 = friction_table(tpd, 0.30, SLIPPAGE_MILD)
    f2 = friction_table(tpd, 0.30, SLIPPAGE_BOARD)
    lines.append(f"  每天 {tpd:>3.1f} 笔：温和滑点 {f1['annual_friction']:6.1%}/年"
                 f" ｜ 打板滑点 {f2['annual_friction']:6.1%}/年")

lines.append("\n### F) 结论")
lines.append("  1) 名义往返只有 0.102% —— **滑点才是大头**（打板单边 0.8% → 往返 1.70%）")
lines.append("  2) 成本把 **低吸（+0.03%）与弱转强（T+1 +0.26%）直接推成负期望**")
lines.append("  3) **只有打板**在两种滑点假设下都保持正期望（温和 +1.58% / 打板 +0.18%）")
lines.append("  4) 但打板滑点下成本占毛 **91%** —— 打板的生死取决于**执行质量**，不是选股")
lines.append("  5) 年摩擦率：每天 3 笔 × 30% 仓位，打板滑点下 **382.9%/年** → 换手是致命变量")
lines.append("  6) 要过「成本占毛 ≤30%」，温和滑点需毛 ≥1.01%、打板滑点需毛 ≥5.67%")
lines.append(f"\n总耗时 {time.time()-t0:.1f}s")
OUT.write_text("\n".join(lines), encoding="utf-8")
print("COST_REPORT_READY", flush=True)
