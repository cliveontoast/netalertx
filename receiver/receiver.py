#!/usr/bin/env python3
"""Receive update reports pushed by devices and save them to a folder.

Devices POST their JSON report to  /reports/<name>  with the header
"Authorization: Bearer <token>". Each report is checked and written to
<reports-dir>/<name>.json, replacing the previous one. GET /healthz answers "ok".

Standard library only. Meant to run on the Pi under systemd (see systemd/).

  python3 receiver.py --listen 0.0.0.0:8765 \
      --reports-dir /var/lib/update-checker/reports --token-file /etc/update-checker/token
"""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import os
import re
import ssl
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX_BODY = 2 * 1024 * 1024
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
REQUIRED = {"schema_version": int, "hostname": str, "device_type": str, "collected_at": str, "updates": list}

log = logging.getLogger("update-receiver")


def validate_report(report: object) -> str | None:
    """Return an error message, or None if the report looks right."""
    if not isinstance(report, dict):
        return "report must be a JSON object"
    for key, typ in REQUIRED.items():
        if not isinstance(report.get(key), typ):
            return f"'{key}' is missing or not a {typ.__name__}"
    if report["schema_version"] != 1:
        return f"unsupported schema_version {report['schema_version']}"
    for item in report["updates"]:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            return "each update needs a 'name'"
    return None


def read_chunked(stream, limit: int) -> bytes | None:
    """Read a chunked request body. Returns None if it is larger than limit; raises ValueError if malformed."""
    body = b""
    while True:
        line = stream.readline(256)
        size_text = line.split(b";", 1)[0].strip()
        if not re.fullmatch(rb"[0-9A-Fa-f]{1,8}", size_text):
            raise ValueError("bad chunk size")
        size = int(size_text, 16)
        if size == 0:
            while stream.readline(1024).strip():  # skip trailers up to the blank line
                pass
            return body
        if len(body) + size > limit:
            return None
        chunk = stream.read(size)
        if len(chunk) != size or stream.readline(8).strip():
            raise ValueError("incomplete chunk")
        body += chunk


def save_report(reports_dir: Path, name: str, report: dict) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    target = reports_dir / f"{name}.json"
    fd, tmp = tempfile.mkstemp(dir=reports_dir, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(report, fh, indent=2)
            fh.write("\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return target


def make_handler(reports_dir: Path, token: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "update-receiver/0.1"

        def log_message(self, fmt, *args):  # route through logging instead of stderr
            log.info("%s %s", self.address_string(), fmt % args)

        def _reply(self, code: int, text: str = "") -> None:
            body = text.encode()
            self.send_response(code)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)

        def do_GET(self):
            if self.path == "/healthz":
                self._reply(200, "ok\n")
            else:
                self._reply(404, "not found\n")

        def do_POST(self):
            m = re.fullmatch(r"/reports/([^/?#]+)", self.path)
            if not m or not NAME_RE.match(m.group(1)):
                return self._reply(404, "use POST /reports/<name>\n")
            name = m.group(1)

            auth = self.headers.get("Authorization", "")
            given = auth[7:] if auth.startswith("Bearer ") else ""
            if not hmac.compare_digest(given.encode(), token.encode()):
                return self._reply(401, "bad or missing token\n")

            if self.headers.get("Transfer-Encoding", "").strip().lower() == "chunked":
                # OpenWrt's uclient-fetch always sends its body this way
                try:
                    body = read_chunked(self.rfile, MAX_BODY)
                except ValueError as exc:
                    return self._reply(400, f"{exc}\n")
                if body is None:
                    return self._reply(413, "report too large\n")
            else:
                try:
                    length = int(self.headers.get("Content-Length", ""))
                except ValueError:
                    return self._reply(411, "Content-Length required\n")
                if length <= 0 or length > MAX_BODY:
                    return self._reply(413, "report too large\n")
                body = self.rfile.read(length)

            try:
                report = json.loads(body.decode("utf-8-sig"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                return self._reply(400, f"invalid JSON: {exc}\n")
            problem = validate_report(report)
            if problem:
                return self._reply(422, problem + "\n")

            save_report(reports_dir, name, report)
            log.info("saved report %s (%d updates)", name, len(report["updates"]))
            self._reply(204)

    return Handler


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--listen", default="0.0.0.0:8765", help="host:port to listen on (default 0.0.0.0:8765)")
    p.add_argument("--reports-dir", type=Path, default=Path("/var/lib/update-checker/reports"))
    p.add_argument("--token-file", type=Path, required=True)
    p.add_argument("--tls-cert", type=Path, help="serve HTTPS with this certificate (optional)")
    p.add_argument("--tls-key", type=Path, help="private key for --tls-cert")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = args.token_file.read_text().strip()
    if len(token) < 16:
        p.error("the token must be at least 16 characters")

    host, _, port = args.listen.rpartition(":")
    httpd = ThreadingHTTPServer((host or "0.0.0.0", int(port)), make_handler(args.reports_dir, token))
    if args.tls_cert:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(args.tls_cert, args.tls_key)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    log.info("listening on %s, saving reports to %s", args.listen, args.reports_dir)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
