"""Local UI for the benchmark suite. Opening the dashboard only reads state."""
import argparse
import json
import re
import socket
import sys
import webbrowser
import shutil
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import islice
from urllib.parse import parse_qs, urlsplit

import providers
import reports
from sources import ROOT
from suite import ACTIVE, STAGES, Suite

PORT = 8765
ASSETS = {"/": ("index.html", "text/html"), "/ui.css": ("ui.css", "text/css"),
          "/archive.js": ("archive.js", "text/javascript"),
          "/ui.js": ("ui.js", "text/javascript")}


class DashboardServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send(self, code, body, mime="application/json", download=None):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(data)

    def local(self):
        port = self.server.server_port
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}") or (origin and origin != "http://" + host):
            self.send(403, dict(error="Nur auf diesem Rechner verfügbar."))
            return False
        return True

    def do_GET(self):
        if not self.local():
            return
        path = urlsplit(self.path).path
        if path in ASSETS:
            name, mime = ASSETS[path]
            self.send(200, (ROOT / "ui" / name).read_bytes(), mime)
        elif path == "/api/state":
            self.send(200, self.server.suite.snapshot())
        elif path == "/api/catalog":
            self.send(200, dict(providers=providers.NAMES,
                                efforts=list(providers.EFFORTS),
                                stages={key: row[:2] for key, row in STAGES.items()}))
        elif path == "/archiv" or path.startswith("/archiv/"):
            with self.server.suite.archive_lock:
                self.archive(path)
        elif match := re.fullmatch(r"/export/(\d{8}-\d{6}-[a-f0-9]{8})/(run\.json|[a-z]+\.jsonl)", path):
            key, name = match.groups()
            file = self.server.suite.directory / key / name
            if file.is_file():
                self.send(200, file.read_bytes(), "application/json" if name.endswith(".json") else "application/x-ndjson",
                          key + "-" + name)
            else:
                self.send(404, dict(error="Datei fehlt."))
        else:
            self.send(404, dict(error="Unbekannte Adresse."))

    def archive(self, path):
        query = parse_qs(urlsplit(self.path).query)
        store = self.server.suite
        if path.rstrip("/") == "/archiv":
            html = reports.index(store.snapshot()["runs"], query.get("q", [""])[0])
            self.send(200, html.encode(), "text/html")
            return
        match = re.fullmatch(r"/archiv/(\d{8}-\d{6}-[a-f0-9]{8})/(index\.html|lauf\.zip|([a-z]+)-([1-9]\d{0,5})\.html)", path)
        if not match or not (run := store.get_run(match[1])):
            self.send(404, dict(error="Dieser Lauf ist im Archiv nicht vorhanden."))
            return
        run_id, filename, stage, number = match.groups()
        folder = store.directory / run_id
        if filename == "index.html":
            download = query.get("download") == ["1"]
            html = reports.overview(run, "single" if download else "web")
            self.send(200, html.encode(), "text/html", run_id + ".html" if download else None)
        elif filename == "lauf.zip":
            if run["status"] in ACTIVE:
                self.send(409, dict(error="Der vollständige Export ist nach Laufende verfügbar."))
                return
            with tempfile.TemporaryFile() as output:
                reports.write_bundle(output, folder, run)
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(output.tell()))
                self.send_header("Content-Disposition", f'attachment; filename="{run_id}.zip"')
                self.end_headers()
                output.seek(0)
                shutil.copyfileobj(output, self.wfile)
        else:
            offset = (int(number)-1) * reports.PAGE_SIZE
            if stage not in run["results"] or offset >= max(1, run["results"][stage]["count"]):
                self.send(404, dict(error="Diese Ergebnisseite gibt es in diesem Lauf nicht."))
                return
            rows = reports.records(folder, run, stage)
            batch = list(islice(rows, offset, offset + reports.PAGE_SIZE))
            self.send(200, reports.detail(folder, run, stage, int(number), batch).encode(), "text/html")

    def do_POST(self):
        if not self.local():
            return
        try:
            if self.headers.get_content_type() != "application/json":
                raise ValueError("JSON erwartet.")
            length = int(self.headers.get("Content-Length", 0))
            if length < 1 or length > 16384:
                raise ValueError("Ungültige Nutzdaten.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("JSON-Objekt erwartet.")
            if self.path == "/api/start":
                reply = dict(id=self.server.suite.start(data))
            elif self.path == "/api/cancel":
                self.server.suite.cancel(data["id"])
                reply = dict(ok=True)
            elif self.path == "/api/delete":
                self.server.suite.delete(data["id"])
                reply = dict(ok=True)
            elif self.path == "/api/models":
                if data.get("provider") in providers.BIN:
                    reply = providers.cloud_catalog(data["provider"])
                else:
                    reply = providers.model_catalog(data["base"])
            elif self.path in ("/api/status", "/api/login") and data.get("provider") in providers.BIN:
                if self.path == "/api/login":
                    providers.login(data["provider"])
                    reply = dict(detail="Anmeldefenster geöffnet. Anschließend Kontostatus prüfen.")
                else:
                    reply = providers.status(data["provider"])
            else:
                self.send(404, dict(error="Unbekannte Aktion."))
                return
            self.send(200, reply)
        except Exception as exc:
            self.send(400, dict(error=str(exc)[:1200]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    address = f"http://127.0.0.1:{PORT}/"
    try:
        http = DashboardServer(("127.0.0.1", PORT), Handler)
    except OSError:
        import requests
        try:
            check = requests.get(address + "api/catalog", timeout=3).json()
            if "livecode" not in check["stages"]:
                raise ValueError()
        except Exception:
            sys.exit(f"Port {PORT} ist bereits belegt.")
        if args.open:
            webbrowser.open(address)
    else:
        http.suite = Suite()
        if args.open:
            webbrowser.open(address)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass

