# -*- coding: utf-8 -*-
"""手机端后端（**零第三方依赖**，仅标准库）。

用法：
    py app_server.py                 # 0.0.0.0:8000
    py app_server.py --port 8100
    $env:APP_TOKEN="xxxx"; py app_server.py    # 需要口令（手机端填同一个）

接口：
    GET  /api/health                → {ok, time, python, root}
    GET  /api/kinds                 → 可用任务类型
    POST /api/tasks   {kind,date}   → 提交任务，返回 {id}
    GET  /api/tasks/<id>[?text=0]   → 查询状态/结果
    GET  /api/latest?kind=&date=    → 最近一次结果（秒开）
    GET  /api/running               → 正在跑的任务
    GET  /report?phase=&date=&fresh=1 → **图文复盘报告（单文件 HTML，手机/浏览器直接看）**
    GET  /                          → web/index.html
    GET  /static/<file>             → web/ 下静态文件

设计：手机只是客户端，Python 逻辑与数据缓存都留在本机（§0.5 数据源优先级不变）。
"""
from __future__ import annotations

import json
import os
import socket
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

from src.web.tasks import KINDS, MANAGER  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(ROOT, "web")

# 自动补齐状态（打开网页/App 只触发一次；手动补齐复用 /api/backfill）
_BACKFILL_STATE = {"started": False, "running": False, "last": None,
                   "mode": "segment", "items": None,
                   "segment": None, "days": 1,
                   "started_at": None, "finished_at": None, "error": None}

# 定时触发时刻（本地时间）：竞价快照 / 收盘定稿 / 隔夜 / 周末资讯
# 竞价档：09:26（开盘集合竞价定盘后）落库「竞价快照 + 飙升榜 + 异动」
_SCHEDULE = ((9, 26, "auction"), (15, 35, "close"), (19, 30, "overnight"),
             (9, 0, "weekly"))
_SCHEDULER_STARTED = {"v": False}


def _run_backfill(segment=None, days=1):
    """执行一次「按时段」补齐并记录进度（自动/手动共用；后台线程调用）。"""
    import datetime as dt

    from src.data import repo

    _BACKFILL_STATE.update(running=True, mode="segment", items=None,
                           segment=(segment or "auto"), days=days,
                           started_at=dt.datetime.now().isoformat(timespec="seconds"),
                           finished_at=None, error=None)
    try:
        _BACKFILL_STATE["last"] = repo.startup_backfill(days=days, segment=segment)
    except Exception as e:  # noqa: BLE001
        _BACKFILL_STATE["error"] = "%s: %s" % (type(e).__name__, e)
    finally:
        _BACKFILL_STATE["running"] = False
        _BACKFILL_STATE["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")


def _run_items_backfill(items, date=None):
    """按**指定数据项**补数（A）：可补 HEAVY 表；逐项记录行数/错误。"""
    import datetime as dt

    from src.data import repo

    d = str(date or "").strip()
    wanted = [i for i in (items or []) if i in repo.DATA_ITEMS]
    _BACKFILL_STATE.update(running=True, mode="items", items={},
                           segment=None, days=0,
                           started_at=dt.datetime.now().isoformat(timespec="seconds"),
                           finished_at=None, error=None)
    res = {}
    try:
        try:
            latest = repo._recent_trade_days(1)[0]
            d_latest = latest.strftime("%Y%m%d") if hasattr(latest, "strftime") \
                else str(latest).replace("-", "")
        except Exception:  # noqa: BLE001
            d_latest = dt.datetime.now().strftime("%Y%m%d")
        if not d:
            d = d_latest          # 未指定日期 → 最近交易日（不是"今天"，周末也正确）
        today = dt.datetime.now().strftime("%Y%m%d")
        for it in wanted:
            try:
                if it in repo.LIVE_ONLY and d != today:
                    res[it] = {"error": "仅当日实时（今天 %s），不能写入 %s" % (today, d)}
                    _BACKFILL_STATE["items"] = dict(res)
                    continue
                spec = repo.DATA_ITEMS.get(it) or {}
                if spec.get("realtime"):
                    n = repo.fetch_and_save_live(it, d)      # 实时项：取一次 + 入库
                    res[it] = {"rows": n, "src": "live"}
                else:
                    df, src = repo.get_data(it, d)
                    res[it] = {"rows": 0 if df is None else len(df), "src": src}
            except Exception as e:  # noqa: BLE001
                res[it] = {"error": "%s: %s" % (type(e).__name__, e)}
            _BACKFILL_STATE["items"] = dict(res)      # 逐项可见
        _BACKFILL_STATE["last"] = {"date": d, "items": res}
    except Exception as e:  # noqa: BLE001
        _BACKFILL_STATE["error"] = "%s: %s" % (type(e).__name__, e)
    finally:
        _BACKFILL_STATE["running"] = False
        _BACKFILL_STATE["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
TOKEN = os.environ.get("APP_TOKEN", "").strip()
CT = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
      ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
      ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon"}


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:  # noqa: BLE001
        return "127.0.0.1"



class Handler(BaseHTTPRequestHandler):
    server_version = "GraphicAnalysis/1.0"
    protocol_version = "HTTP/1.1"

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8",
              extra: dict = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"))

    def _auth_ok(self, qs: dict) -> bool:
        if not TOKEN:
            return True
        tok = self.headers.get("X-Token") or (qs.get("token", [""])[0])
        return tok == TOKEN

    def log_message(self, fmt, *args):
        return

    # ---------------- 图文复盘报告（HTML，手机/网页直接看） ----------------
    REPORT_TTL = 600          # 秒：同一份 10 分钟内不重复生成（?fresh=1 强制重建）
    REPORT_HEAD = 4096        # 只读文件头判断版面版本，避免整文件读取

    @staticmethod
    def _report_is_current(path: str, version: str) -> bool:
        """磁盘上的报告是否是**当前版面版本**（旧版式会让手机看到过期样式）。"""
        try:
            with open(path, "rb") as fh:
                head = fh.read(Handler.REPORT_HEAD).decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            return False
        return ('<meta name="report-version" content="%s">' % version) in head

    @staticmethod
    def _recent_days(date: str, n: int = 5):
        """近 n 个交易日（含当前 date，倒序）——逻辑在 `review_build.recent_days()`。"""
        from src.output import review_build as RB
        return RB.recent_days(date, n)

    def _report(self, qs: dict):
        """`GET /report?phase=auto&date=&fresh=1&cached=1&full=1`

        返回**单文件 HTML**（内联 CSS，零外部依赖），安卓 WebView / 手机浏览器可直接看。

        - 默认：命中磁盘且 10 分钟内 → 直接返回（快）
        - `fresh=1`：强制重建（盘中想拿最新数据时用）
        - `cached=1`：**只要能拿到就返回**（不限 TTL），用于「返回上次报告」秒开；
          若磁盘版本比当前版面旧，仍会重建（避免旧样式）
        - 无论哪种命中，都会核对 `report-version`：版本不符 → 重建
        """
        import datetime as dt
        import time

        from src.output import report_template as RT
        from src.output import review_build as RB
        from src.output.report_html import REPORT_VERSION

        date = (qs.get("date") or [""])[0].strip() or dt.datetime.now().strftime("%Y%m%d")
        fresh = (qs.get("fresh") or ["0"])[0] not in ("0", "", "false", "False")
        cached = (qs.get("cached") or ["0"])[0] not in ("0", "", "false", "False")
        try:
            seg = RB.resolve_segment((qs.get("phase") or ["auto"])[0])
        except ValueError as e:
            return self._send(400, ("<meta charset='utf-8'><h1>400</h1><p>%s</p>" % e)
                              .encode("utf-8"), "text/html; charset=utf-8")
        out_dir = os.path.join(ROOT, "output")
        prefix = RB.segment_prefix(seg)
        out = os.path.join(out_dir, "%s_%s.html" % (prefix, date))
        # ⬇ 导出：带 download=1 时以附件下载（文件名 A股复盘_日期_时段.html），
        #    内容与页面完全一致（数据已内嵌，离线/微信可直接看）
        dl = (qs.get("download") or ["0"])[0] not in ("0", "", "false", "False")
        extra = {}
        if dl:
            from urllib.parse import quote
            fn = RB.export_filename(date, seg)
            extra["Content-Disposition"] = "attachment; filename*=UTF-8''%s" % quote(fn)
        if not fresh and os.path.exists(out) and self._report_is_current(out, REPORT_VERSION):
            age = time.time() - os.path.getmtime(out)
            if cached or age < self.REPORT_TTL:
                with open(out, "rb") as fh:
                    return self._send(200, fh.read(), "text/html; charset=utf-8", extra)
        kw = {}
        if seg == "close":      # 收盘定稿（原 post）
            kw = dict(fast=(qs.get("full") or ["0"])[0] in ("0", "", "false", "False"),
                      with_float=False, max_candidates=20)
        try:
            data = RB.build_segment(seg, date, **kw)
            data["recent_days"] = self._recent_days(date)
            # 标出哪些日期已有现成报告（点开秒开），其余会现场生成（30~60 秒）
            data["recent_ready"] = [
                d for d in data["recent_days"]
                if self._report_is_current(
                    os.path.join(out_dir, "%s_%s.html" % (prefix, d)),
                    REPORT_VERSION)]
            RT.save(data, date=date, out_dir=out_dir, prefix=prefix)
            # 收盘定稿且未禁用时，**后台**把近 5 日都生成好（不阻塞本次响应）
            if seg == "close" and (qs.get("prefetch") or ["1"])[0] not in ("0", "false", "False"):
                try:
                    import src.web.tasks as _T
                    _T.MANAGER.submit("prefetch_days", date)
                except Exception:  # noqa: BLE001  后台任务失败不影响本次报告
                    pass
        except Exception as e:  # noqa: BLE001
            import traceback
            msg = "%s: %s" % (type(e).__name__, e)
            tb = traceback.format_exc()[-1500:]
            body = ("<meta charset='utf-8'><body style='font-family:system-ui;padding:24px'>"
                    "<h1>生成失败</h1><p>%s</p><pre style='font-size:12px;color:#666'>%s</pre></body>"
                    % (msg, tb)).encode("utf-8")
            return self._send(500, body, "text/html; charset=utf-8")
        with open(out, "rb") as fh:
            return self._send(200, fh.read(), "text/html; charset=utf-8", extra)


    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type,X-Token")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _ensure_backfill_once(self):
        """打开网页 / App 时自动补齐数据（只触发一次）。

        该补什么由**原子层** repo._PREFETCH_SEGMENTS + 当前 11 段决定，功能层不判断。
        """
        if _BACKFILL_STATE["started"]:
            return
        _BACKFILL_STATE["started"] = True
        try:
            import threading as _th
            _th.Thread(target=_run_backfill, args=(None, 1), daemon=True).start()
        except Exception:  # noqa: BLE001
            pass

    def do_GET(self):
        path, _, raw = self.path.partition("?")
        qs = urllib.parse.parse_qs(raw)
        self._ensure_backfill_once()
        if path == "/api/health":
            return self._json({"ok": True, "python": sys.version.split()[0], "root": ROOT,
                               "token": bool(TOKEN)})
        # ---------------- 静态资源（公开：页面/图标/APK 不含任何数据） ----------------
        # 目的：直接用隧道地址 `https://xxx.trycloudflare.com/` 也能打开页面；
        # 只有 `/api/*` 需要 token（见下）。
        if path in ("/", "/index.html"):
            return self._static("index.html")
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        # PWA 根文件（manifest / sw / 图标）
        if path in ("/manifest.json", "/sw.js", "/icon-192.png", "/icon-512.png",
                    "/icon-512-maskable.png", "/features.json"):
            return self._static(path.lstrip("/"))
        # 本机分发 APK（私有仓库也能装：手机同 Wi-Fi 直接下）
        if path in ("/app.apk", "/download/app.apk"):
            for name in ("Graphic analysis.apk", "ReviewApp-debug.apk"):
                p = os.path.join(ROOT, "dist", name)
                if os.path.exists(p):
                    with open(p, "rb") as f:
                        return self._send(200, f.read(),
                                          "application/vnd.android.package-archive")
            return self._json({"error": "APK 未构建", "hint": "py scripts/build_apk.py"}, 404)
        # 根级静态兜底（v7.23）：让 `/app.js` 与 GitHub Pages 的裸目录托管保持一致。
        _rel = path.lstrip("/")
        if _rel and ("/" not in _rel or _rel.startswith("static/")):
            _name = _rel[len("static/"):] if _rel.startswith("static/") else _rel
            if os.path.isfile(os.path.join(WEB, _name)):
                return self._static(_name)

        # ---------------- 以下 /api 需要口令 ----------------
        if not self._auth_ok(qs):
            if path == "/report":
                # 报告页缺 token 时别返回裸 JSON —— 给一个可读的提示页
                body = ("<meta charset='utf-8'><meta name='viewport' content='width=device-width,"
                        "initial-scale=1'><body style='font-family:system-ui;padding:26px;"
                        "color:#152034;line-height:1.8'><h2 style='margin:0 0 10px'>需要口令（APP_TOKEN）</h2>"
                        "<p>这个报告页必须在地址里带 <code>&amp;token=…</code>。</p>"
                        "<p>请回主界面填写口令后，从「复盘报告 · 图文版」按钮进入。</p>"
                        "<p><a href='/' style='color:#1f4e79'>← 回主界面</a></p></body>")
                return self._send(401, body.encode("utf-8"), "text/html; charset=utf-8")
            return self._json({"error": "token 无效"}, 401)
        if path == "/api/kinds":
            return self._json({k: v["label"] for k, v in KINDS.items()})
        if path == "/api/backfill":
            # ?status=1 → 只查进度；?plan=1 → 看定时计划；否则触发一次补齐
            if (qs.get("plan") or ["0"])[0] not in ("0", "", "false", "False"):
                try:
                    nxt, seg = _next_run()
                    return self._json({
                        "ok": True, "scheduler_on": _SCHEDULER_STARTED["v"],
                        "next_run": nxt.isoformat(timespec="minutes"),
                        "next_segment": seg,
                        "schedule": [{"at": "%02d:%02d" % (h, m), "segment": s}
                                     for h, m, s in _SCHEDULE]})
                except Exception as e:  # noqa: BLE001
                    return self._json({"ok": False, "error": str(e)})
            if (qs.get("status") or ["0"])[0] not in ("0", "", "false", "False"):
                return self._json({"ok": True, **_BACKFILL_STATE})
            items_raw = (qs.get("items") or [""])[0].strip()
            if items_raw:
                from src.data import repo as _r
                if items_raw in ("list", "__list__"):
                    return self._json({"ok": True, "items": sorted(_r.DATA_ITEMS),
                                       "heavy": sorted(_r._HEAVY),
                                       "live_only": sorted(_r.LIVE_ONLY)})
                names = [x.strip() for x in items_raw.split(",") if x.strip()]
                bad = [x for x in names if x not in _r.DATA_ITEMS]
                if bad:
                    return self._json({"ok": False, "error": "未知数据项：%s" % ",".join(bad),
                                       "allowed": sorted(_r.DATA_ITEMS)}, 400)
                if _BACKFILL_STATE.get("running"):
                    return self._json({"ok": True, "queued": False, "running": True,
                                       "mode": _BACKFILL_STATE.get("mode"),
                                       "items": _BACKFILL_STATE.get("items")})
                import threading as _th
                _th.Thread(target=_run_items_backfill,
                           args=(names, (qs.get("date") or [""])[0].strip()),
                           daemon=True).start()
                return self._json({"ok": True, "queued": True, "running": True,
                                   "mode": "items", "items": names,
                                   "date": (qs.get("date") or [""])[0].strip() or "today"})
            seg = (qs.get("segment") or ["auto"])[0].strip().lower()
            seg = None if seg in ("", "auto") else seg
            try:
                days = int((qs.get("days") or ["1"])[0])
            except ValueError:
                days = 1
            if _BACKFILL_STATE.get("running"):
                return self._json({"ok": True, "queued": False, "running": True,
                                   "segment": _BACKFILL_STATE.get("segment"),
                                   "days": _BACKFILL_STATE.get("days"),
                                   "last": _BACKFILL_STATE.get("last")})
            import threading as _th
            _th.Thread(target=_run_backfill, args=(seg, days), daemon=True).start()
            return self._json({"ok": True, "queued": True, "running": True,
                               "segment": seg or "auto", "days": days,
                               "last": _BACKFILL_STATE.get("last")})
        if path == "/api/features":
            # 全量功能清单（手机端「功能介绍」唯一来源；含最近交易日用于日期步进）
            try:
                from src.web.features import as_json as _features_json
                return self._json(_features_json())
            except Exception as e:  # noqa: BLE001
                return self._json({"error": "features 失败：%s" % type(e).__name__}, 500)
        if path == "/api/range":
            # 区间统计（区间涨跌幅 / 区间成交额）
            try:
                from src.factors import range_service as RS

                start = (qs.get("start") or [""])[0]
                end = (qs.get("end") or [""])[0]
                dim = (qs.get("dim") or ["industry"])[0]
                by = (qs.get("by") or ["pct"])[0]
                top = int((qs.get("top") or ["50"])[0])
                if not start or not end:
                    return self._json({"error": "需要 start 与 end（YYYYMMDD）"}, 400)
                return self._json(RS.query(start, end, dim=dim, by=by, top=top))
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:  # noqa: BLE001
                return self._json({"error": "range 失败：%s: %s"
                                            % (type(e).__name__, e)}, 500)
        if path == "/api/range_export":
            # 区间统计 → 静态单文件 HTML（表格已渲染，离线/微信可看）
            try:
                from urllib.parse import quote

                from src.factors import range_service as RS

                start = (qs.get("start") or [""])[0]
                end = (qs.get("end") or [""])[0]
                if not start or not end:
                    return self._json({"error": "需要 start 与 end"}, 400)
                fn, body = RS.export_html(
                    start, end,
                    dim=(qs.get("dim") or ["industry"])[0],
                    by=(qs.get("by") or ["pct"])[0],
                    dir=(qs.get("dir") or ["desc"])[0],
                    top=int((qs.get("top") or ["200"])[0]))
                return self._send(200, body, "text/html; charset=utf-8",
                                  {"Content-Disposition":
                                   "attachment; filename*=UTF-8''%s" % quote(fn)})
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:  # noqa: BLE001
                return self._json({"error": "range_export 失败：%s: %s"
                                            % (type(e).__name__, e)}, 500)
        if path == "/api/index_daily":
            try:
                from src.factors import range_service as RS

                return self._json(RS.index_daily((qs.get("start") or [None])[0],
                                                 (qs.get("end") or [None])[0]))
            except Exception as e:  # noqa: BLE001
                return self._json({"error": "index_daily 失败：%s" % type(e).__name__}, 500)
        if path == "/api/range_info":
            try:
                from src.factors import range_service as RS

                return self._json(RS.panel_info())
            except Exception as e:  # noqa: BLE001
                return self._json({"error": str(e)}, 500)
        if path == "/api/running":
            return self._json({"running": MANAGER.list_running()})
        if path == "/api/holdings":
            # 手动持仓读写（网页/手机改自己的持仓；纸面账户仍由 paper_step 维护）
            try:
                from src.paper import holdings as HD

                paper = HD.load_holdings()
                manual = HD.load_manual()
                merged, src = HD.view_holdings()
                return self._json({"paper": paper, "manual": manual,
                                   "merged": merged, "source": src,
                                   "manual_file": HD.MANUAL_FILE})
            except Exception as e:  # noqa: BLE001
                return self._json({"error": "holdings 失败：%s" % type(e).__name__}, 500)
        if path == "/report":
            return self._report(qs)
        if path == "/api/recent":
            meta = (qs.get("meta") or ["0"])[0] in ("1", "true", "True")
            r = MANAGER.recent(with_text=not meta)
            return self._json(r or {"error": "还没有任何已完成的任务"}, 200 if r else 404)
        if path == "/api/latest":
            kind = (qs.get("kind") or [""])[0]
            date = (qs.get("date") or [""])[0]
            r = MANAGER.latest(kind, date)
            return self._json(r or {"error": "无结果"}, 200 if r else 404)
        if path.startswith("/api/tasks/"):
            tid = path.rsplit("/", 1)[-1]
            r = MANAGER.get(tid, with_text=(qs.get("text", ["1"])[0] != "0"))
            return self._json(r or {"error": "任务不存在"}, 200 if r else 404)
        return self._json({"error": "not found", "path": path}, 404)

    def do_POST(self):
        path, _, raw = self.path.partition("?")
        qs = urllib.parse.parse_qs(raw)
        if not self._auth_ok(qs):
            return self._json({"error": "token 无效"}, 401)
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b"{}"
        try:
            data = json.loads(body.decode("utf-8") or "{}")
        except Exception:  # noqa: BLE001
            data = {}
        if path == "/api/tasks":
            kind = str(data.get("kind") or "").strip()
            date = str(data.get("date") or "").strip()
            try:
                return self._json(MANAGER.submit(kind, date))
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
        if path == "/api/holdings":
            # 保存手动持仓（网页/手机）：{"items":[{"code","shares","price","date"}]}
            try:
                from src.paper import holdings as HD

                items = data.get("items")
                if not isinstance(items, list):
                    return self._json({"error": "items 必须是数组"}, 400)
                cleaned = []
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    code = "".join(ch for ch in str(it.get("code") or "") if ch.isdigit())
                    if len(code) != 6:
                        return self._json({"error": "代码需要 6 位数字：%s" % it.get("code")}, 400)
                    cleaned.append({"code": code,
                                    "shares": int(it.get("shares") or 0),
                                    "price": float(it.get("price") or 0),
                                    "date": str(it.get("date") or "")})
                p = HD.save_manual(cleaned)
                # v7.52：持仓变了 → 让已生成的报告失效，否则下次打开仍是旧 F 段（命中磁盘缓存）
                try:
                    import glob
                    out_dir = os.path.join(ROOT, "output")
                    for pat in ("review_template_*.html", "review_intra_*.html",
                                "review_pre_*.html", "review_weekly_*.html"):
                        for fp in glob.glob(os.path.join(out_dir, pat)):
                            try:
                                os.remove(fp)
                            except OSError:
                                pass
                except Exception:  # noqa: BLE001
                    pass
                merged, src = HD.view_holdings()
                return self._json({"ok": True, "saved": len(cleaned), "file": p,
                                   "manual": HD.load_manual(), "merged": merged,
                                   "source": src})
            except (TypeError, ValueError) as e:
                return self._json({"error": "参数有误：%s" % e}, 400)
            except Exception as e:  # noqa: BLE001
                return self._json({"error": "保存失败：%s: %s"
                                            % (type(e).__name__, e)}, 500)
        return self._json({"error": "not found", "path": path}, 404)

    def _static(self, name: str):
        name = name.replace("\\", "/").lstrip("/")
        if ".." in name:
            return self._json({"error": "bad path"}, 400)
        p = os.path.join(WEB, name)
        if not os.path.exists(p):
            return self._json({"error": "静态文件不存在", "file": name}, 404)
        ext = os.path.splitext(p)[1].lower()
        with open(p, "rb") as f:
            self._send(200, f.read(), CT.get(ext, "application/octet-stream"))


def start_scheduler():
    """启动**定时补齐**（A）：15:35 收盘定稿 / 19:30 隔夜 / 周六 09:00 周末资讯。

    纯标准库（threading + time），不依赖 cron/依赖包；进程存活期间常驻。
    """
    if _SCHEDULER_STARTED["v"]:
        return
    _SCHEDULER_STARTED["v"] = True
    import threading as _th
    _th.Thread(target=_scheduler_loop, daemon=True).start()


def _next_run(now=None):
    """返回下一次要跑的时间与目标段（交易时段自动跳过周末）。"""
    import datetime as dt

    now = now or dt.datetime.now()
    cands = []
    for h, m, seg in _SCHEDULE:
        if seg == "weekly":
            for i in range(0, 8):
                c = (now + dt.timedelta(days=i)).replace(hour=h, minute=m, second=0,
                                                        microsecond=0)
                if c > now and c.weekday() == 5:
                    cands.append((c, seg))
                    break
        else:
            c = now.replace(hour=h, minute=m, second=0, microsecond=0)
            if c <= now:
                c += dt.timedelta(days=1)
            while c.weekday() >= 5:
                c += dt.timedelta(days=1)
            cands.append((c, seg))
    return min(cands)


def _scheduled_job(seg, days=1):
    """定时任务（A/B）：按时段补齐；收盘额外补板块成分；竞价档落库实时快照。"""
    if seg == "auction":
        try:
            from src.data import repo
            d = repo._recent_trade_days(1)[0]
            d = d.strftime("%Y%m%d") if hasattr(d, "strftime") else str(d).replace("-", "")
            _run_items_backfill(["auction_snapshot", "skyrocket", "anomaly"], d)
        except Exception:  # noqa: BLE001
            pass
        return
    _run_backfill(seg, days)
    if seg != "close":
        return
    try:
        from src.data import repo
        d = repo._recent_trade_days(1)[0]
        d = d.strftime("%Y%m%d") if hasattr(d, "strftime") else str(d).replace("-", "")
        # 收盘档：板块成分（HEAVY）+ 两张「当日实时」快照（板块涨幅、个股资金 Top）
        _run_items_backfill(["sector_constituent", "sector_rank", "stock_fund"], d)
    except Exception:  # noqa: BLE001
        pass

    # 收盘后拉一次「最近 10 个交易日全市场日线」（含当日，未复权）→ t_daily_bar(adjust='none')
    # 作用：当日偏离/回落/链上均值/成交额等历史计算立即可用，不必等次日
    try:
        import subprocess
        import sys as _sys

        _log = os.path.join(ROOT, "output", "dump10d.log")
        with open(_log, "ab") as _fh:
            subprocess.run([_sys.executable,
                            os.path.join(ROOT, "scripts", "migrate_dump_10d.py"), "--fresh"],
                           cwd=ROOT, timeout=900, stdout=_fh, stderr=subprocess.STDOUT)
    except Exception:  # noqa: BLE001
        pass


def _scheduler_loop():
    import datetime as dt
    import time as _t

    while True:
        try:
            nxt, seg = _next_run()
            while True:
                remain = (nxt - dt.datetime.now()).total_seconds()
                if remain <= 0:
                    break
                _t.sleep(min(remain, 600))     # 分段睡：防休眠/改系统时间后错过
            if not _BACKFILL_STATE.get("running"):
                import threading as _th
                _th.Thread(target=_scheduled_job, args=(seg, 1), daemon=True).start()
            _t.sleep(90)
        except Exception:  # noqa: BLE001
            _t.sleep(60)


def port_in_use(port: int) -> bool:
    """端口是否已有服务在监听（Windows 下 SO_REUSEADDR 会允许双绑，必须先探测）。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.6)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def main() -> None:
    port = 8000
    args = sys.argv[1:]
    if "--port" in args:
        port = int(args[args.index("--port") + 1])
    # 端口占用：直接拒绝，避免"旧进程吃请求 + 新进程空转"这种诡异现象
    if port_in_use(port):
        print("=" * 60)
        print("[拒绝启动] 端口 %d 已被占用（多半是另一个 app_server 还在跑）。" % port)
        print("  为什么必须拦：Windows 允许两个进程绑同一端口（SO_REUSEADDR），")
        print("  结果请求全进旧进程 —— 你会看到「启动成功但接口 404」。")
        print("  处理：① 关掉旧的命令行窗口；或 ② 换端口：py app_server.py --port 8100")
        print("  查占用：netstat -ano | findstr :%d" % port)
        print("=" * 60)
        sys.exit(3)
    public = "--public" in args
    # 安全硬约束：公网模式（隧道/反代）必须设 APP_TOKEN，否则等于把「能执行命令」的接口裸奔
    if public and not TOKEN:
        print("=" * 60)
        print("[拒绝启动] --public（公网模式）需要口令，但 APP_TOKEN 为空。")
        print("  原因：/api/tasks 会执行 run_*.py，公网无鉴权等于开放远程命令执行。")
        print("  正确做法（PowerShell）：")
        print("    $env:APP_TOKEN=\"你的长随机串\"; py app_server.py --public")
        print("  手机/网页端在「口令」处填同一个值。")
        print("=" * 60)
        sys.exit(2)
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    ip = lan_ip()
    print("=" * 56)
    print("复盘 APP 后端已启动" + ("（公网模式）" if public else ""))
    print("  本机访问： http://127.0.0.1:%d/" % port)
    print("  手机访问： http://%s:%d/   （同一 Wi-Fi）" % (ip, port))
    print("  口令：%s" % ("已启用（APP_TOKEN）" if TOKEN else "未启用（APP_TOKEN 为空）"))
    if public:
        print("  公网：用 run_server.bat wan（菜单选 2）或 cloudflared tunnel --url http://localhost:%d" % port)
        print("        把 https://xxx.trycloudflare.com 填到网页端「服务器地址」")
    print("=" * 56, flush=True)
    # 启动第一件事：后台补齐数据库所需数据（第 7 步；不阻塞服务启动）
    try:
        from src.data.bootstrap import ensure_data
        ensure_data(background=True)
    except Exception:  # noqa: BLE001
        pass
    start_scheduler()          # 定时补齐：15:35 收盘 / 19:30 隔夜 / 周六 09:00
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
