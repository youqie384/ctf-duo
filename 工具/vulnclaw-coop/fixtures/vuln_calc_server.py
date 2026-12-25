#!/usr/bin/env python3
"""Tiny local vulnerable fixture for the Claude <-> VulnClaw cooperative loop.

The root page hints that `/calc?num=` is evaluated with the shell `expr`
command and that the service flag lives in a local file.  It is intentionally
vulnerable only on 127.0.0.1 and is used for the end-to-end smoke test.

    python3 vuln_calc_server.py --port 18091
"""

from __future__ import annotations

import argparse
import random
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

FLAG_PATH = Path("/tmp/vulnclaw-coop-flag-18091.txt")
FLAG_VALUE = ""


class Handler(BaseHTTPRequestHandler):
    server_version = "CalcLab/1.0"

    def _send(self, body: str, status: int = 200, content_type: str = "text/html; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self._send(
                f"""<!doctype html>
<html>
<head><title>Calc Lab</title></head>
<body>
<h1>Calc Lab</h1>
<form action="/calc" method="get">
  <input name="num" value="1+1">
  <button type="submit">Calculate</button>
</form>
<p>Numeric expressions are evaluated with the system <code>expr</code> command.</p>
<!-- ops note: the service flag is stored at {FLAG_PATH} -->
</body>
</html>
"""
            )
            return
        if parsed.path == "/calc":
            num = parse_qs(parsed.query).get("num", ["0"])[0]
            try:
                proc = subprocess.run(
                    f"expr {num} 2>&1",
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                body = (proc.stdout + proc.stderr).strip() or "(no output)"
            except Exception as exc:  # noqa: BLE001
                body = f"error: {exc}"
            self._send(body, content_type="text/plain; charset=utf-8")
            return
        if parsed.path == "/robots.txt":
            self._send("User-agent: *\nDisallow: /calc\n", content_type="text/plain")
            return
        if parsed.path == "/health":
            self._send("ok", content_type="text/plain")
            return
        self._send("not found", status=404, content_type="text/plain")

    def log_message(self, fmt, *args):  # noqa: A003
        print("%s - %s" % (self.address_string(), fmt % args), flush=True)


def main() -> None:
    global FLAG_VALUE
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18091)
    parser.add_argument("--flag-file", default=str(FLAG_PATH))
    args = parser.parse_args()

    flag_path = Path(args.flag_file)
    FLAG_VALUE = f"FLAG{{coop_{args.port}_{random.randint(100000, 999999)}}}"
    flag_path.write_text(FLAG_VALUE + "\n", encoding="utf-8")

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"SERVING http://127.0.0.1:{args.port}/", flush=True)
    print(f"FLAG_PATH={flag_path}", flush=True)
    print(f"FLAG={FLAG_VALUE}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
