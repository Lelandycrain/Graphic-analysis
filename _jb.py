# -*- coding: utf-8 -*-
import io
import json
import subprocess

o = io.open("_jb.txt", "w", encoding="utf-8")
p = subprocess.run(["curl.exe", "-s", "-x", "http://127.0.0.1:7897", "--max-time", "25",
                    "https://api.github.com/repos/Lelandycrain/Graphic-analysis/actions/runs?per_page=6"],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
d = json.loads(p.stdout or "{}")
rid = next((r["id"] for r in d.get("workflow_runs") or [] if r.get("head_branch") == "v6.92"), None)
if not rid:
    o.write("未找到 v6.92 run\n")
else:
    p2 = subprocess.run(["curl.exe", "-s", "-x", "http://127.0.0.1:7897", "--max-time", "25",
                         "https://api.github.com/repos/Lelandycrain/Graphic-analysis/actions/runs/%s/jobs" % rid],
                        capture_output=True, text=True, encoding="utf-8", errors="replace")
    js = json.loads(p2.stdout or "{}")
    for j in js.get("jobs") or []:
        o.write("job %s -> %s\n" % (j.get("name"), j.get("conclusion")))
        for s in j.get("steps") or []:
            o.write("  - %-44s %s\n" % (s.get("name"), s.get("conclusion")))
o.close()
print("ok")
