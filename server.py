#!/usr/bin/env python3
"""Local web console for the target app variant-level RPA.

Start with:  python3 server.py
Then open:   http://127.0.0.1:8765/

The browser UI (index.html) embeds all discovered datasets for offline viewing and
calls these APIs for multi-brand configuration and RPA job launch/monitoring.
Because the the target app Mac app is a single GUI, jobs run strictly sequentially in a queue.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from du_rpa.core import ROOT, run_core
from du_rpa.dashboard import build_dashboard, discover_datasets, load_brands, save_brands

LOCK = threading.Lock()
QUEUE: list[dict] = []
STATE: dict = {
    "running": None,
    "queue": [],
    "logs": [],
    "jobs": [],
    "datasets_updated_at": None,
}
PROC: subprocess.Popen | None = None


def log(line: str) -> None:
    line = line.rstrip("\r\n")
    if not line:
        return
    with LOCK:
        STATE["logs"].append(line)
        if len(STATE["logs"]) > 500:
            STATE["logs"] = STATE["logs"][-400:]


def app_status() -> dict:
    try:
        res = run_core("status", timeout=15)
        return res if isinstance(res, dict) else json.loads(res)
    except Exception as e:
        return {"ok": False, "accessibility": False, "error": str(e)}


def get_state() -> dict:
    with LOCK:
        snap = {
            "online": True,
            "app": app_status(),
            "brands": load_brands(),
            "running": STATE["running"],
            "queue": list(STATE["queue"]),
            "logs": list(STATE["logs"]),
            "jobs": list(STATE["jobs"]),
            "datasets_updated_at": STATE["datasets_updated_at"],
        }
    return snap


def worker() -> None:
    global PROC
    while True:
        item = QUEUE.pop(0) if QUEUE else None
        if item is None:
            time.sleep(0.3)
            continue
        name = item["name"]
        overseas_only = item.get("mode") == "overseas"
        if overseas_only:
            cmd = [sys.executable, "-u", str(ROOT / "run.py"),
                   "--brand", name, "--overseas-only"]
        else:
            cmd = [
                sys.executable, "-u", str(ROOT / "run.py"),
                "--brand", name,
                "--category", item.get("category", "auto"),
                "--top", str(item.get("top", 10)),
                "--variants-per-product", str(item.get("variants", 10)),
            ]
        job = {"brand": name, "category": item.get("category", "auto"),
               "mode": "overseas" if overseas_only else "collect",
               "status": "running", "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
               "finished_at": None, "error": None}
        with LOCK:
            STATE["running"] = job
            STATE["queue"] = [q["name"] for q in QUEUE]
            STATE["jobs"].insert(0, job)
            STATE["jobs"] = STATE["jobs"][:20]
        if overseas_only:
            log(f"=== 核验日/韩/中国香港专柜价：{name}（仅联网检索，不跑目标电商 App）===")
        else:
            log(f"=== 启动采集：{name}（类目 {item.get('category','auto')}，前 {item.get('top',10)} 个商品，含专柜价联网核验）===")
        try:
            PROC = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, bufsize=1)
            assert PROC.stdout is not None
            for line in PROC.stdout:
                log(line)
            rc = PROC.wait()
            if rc == 0:
                job["status"] = "done"
                log(f"=== 完成：{name}（{'专柜价核验' if overseas_only else '采集'}）===")
            else:
                job["status"] = "stopped" if rc < 0 else "failed"
                job["error"] = f"exit code {rc}"
                log(f"=== 失败/中止：{name}（exit {rc}）===")
            # Refresh the embedded dashboard so the new brand's data appears on reload
            build_dashboard()
            with LOCK:
                STATE["datasets_updated_at"] = time.time()
            # Persist last_run
            brands = load_brands()
            for b in brands:
                if b.get("name") == name:
                    b["last_run"] = job["finished_at"] or time.strftime("%Y-%m-%d %H:%M:%S")
            save_brands(brands)
        except Exception as e:
            job["status"] = "failed"
            job["error"] = str(e)
            log("错误: " + str(e))
        finally:
            job["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            PROC = None
            with LOCK:
                STATE["running"] = None
                STATE["queue"] = [q["name"] for q in QUEUE]


class Handler(BaseHTTPRequestHandler):
    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept")

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _json(self, obj, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            p = ROOT / "index.html"
            if not p.exists():
                build_dashboard()
            body = p.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/state":
            self._json(get_state())
        elif path == "/api/brands":
            self._json({"ok": True, "brands": load_brands()})
        elif path == "/api/data":
            self._json(discover_datasets())
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        body = self._body()
        if path == "/api/brands":
            if not isinstance(body, dict):
                return self._json({"error": "请求格式错误"}, 400)
            brands = load_brands()
            b = {k: body.get(k) for k in ("name", "category", "top", "variants", "enabled") if body.get(k) is not None}
            if not b.get("name"):
                return self._json({"error": "缺少品牌名称"}, 400)
            b["name"] = str(b["name"]).strip()
            b.setdefault("category", "auto")
            b.setdefault("top", 10)
            b.setdefault("variants", 10)
            b.setdefault("enabled", True)
            for i, old in enumerate(brands):
                if old.get("name") == b["name"]:
                    brands[i] = {**old, **b}
                    break
            else:
                brands.append(b)
            save_brands(brands)
            return self._json({"ok": True, "brands": brands})
        if path == "/api/run":
            req = body.get("brands") or []
            if isinstance(req, dict):
                req = [req]
            items = []
            for b in req:
                name = b.get("name") if isinstance(b, dict) else b
                if not name:
                    continue
                items.append({
                    "name": name,
                    "category": (b.get("category") or "auto") if isinstance(b, dict) else "auto",
                    "top": int(b.get("top") or 10) if isinstance(b, dict) else 10,
                    "variants": int(b.get("variants") or 10) if isinstance(b, dict) else 10,
                })
            if not items:
                return self._json({"error": "未指定要采集的品牌"}, 400)
            with LOCK:
                QUEUE.extend(items)
                STATE["queue"] = [q["name"] for q in QUEUE]
            return self._json({"ok": True, "queued": [i["name"] for i in items]})
        if path == "/api/overseas":
            names = body.get("brands") or ([body["brand"]] if body.get("brand") else [])
            if isinstance(names, str):
                names = [names]
            items = [{"name": str(n).strip(), "mode": "overseas"} for n in names if str(n or "").strip()]
            if not items:
                return self._json({"error": "未指定要核验专柜价的品牌"}, 400)
            with LOCK:
                QUEUE.extend(items)
                STATE["queue"] = [q["name"] for q in QUEUE]
            return self._json({"ok": True, "queued": [i["name"] for i in items]})
        if path == "/api/stop":
            with LOCK:
                QUEUE.clear()
                STATE["queue"] = []
                p = PROC
            if p and p.poll() is None:
                p.terminate()
                log("=== 用户请求停止当前任务 ===")
            return self._json({"ok": True})
        return self._json({"error": "not found"}, 404)

    def do_PUT(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        body = self._body()
        if path == "/api/brands":
            items = body if isinstance(body, list) else (body.get("brands") if isinstance(body, dict) else None)
            if not isinstance(items, list):
                return self._json({"error": "需要品牌列表"}, 400)
            clean = []
            for b in items:
                if isinstance(b, dict) and b.get("name"):
                    clean.append({
                        "name": str(b["name"]).strip(),
                        "category": b.get("category") or "auto",
                        "top": int(b.get("top") or 10),
                        "variants": int(b.get("variants") or 10),
                        "enabled": b.get("enabled", True),
                        **({"last_run": b["last_run"]} if b.get("last_run") else {}),
                    })
            save_brands(clean)
            return self._json({"ok": True, "brands": clean})
        return self._json({"error": "not found"}, 404)

    def do_DELETE(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        if path == "/api/brands":
            name = (q.get("name") or [None])[0]
            brands = [b for b in load_brands() if b.get("name") != name]
            save_brands(brands)
            return self._json({"ok": True, "brands": brands})
        return self._json({"error": "not found"}, 404)

    def log_message(self, fmt, *args) -> None:
        pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    build_dashboard()
    threading.Thread(target=worker, daemon=True).start()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"目标 App RPA 控制台已启动：http://{args.host}:{args.port}/")
    print("按 Ctrl+C 退出")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
