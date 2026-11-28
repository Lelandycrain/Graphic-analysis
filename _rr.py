# -*- coding: utf-8 -*-
import io
import json
import subprocess

p = subprocess.run(["curl.exe", "-s", "-x", "http://127.0.0.1:7897", "--max-time", "25",
                    "https://api.github.com/repos/Lelandycrain/Graphic-analysis/actions/runs?per_page=4"],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
o = io.open("_rr.txt", "w", encoding="utf-8")
try:
    d = json.loads(p.stdout or "{}")
except Exception:  # noqa: BLE001
    o.write("非 JSON：%s\n" % (p.stdout or "")[:200])
    o.close()
    raise SystemExit
for r in d.get("workflow_runs") or []:
    o.write("%-10s %-6s %-10s %s\n" % (str(r.get("head_branch"))[:10], r.get("event"),
                                       r.get("status"), r.get("conclusion")))
o.close()
print("ok")
