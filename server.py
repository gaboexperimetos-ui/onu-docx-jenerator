#!/usr/bin/env python3
"""position-paper-web: servidor local (solo 127.0.0.1) con chat estilo GPT."""
import base64
import json
import os
import subprocess
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import mun_kb
import pipeline

HOST = os.environ.get("PP_HOST", "127.0.0.1")
PORT = int(os.environ.get("PP_PORT", "3120"))
BASE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(BASE, "static")
UPLOADS = "/tmp/opencode/pp-uploads"

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, code, ctype, body):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, "application/json; charset=utf-8", json.dumps(obj, ensure_ascii=False))

    def _read_json(self):
        n = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        return json.loads(raw.decode("utf-8", "replace") or "{}")

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            return self._static("index.html")
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        if path == "/api/status":
            return self._status()
        if path == "/api/suggestions":
            return self._suggestions()
        return self._send(404, "text/plain; charset=utf-8", "not found")

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        try:
            if path == "/api/position-paper":
                return self._run_pipeline()
            if path == "/api/generate":
                return self._generate_json()
            if path == "/api/upload":
                return self._upload()
            if path == "/api/open":
                return self._open()
        except Exception as e:
            return self._json(500, {"error": str(e)})
        return self._send(404, "text/plain; charset=utf-8", "not found")

    def _static(self, name):
        name = name.replace("\\", "/")
        full = os.path.normpath(os.path.join(STATIC, name))
        if not full.startswith(STATIC) or not os.path.isfile(full):
            return self._send(404, "text/plain; charset=utf-8", "not found")
        ctype = MIME.get(os.path.splitext(full)[1].lower(), "application/octet-stream")
        with open(full, "rb") as f:
            self._send(200, ctype, f.read())

    def _status(self):
        out = {"model_name": pipeline.MODEL, "runtime": pipeline.runtime_info()}
        try:
            with urllib.request.urlopen(pipeline.STYP + "/api/status", timeout=4) as r:
                out["styp"] = json.loads(r.read().decode("utf-8", "replace") or "{}")
        except Exception as e:
            out["styp"] = {"error": str(e)}
        try:
            with urllib.request.urlopen(pipeline.MODEL_BASE + "/models", timeout=4) as r:
                out["model"] = json.loads(r.read().decode("utf-8", "replace") or "{}")
        except Exception as e:
            out["model"] = {"error": str(e)}
        or_models = pipeline.openrouter_models()
        if or_models:
            if not isinstance(out.get("model"), dict) or "data" not in out["model"]:
                out["model"] = {"data": []}
            out["model"]["data"].extend(or_models)
            out["model"]["openrouter"] = True
        try:
            out["google"] = pipeline.google_api.account()
        except Exception as e:
            out["google"] = {"error": str(e)}
        self._json(200, out)

    def _suggestions(self):
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        try:
            n = max(1, min(int(qs.get("n", ["40"])[0]), 200))
        except ValueError:
            n = 40
        self._json(200, {"suggestions": mun_kb.suggestions(n)})

    def _upload(self):
        data = self._read_json()
        name = os.path.basename(data.get("name") or "spec.bin")
        raw = base64.b64decode(data.get("data_b64") or "")
        os.makedirs(UPLOADS, exist_ok=True)
        path = os.path.join(UPLOADS, name)
        with open(path, "wb") as f:
            f.write(raw)
        self._json(200, {"path": path, "name": name, "bytes": len(raw)})

    def _open(self):
        data = self._read_json()
        path = data.get("path")
        if not path or not os.path.isfile(path):
            return self._json(400, {"error": "ruta no válida"})
        r = subprocess.run(["genoffice", "open", path], capture_output=True, text=True, timeout=30)
        self._json(200, {"ok": r.returncode == 0, "stderr": (r.stderr or "")[-300:]})

    def _generate_json(self):
        data = self._read_json()
        events = []
        try:
            pipeline.run(data, lambda ev: events.append(ev))
        except Exception as e:
            return self._json(500, {"error": str(e)})
        result = next(
            (ev.get("data") for ev in events if ev.get("type") == "result"), None)
        if not result:
            return self._json(500, {"error": "sin resultado"})
        return self._json(200, result)

    def _run_pipeline(self):
        data = self._read_json()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True

        def emit(obj):
            try:
                self.wfile.write(("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass

        try:
            pipeline.run(data, emit)
        except Exception as e:
            emit({"type": "error", "message": str(e)})


def main():
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"position-paper-web en http://{HOST}:{PORT}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
