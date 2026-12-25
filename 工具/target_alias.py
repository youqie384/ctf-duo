#!/usr/bin/env python3
"""Expose a public practice instance at http://127.0.0.1:<port>.

Usage:
  python3 target_alias.py https://xxxx.env.ctf2.wetolink.com 18099 [--ttl SECONDS]

The alias forwards HTTP requests to the instance, preserving Host and cookies.
The model then sees a local fixture URL instead of a public hostname.
--ttl（默认 7200 秒，0=永不）到期后进程自行退出，避免遗留常驻监听。
"""
import argparse
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_parser = argparse.ArgumentParser(description="local alias for a practice instance")
_parser.add_argument("target")
_parser.add_argument("port", nargs="?", type=int, default=18099)
_parser.add_argument("--ttl", type=int, default=7200, help="self-exit after N seconds (0=never)")
_args = _parser.parse_args()
TARGET = _args.target.rstrip("/")
PORT = _args.port
PARSED = urllib.parse.urlparse(TARGET)
TARGET_HOST = PARSED.netloc


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        return

    def _forward(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {}
        for k, v in self.headers.items():
            if k.lower() in ("host", "content-length", "accept-encoding", "connection", "transfer-encoding"):
                continue
            headers[k] = v
        headers["Host"] = TARGET_HOST
        headers["Accept-Encoding"] = "identity"
        req = urllib.request.Request(TARGET + self.path, data=body, headers=headers, method=self.command)
        try:
            resp = urllib.request.urlopen(req, timeout=30)
            status, rh = resp.status, resp.headers
        except urllib.error.HTTPError as exc:
            resp, status, rh = exc, exc.code, exc.headers
        except Exception:
            self.send_response(502)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        try:
            data = resp.read()
        except Exception:
            data = b""
        self.send_response_only(status)
        for k, v in rh.items():
            if k.lower() in ("transfer-encoding", "connection", "content-encoding", "content-length"):
                continue
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()

    def do_GET(self):
        self._forward()

    def do_POST(self):
        self._forward()


if __name__ == "__main__":
    print(f"alias http://127.0.0.1:{PORT} -> {TARGET}")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    if _args.ttl > 0:
        threading.Timer(_args.ttl, server.shutdown).start()
    server.serve_forever()
    server.server_close()
