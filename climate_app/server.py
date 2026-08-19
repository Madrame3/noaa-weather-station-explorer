import json
import mimetypes
import os
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .analysis import read_csv, walter_lieth_svg, wind_rose_svg
from .config import EXPORT_DIR, HOST, PORT, STATIC_DIR
from .db import get_job, init_db, list_jobs
from .jobs import cancel_job, make_archive, resume_job, start_job
from .isd import search_isd_stations
from .noaa import search_noaa_stations


class Handler(BaseHTTPRequestHandler):
    server_version = "ClimateStationExplorer/0.2.4"

    def log_message(self, fmt, *args):
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    def _json(self, value, status=200):
        body = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/health":
            return self._json({"ok": True, "version": "0.2.4"})
        if path == "/api/jobs":
            return self._json(list_jobs())
        if path.startswith("/api/jobs/"):
            if path.endswith("/archive"):
                job_id = path.split("/")[-2]
                archive = make_archive(job_id)
                return self._file(archive, attachment=True) if archive else self.send_error(404)
            job = get_job(path.rsplit("/", 1)[-1])
            return self._json(job or {"error": "not found"}, 200 if job else 404)
        if path.startswith("/exports/"):
            return self._serve_export(path)
        if path.startswith("/view/"):
            relative = path.removeprefix("/view/")
            target = (EXPORT_DIR / relative).resolve()
            if EXPORT_DIR.resolve() not in target.parents or not target.is_file():
                return self.send_error(404)
            return self._file(target, attachment=False)
        return self._serve_static(path)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            body = self._body()
            if path == "/api/stations/search":
                source = body.get("source", "noaa_ghcnd")
                if source == "noaa_ghcnd":
                    stations, truncated = search_noaa_stations(body["geometry"])
                elif source == "noaa_isd":
                    stations, truncated = search_isd_stations(body["geometry"])
                else:
                    raise ValueError("不支持的数据源")
                return self._json({"stations": stations, "truncated": truncated, "limit": 500})
            if path == "/api/jobs":
                return self._json({"job_id": start_job(body)}, 202)
            if path.endswith("/cancel"):
                cancel_job(path.split("/")[-2]); return self._json({"ok": True})
            if path.endswith("/resume"):
                return self._json({"ok": resume_job(path.split("/")[-2])})
            if path == "/api/charts":
                rows = read_csv(body["csv_path"])
                svg = wind_rose_svg(rows, body.get("title", "Wind rose")) if body.get("type") == "wind_rose" else walter_lieth_svg(rows, body.get("title", "Climate overview"))
                return self._json({"svg": svg})
            self._json({"error": "not found"}, 404)
        except Exception as exc:
            self._json({"error": str(exc)}, 400)

    def _serve_static(self, path):
        relative = "index.html" if path in ("", "/") else path.lstrip("/")
        target = (STATIC_DIR / relative).resolve()
        if STATIC_DIR.resolve() not in target.parents and target != STATIC_DIR.resolve():
            return self.send_error(403)
        if not target.exists() or not target.is_file():
            target = STATIC_DIR / "index.html"
        self._file(target)

    def _serve_export(self, path):
        relative = path.removeprefix("/exports/")
        target = (EXPORT_DIR / relative).resolve()
        if EXPORT_DIR.resolve() not in target.parents or not target.is_file():
            return self.send_error(404)
        self._file(target, attachment=True)

    def _file(self, target, attachment=False):
        payload = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(target.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(payload)))
        if attachment:
            self.send_header("Content-Disposition", f'attachment; filename="{target.name}"')
        self.end_headers(); self.wfile.write(payload)


def main():
    init_db()
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 10048 or getattr(exc, "errno", None) in (48, 98):
            print(f"启动失败：端口 {PORT} 已被占用。Climate Station Explorer 可能已经在运行，请使用已有浏览器页面或先关闭旧启动窗口。")
            return
        raise
    url = f"http://{HOST}:{PORT}"
    print(f"Climate Station Explorer 已启动：{url}")
    if os.environ.get("CLIMATE_NO_BROWSER") != "1":
        threading.Timer(0.7, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在退出…")
    finally:
        server.server_close()
