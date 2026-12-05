# -*- coding: utf-8 -*-
"""任务执行层：把现有命令行脚本包成「提交 → 后台跑 → 轮询状态 → 取结果」。

设计要点（**不修改现有脚本**）
    * 只用标准库（无 fastapi/uvicorn 依赖），受限环境也能跑；
    * 每个任务一个线程执行 `subprocess.run([python, "run_xxx.py", ...])`；
    * 结果 = 脚本 stdout/stderr + 产物文件（`output/*.txt`）大小与文本；
    * 单用户场景：全局 `MANAGER`，带锁；同一 kind+date 已在跑则复用。
"""
from __future__ import annotations

import datetime as dt
import io
import os
import subprocess
import sys
import threading
import uuid
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PY = sys.executable or "py"

# kind → 脚本 / 参数模板 / 预期产物 / 超时 / 显示名
KINDS: Dict[str, Dict[str, Any]] = {
    "review": {"script": "run_review_auto.py", "args": ["{date}"],
               "out": "output/review_template_{date}.html", "timeout": 1800, "label": "每日复盘（一键）"},
    "review_fast": {"script": "run_review_auto.py",
                    "args": ["{date}", "--skip-fin", "--skip-prefetch", "--fast"],
                    "out": "output/review_template_{date}.html", "timeout": 900, "label": "每日复盘（快速）"},
    "hist": {"script": "run_review_hist.py", "args": ["{date}"],
             "out": "output/review_{date}_hist.txt", "timeout": 900, "label": "历史日复盘"},
    "weekly": {"script": "run_weekly_review.py", "args": [],
               "out": "output/weekly_review_{date}.txt", "timeout": 900, "label": "本周复盘"},
    "intraday": {"script": "run_intraday_main.py", "args": [],
                 "out": "output/intraday_main.txt", "timeout": 600, "label": "盘中实时"},
    "dryrun": {"script": "run_review_auto.py", "args": ["--dry-run"], "out": "",
               "timeout": 120, "label": "计划（dry-run）"},
    # ---- v7.22 扩展：把 A 层其余可一键项也挂上 ----
    "weekly_rank": {"script": "run_weekly_rank.py", "args": ["{date}"],
                    "out": "output/weekly_rank_{date}.txt", "timeout": 900,
                    "label": "本周涨幅榜"},
    "paper_step": {"script": "run_paper_step.py", "args": ["{date}"],
                   "out": "output/paper_step_{date}.txt", "timeout": 600,
                   "label": "纸面账户（盯市）"},
    "news_red": {"script": "run_news_red.py", "args": ["24"], "out": "",
                 "timeout": 300, "label": "红字 / 要闻（24h）"},
    "name_meme": {"script": "run_name_meme_check.py", "args": ["{date}"],
                  "out": "output/name_meme_check.txt", "timeout": 600,
                  "label": "字辈检验"},
    "pool_history": {"script": "run_pool_history.py", "args": ["--days", "75"], "out": "",
                     "timeout": 1200, "label": "补池历史（温度）"},
    "fin_metrics": {"script": "run_fin_metrics.py", "args": ["--date", "{date}"], "out": "",
                    "timeout": 1200, "label": "财务 C1~C4"},
    # ---- v7.36：复盘模板（图文版）一键任务 ----
    "review_tpl": {"script": "run_review.py",
                   "args": ["--phase", "post", "{date}", "--fast", "--no-float"],
                   "out": "output/review_template_{date}.txt", "timeout": 1200,
                   "label": "盘后复盘（图文模板）"},
    "review_tpl_intra": {"script": "run_review.py",
                         "args": ["--phase", "intra", "{date}", "--quiet"],
                         "out": "output/review_intra_{date}.txt", "timeout": 600,
                         "label": "盘中分析（图文模板）"},
    # ---- v7.47：预生成近 N 个交易日报告（切日秒开） ----
    # 注意：key 不能叫 prefetch —— features.py 里已有「复盘预取」(run_review_prefetch) 用这个名字，
    #      重名会把那一条的 app 标记翻成 true 并改掉 label，导致 features.json 漂移（v7.48 踩过）。
    "prefetch_days": {"script": "run_review_days.py",
                      "args": ["--days", "5"],
                      "out": "", "timeout": 3600,
                      "label": "预生成近 5 日报告"},
}


class Task:
    def __init__(self, kind: str, date: str):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.date = date
        self.status = "queued"          # queued → running → done / error
        self.started = dt.datetime.now().isoformat(timespec="seconds")
        self.finished: Optional[str] = None
        self.returncode: Optional[int] = None
        self.stdout = ""
        self.stderr = ""
        self.output = ""
        self.output_size = 0
        self.error: Optional[str] = None

    def as_dict(self, with_text: bool = True) -> Dict[str, Any]:
        d = {"id": self.id, "kind": self.kind,
             "label": KINDS.get(self.kind, {}).get("label", self.kind),
             "date": self.date, "status": self.status, "started": self.started,
             "finished": self.finished, "returncode": self.returncode,
             "output": self.output, "output_size": self.output_size, "error": self.error}
        if with_text:
            d["stdout"] = self.stdout
            d["stderr"] = self.stderr
            d["result_text"] = self._read_output() if self.status == "done" else ""
        return d

    def _read_output(self) -> str:
        """优先读产物文件；无产物（如 pool_history / fin_metrics 只写 json）则回退 stdout。"""
        if not self.output or not os.path.exists(self.output):
            return (self.stdout or "").strip()
        try:
            return io.open(self.output, encoding="utf-8", errors="replace").read()
        except Exception:  # noqa: BLE001
            return (self.stdout or "").strip()


class TaskManager:
    def __init__(self) -> None:
        self._tasks: Dict[str, Task] = {}
        self._lock = threading.Lock()
        self._latest: Dict[str, str] = {}

    def get(self, tid: str, with_text: bool = True) -> Optional[Dict[str, Any]]:
        with self._lock:
            t = self._tasks.get(tid)
        return t.as_dict(with_text) if t else None

    def latest(self, kind: str, date: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            tid = self._latest.get("%s:%s" % (kind, date))
            t = self._tasks.get(tid) if tid else None
        return t.as_dict(True) if t else None

    def recent(self, with_text: bool = True) -> Optional[Dict[str, Any]]:
        """最近一次**已完成**的任务（不论 kind / date）——给手机端「上次结果」置顶卡用。"""
        with self._lock:
            done = [t for t in self._tasks.values() if t.status == "done"]
        if not done:
            return None
        t = max(done, key=lambda x: (x.finished or "", x.started or ""))
        return t.as_dict(with_text)

    def list_running(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [t.as_dict(False) for t in self._tasks.values()
                    if t.status in ("queued", "running")]

    def submit(self, kind: str, date: str = "") -> Dict[str, Any]:
        if kind not in KINDS:
            raise ValueError("未知任务类型：%s（可选 %s）" % (kind, ",".join(KINDS)))
        date = date or dt.datetime.now().strftime("%Y%m%d")
        key = "%s:%s" % (kind, date)
        with self._lock:
            old = self._tasks.get(self._latest.get(key, ""))
            if old and old.status in ("queued", "running"):
                return {"reused": True, **old.as_dict(False)}
            t = Task(kind, date)
            self._tasks[t.id] = t
            self._latest[key] = t.id
        threading.Thread(target=self._run, args=(t,), daemon=True).start()
        return {"reused": False, **t.as_dict(False)}

    def _run(self, t: Task) -> None:
        spec = KINDS[t.kind]
        args = [a.format(date=t.date) for a in spec["args"]]
        # v7.24：脚本已收进 scripts/，统一经 run.py 调度（集中处理 cwd / sys.path / 互相 import）
        _name = str(spec["script"])
        if _name.startswith("run_") and _name.endswith(".py"):
            _name = _name[4:-3]
        cmd = [PY, "run.py", _name] + [a for a in args if a]
        t.status = "running"
        try:
            p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                               encoding="utf-8", errors="replace",
                               timeout=spec["timeout"])
            t.returncode = p.returncode
            t.stdout = (p.stdout or "")[-20000:]
            t.stderr = (p.stderr or "")[-8000:]
            t.output = spec["out"].format(date=t.date) if spec["out"] else ""
            t.output_size = (os.path.getsize(t.output)
                             if t.output and os.path.exists(t.output) else 0)
            # run_review_auto 的 1 表示某步失败；有产物仍算 done（手机要看报告）
            if p.returncode == 0 or (p.returncode in (1, 2) and t.output_size > 0):
                t.status = "done"
            else:
                t.status = "error"
                t.error = "返回码 %s" % p.returncode
        except subprocess.TimeoutExpired:
            t.status = "error"
            t.error = "超时（>%ss）" % spec["timeout"]
        except Exception as e:  # noqa: BLE001
            t.status = "error"
            t.error = "%s: %s" % (type(e).__name__, e)
        finally:
            t.finished = dt.datetime.now().isoformat(timespec="seconds")


MANAGER = TaskManager()
