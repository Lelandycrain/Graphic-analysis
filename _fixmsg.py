# -*- coding: utf-8 -*-
import io

P = "run_review_ths.py"
s = io.open(P, encoding="utf-8", newline="").read()

old_cond = 'if STAGE == "ice" and 20 <= (TEMP["temperature"] or 0) < 45 and (TEMP.get("temperature_delta") or 0) < 0:'
new_cond = 'if STAGE == "divergence" and 20 <= (TEMP["temperature"] or 0) < 45 and (TEMP.get("temperature_delta") or 0) < 0:'
old_msg = 'log("     ⚠️ 口径缺口：T 落在 20~45「修复区」但 ΔT<0，文档 1.6.3 表 B 未定义；代码兜底为 ice")'
new_msg = 'log("     ℹ️ T 落在 20~45「修复区」但 ΔT<0 → 按 1.6.3 表 B 第 8 行归 divergence（修复区回落）")'

n = 0
for a, b in ((old_cond, new_cond), (old_msg, new_msg)):
    if a in s:
        s = s.replace(a, b)
        n += 1
io.open(P, "w", encoding="utf-8", newline="").write(s)
print("replaced", n)
