"""Check local API coverage reporting against a disposable site on loopback."""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Site(BaseHTTPRequestHandler):
    visits = []

    def do_GET(self):
        self.visits.append(self.path)
        body = {
            "/robots.txt": b"User-agent: *\nDisallow: /omitted\n",
            "/": b'<html><body><p>Start page for a test.</p><a href="/omitted">Skip</a></body></html>',
        }.get(self.path)
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", "text/plain" if self.path == "/robots.txt" else "text/html")
        self.end_headers()
        self.wfile.write(body or b"missing")


def check(exe):
    with ThreadingHTTPServer(("127.0.0.1", 0), Site) as site:
        threading.Thread(target=site.serve_forever, daemon=True).start()
        target = f"http://127.0.0.1:{site.server_port}/"
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        env = dict(os.environ, FIRECRAWL_CLOUD="off", FIRECRAWL_LOCAL_BROWSER="never")
        proc = subprocess.Popen([exe, "serve", "--port", str(port), "--allow-private"], env=env)
        try:
            for _ in range(100):
                try:
                    with urllib.request.urlopen(base + "/health", timeout=1):
                        break
                except OSError:
                    time.sleep(0.1)
            body = json.dumps({"url": target, "sitemap": "skip", "limit": 3}).encode()
            req = urllib.request.Request(base + "/v2/crawl", body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as r:
                job_id = json.load(r)["id"]
            for _ in range(150):
                with urllib.request.urlopen(base + "/v2/crawl/" + job_id, timeout=3) as r:
                    job = json.load(r)
                if job["status"] == "completed":
                    break
                time.sleep(0.1)
            assert job["status"] == "completed" and job["completed"] == 1, job
            assert job["errors"] == [] and "/omitted" not in Site.visits, job
            assert job.get("robotsBlocked") == [target + "omitted"], job
            print("PASS: one page read, one omission reported and never fetched")
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            site.shutdown()


if __name__ == "__main__":
    check(sys.argv[1])
