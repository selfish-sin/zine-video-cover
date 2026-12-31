#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
智排版 本地代理服务器
解决: CORS、静态托管、API Key 代理转发。
用法: python server.py  然后浏览器打开 http://127.0.0.1:8777/
"""
import json, os, sys, ssl, urllib.request, urllib.error, urllib.parse, socket, threading, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse

PORT = 8777
ROOT = os.path.dirname(os.path.abspath(__file__))
CFG_FILE = os.path.join(ROOT, "config.json")

MIME = {
    ".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml", ".ico": "image/x-icon", ".woff2": "font/woff2",
}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass  # quiet

    # ---------- helpers ----------
    def _send(self, code, body=b"", ctype="application/json", headers=None):
        if isinstance(body, str): body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,PUT,DELETE,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        for k, v in (headers or {}).items(): self.send_header(k, v)
        self.end_headers()
        if body and self.command != "HEAD":
            try: self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError): pass

    def _read_body(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        return self.rfile.read(n) if n else b""

    # ---------- routing ----------
    def do_OPTIONS(self):
        self._send(204)

    def do_GET(self):
        p = urlparse(self.path).path
        if p == "/api/config":       return self._get_config()
        if p == "/":                 return self._serve_file("/index.html")
        if p.startswith("/api/"):    return self._send(404, '{"error":"not found"}')
        return self._serve_file(p)

    def do_POST(self):
        p = urlparse(self.path).path
        if p == "/api/config":       return self._save_config()
        if p == "/api/test":         return self._test_connection()
        if p == "/api/proxy/chat":   return self._proxy("chat/completions")
        if p == "/api/proxy/images": return self._proxy("images/generations")
        self._send(404, '{"error":"not found"}')

    # ---------- config persistence ----------
    def _load_cfg(self):
        if os.path.exists(CFG_FILE):
            try:
                with open(CFG_FILE, "r", encoding="utf-8") as f: return json.load(f)
            except Exception: return {}
        return {}

    def _get_config(self):
        c = self._load_cfg()
        # return engines (with masked keys for display) + active, matching frontend shape
        def mask(k): return k[:3] + "***" + k[-4:] if k and len(k) > 8 else ("***" if k else "")
        engines_out = {}
        for name, eng in (c.get("engines") or {}).items():
            engines_out[name] = {**eng, "apiKey": mask(eng.get("apiKey", ""))}
        out = {"engines": engines_out, "active": c.get("active", {})}
        self._send(200, json.dumps(out, ensure_ascii=False))

    def _save_config(self):
        body = self._read_body()
        try: data = json.loads(body)
        except Exception: return self._send(400, '{"error":"bad json"}')
        c = self._load_cfg()
        old_engines = c.get("engines", {})
        if "engines" in data:
            new_engines = {}
            for eid, eng in data["engines"].items():
                old = old_engines.get(eid, {})
                # preserve real apiKey if the submitted one is masked/empty
                key = eng.get("apiKey", "")
                if not key or "***" in key:
                    key = old.get("apiKey", "")
                new_engines[eid] = {**eng, "apiKey": key}
            c["engines"] = new_engines
        if "active" in data:  c["active"]  = data["active"]
        try:
            with open(CFG_FILE, "w", encoding="utf-8") as f: json.dump(c, f, ensure_ascii=False, indent=2)
        except Exception as e:
            return self._send(500, '{"error":"save failed: %s"}' % str(e))
        self._send(200, '{"ok":true}')

    # ---------- connection test ----------
    def _test_connection(self):
        body = self._read_body()
        try: d = json.loads(body)
        except Exception: d = {}
        eng = d.get("engine", {}) or {}
        engine_id = d.get("engineId") or d.get("engine_id") or ""
        base = (eng.get("baseURL") or "").rstrip("/")
        key = eng.get("apiKey", "")
        if not key or "***" in key:
            cfg = self._load_cfg()
            saved_engines = cfg.get("engines") or {}
            saved = saved_engines.get(engine_id) if engine_id else None
            if not saved and base:
                for _sid, _seng in saved_engines.items():
                    if (_seng.get("baseURL") or "").rstrip("/") == base:
                        saved = _seng
                        break
            if saved:
                key = saved.get("apiKey", "")
        model = eng.get("model") or d.get("model") or "gpt-4o-mini"
        if not base or not key: return self._send(200, '{"ok":false,"error":"缺少 baseURL 或 apiKey"}')
        url = base + "/chat/completions"
        payload = json.dumps({"model": model, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 16}).encode()
        try:
            req = urllib.request.Request(url, data=payload, headers={
                "Content-Type": "application/json", "Authorization": "Bearer " + key
            })
            with urllib.request.urlopen(req, timeout=20) as resp:
                resp.read()
            self._send(200, '{"ok":true}')
        except urllib.error.HTTPError as e:
            t = e.read().decode("utf-8", "ignore")[:200]
            self._send(200, json.dumps({"ok": False, "error": "HTTP %d %s" % (e.code, t)}, ensure_ascii=False))
        except Exception as e:
            self._send(200, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))

    # ---------- generic proxy: forwards chat / images to configured engine ----------
    def _proxy(self, path_suffix):
        try: d = json.loads(self._read_body())
        except Exception: return self._send(400, '{"error":"bad json"}')
        engine_name = d.pop("_engine", None) or d.pop("engine", None)
        # server-side picks the engine config; client may also send _role hint
        role = d.pop("_role", None)
        cfg = self._load_cfg()
        active = cfg.get("active", {})
        engines = cfg.get("engines", {})
        if not engine_name:
            # map role -> active engine
            role = role or "text"
            engine_name = active.get(role) or active.get("text")
        eng = engines.get(engine_name)
        if not eng: return self._send(400, '{"error":"未配置该用途的引擎，请到设置里指派"}')
        base = (eng.get("baseURL") or "").rstrip("/")
        key = eng.get("apiKey", "")
        model = d.get("model")
        if not model:
            if role == "vision":
                model = eng.get("visionModel") or eng.get("model")
            elif role == "image":
                model = eng.get("imageModel") or eng.get("model")
            else:
                model = eng.get("model")
        if model: d["model"] = model
        url = base + "/" + path_suffix
        payload = json.dumps(d).encode("utf-8")
        try:
            req = urllib.request.Request(url, data=payload, headers={
                "Content-Type": "application/json", "Authorization": "Bearer " + key
            })
            with urllib.request.urlopen(req, timeout=120) as resp:
                raw = resp.read()
            if path_suffix == "images/generations":
                try:
                    import base64
                    parsed = json.loads(raw.decode("utf-8"))
                    items = parsed.get("data") or []
                    if items and not items[0].get("b64_json") and items[0].get("url"):
                        img_req = urllib.request.Request(items[0]["url"], headers={"User-Agent": "Mozilla/5.0"})
                        with urllib.request.urlopen(img_req, timeout=30) as img_resp:
                            img_bytes = img_resp.read()
                            ct = img_resp.headers.get("Content-Type", "image/png").split(";")[0].strip() or "image/png"
                        items[0]["b64_json"] = base64.b64encode(img_bytes).decode("ascii")
                        items[0]["mime"] = ct
                        raw = json.dumps(parsed, ensure_ascii=False).encode("utf-8")
                except Exception:
                    pass
            # stream back as-is
            self._send(200, raw, ctype="application/json; charset=utf-8")
        except urllib.error.HTTPError as e:
            t = e.read().decode("utf-8", "ignore")[:500]
            self._send(e.code, json.dumps({"error": "上游 HTTP %d: %s" % (e.code, t)}, ensure_ascii=False))
        except Exception as e:
            self._send(502, json.dumps({"error": "代理失败: %s" % str(e)}, ensure_ascii=False))

    # ---------- static files ----------
    def _serve_file(self, path):
        if path.startswith("/"): path = path[1:]
        path = urllib.parse.unquote(path)
        # prevent path traversal
        full = os.path.normpath(os.path.join(ROOT, path))
        try:
            if os.path.commonpath([ROOT, full]) != ROOT:
                return self._send(403, '{"error":"forbidden"}')
        except ValueError:
            return self._send(403, '{"error":"forbidden"}')
        if not os.path.isfile(full):
            return self._send(404, "Not Found", ctype="text/plain; charset=utf-8")
        ext = os.path.splitext(full)[1].lower()
        ctype = MIME.get(ext, "application/octet-stream")
        try:
            with open(full, "rb") as f: data = f.read()
        except Exception as e:
            return self._send(500, str(e), ctype="text/plain")
        hdrs = {"Cache-Control": "no-cache"} if ext in (".html", ".js", ".css") else None
        self._send(200, data, ctype=ctype, headers=hdrs)


def find_free_port(start):
    for p in range(start, start + 20):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(("127.0.0.1", p)); s.close()
            return p
        except OSError:
            continue
    return start

def _is_server_alive(port):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/config" % port, timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False

def main():
    auto_open = "--open" in sys.argv[1:]
    if auto_open and _is_server_alive(PORT):
        url = "http://127.0.0.1:%d/" % PORT
        print("智排版 本地服务已在运行: %s" % url)
        webbrowser.open(url)
        return
    port = find_free_port(PORT)
    url = "http://127.0.0.1:%d/" % port
    os.chdir(ROOT)
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("=" * 52)
    print("  智排版 本地服务已启动")
    print("  打开浏览器访问:  %s" % url)
    print("  配置保存在: %s" % CFG_FILE)
    print("  按 Ctrl+C 停止（关闭此窗口即停止服务）")
    print("=" * 52)
    if auto_open:
        t = threading.Timer(0.3, lambda: webbrowser.open(url))
        t.daemon = True
        t.start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")

if __name__ == "__main__":
    main()
