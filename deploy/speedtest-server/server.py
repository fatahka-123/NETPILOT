"""NetPilot speed test server — a tiny, dependency-free server for the NetPilot Speed Test.

Run it close to your customers (a small server in Nairobi, or a mini PC at the Starlink site) so the test measures
the customer's real line, like Ookla does with its local servers. Put HTTPS in front of it (see docker-compose.yml)
and set its address in NetPilot: Admin → Settings → speedtest.server_url (or SPEEDTEST_SERVER_URL on Render).

Endpoints (same as NetPilot's own):  GET /ping/   GET /download/?size=<MB, 1–100>   POST /upload/
Settings (environment variables):
  PORT                 default 8080
  ALLOWED_ORIGINS      comma-separated NetPilot web addresses allowed to use it, e.g.
                       https://netpilot-ssoe.onrender.com,https://app.netpilot.co.ke   (default: any site)
  SPEEDTEST_HOURLY_MB  data allowance per device per hour, default 3000
"""
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PORT = int(os.environ.get("PORT", "8080"))
ORIGINS = [o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
BUDGET = max(50, int(os.environ.get("SPEEDTEST_HOURLY_MB", "3000"))) * 1024 * 1024
CHUNK = os.urandom(1024 * 1024)  # incompressible
MAX = 100 * 1024 * 1024

_used: dict[tuple[str, int], int] = {}
_lock = threading.Lock()


def spend(ip: str, nbytes: int) -> bool:
    hour = int(time.time() // 3600)
    with _lock:
        for k in [k for k in _used if k[1] < hour]:
            del _used[k]
        _used[(ip, hour)] = _used.get((ip, hour), 0) + nbytes
        return _used[(ip, hour)] <= BUDGET


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "NetPilotSpeed/1"

    def log_message(self, *args):  # keep logs quiet; a test makes many requests
        pass

    def client_ip(self):
        fwd = self.headers.get("X-Forwarded-For")
        return fwd.split(",")[0].strip() if fwd else self.client_address[0]

    def cors(self):
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if not ORIGINS:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Timing-Allow-Origin", "*")
        elif origin in ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Timing-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Cache-Control", "no-store, no-transform")

    def small(self, code, body=b"", ctype="text/plain"):
        self.send_response(code)
        self.cors()
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.cors()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "86400")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        url = urlparse(self.path)
        path = url.path.rstrip("/") + "/"
        if path in ("/ping/", "/"):
            return self.small(200, b"pong")
        if path == "/download/":
            try:
                mb = int(parse_qs(url.query).get("size", ["10"])[0])
            except ValueError:
                mb = 10
            size = max(1, min(mb, 100)) * 1024 * 1024
            if not spend(self.client_ip(), size):
                return self.small(429, b"Speed test limit reached for this hour.")
            self.send_response(200)
            self.cors()
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            sent = 0
            try:
                while sent < size:
                    n = min(len(CHUNK), size - sent)
                    self.wfile.write(CHUNK if n == len(CHUNK) else CHUNK[:n])
                    sent += n
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True  # the browser stopped the test: normal
            return
        self.small(404, b"Not found")

    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/") + "/"
        length = int(self.headers.get("Content-Length") or 0)
        if path != "/upload/" or length < 0 or length > MAX:
            self.close_connection = True
            return self.small(404 if path != "/upload/" else 413, b"")
        if not spend(self.client_ip(), length):
            self.close_connection = True
            return self.small(429, b"Speed test limit reached for this hour.")
        left = length
        try:
            while left > 0:
                got = self.rfile.read(min(1024 * 1024, left))
                if not got:
                    break
                left -= len(got)
        except (BrokenPipeError, ConnectionResetError):
            return
        self.small(200, b'{"received_bytes": %d}' % (length - left), "application/json")


if __name__ == "__main__":
    print(f"NetPilot speed test server on port {PORT} (allowed sites: {', '.join(ORIGINS) or 'any'})", flush=True)
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
