"""Local-only author desk. Read a trusted private manifest, never serve a directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import traceback
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import ew_ledger
from ew_library import Library
from ew_project import Project
from ew_records import Records, Invalid

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
ASSETS = {"index.html", "app.js", "common.js", "store.js", "panel.js", "library.js", "journal.js",
          "base.css", "panel.css", "library.css", "journal.css"}
MIME = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}
APP = "EvidenceWeave"
HOST = "127.0.0.1"
PORT = 8771
MAX_REQUEST = 20 * 1024 * 1024


def pack(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf8")


def workspace_id(directory):
    return hashlib.sha256(os.fsencode(os.path.normcase(str(directory.resolve())))).hexdigest()


def byte_range(header, length):
    """One browser PDF request, inclusive bounds."""
    if not header:
        return (0, length - 1)
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
    if not match or not any(match.groups()):
        raise ValueError("Invalid byte range")
    lo, hi = match.groups()
    if not lo:
        start = max(length - int(hi), 0)
        end = length - 1
    else:
        start = int(lo)
        end = min(int(hi), length - 1) if hi else length - 1
    if start > end:
        raise ValueError("Unsatisfiable range")
    return start, end


class Desk(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True
    request_queue_size = 24

    def __init__(self, project, state=None, port=PORT):
        self.project = project
        self.store = Records(project, state)
        self.library = Library(project)
        self.dataset = project.dataset
        self.workspace = workspace_id(self.store.folder)
        self.session = secrets.token_urlsafe(32)
        self.public = pack({**project.data, "hasSemantic": False, "workspace": self.workspace})
        super().__init__((HOST, port), Handler)
        self.host = f"{HOST}:{self.server_port}"
        self.origin = "http://" + self.host

    def server_close(self):
        super().server_close()
        self.library.close()


class Handler(BaseHTTPRequestHandler):
    server_version = APP
    sys_version = ""
    timeout = 15

    def log_message(self, fmt, *args):
        # Avoid putting manuscript text, searches, or roles in access logs.
        pass

    def start(self, code, length, mime, headers=None):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; "
                         "style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; "
                         "font-src 'self'; object-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        for name, value in (headers or {}).items():
            self.send_header(name, str(value))
        self.end_headers()

    def reply(self, code, data, mime="application/json; charset=utf-8", headers=None):
        body = data if isinstance(data, bytes) else pack(data)
        self.start(code, len(body), mime, headers)
        if self.command != "HEAD":
            self.wfile.write(body)

    def error(self, code, text):
        self.reply(code, {"error": text})

    def pdf(self, key):
        if key not in self.server.project.files:
            return self.error(404, "未登记这份 PDF")
        try:
            file = self.server.project.open_pdf(key)
        except (OSError, ValueError):
            return self.error(409, "原文缺失或内容已变，请检查登记版本")
        with file:
            size = os.fstat(file.fileno()).st_size
            headers = {"Accept-Ranges": "bytes", "Content-Disposition": f'inline; filename="{key}.pdf"'}
            block = self.headers.get("Range", "")
            try:
                start, end = byte_range(block, size)
            except ValueError:
                return self.reply(416, b"", "application/pdf", {"Content-Range": f"bytes */{size}"})
            if block:
                headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            remain = end - start + 1
            self.start(206 if block else 200, remain, "application/pdf", headers)
            if self.command != "HEAD":
                file.seek(start)
                while remain:
                    buf = file.read(min(remain, 128 * 1024))
                    if not buf:
                        break
                    self.wfile.write(buf)
                    remain -= len(buf)

    def get_resource(self, path, query):
        server = self.server
        if path == "/api/status":
            return self.reply(200, {"app": APP, "dataset": server.dataset, "workspace": server.workspace})
        if path == "/api/project":
            return self.reply(200, server.public)
        if path in {"/api/records", "/api/history", "/api/export"}:
            if (self.headers.get("X-Review-Dataset") != server.dataset or
                    self.headers.get("X-Review-Workspace") != server.workspace):
                return self.identity_error()
        if path == "/api/records":
            after = int(query.get("after", "0"))
            return self.reply(200, {**server.store.query(after=after), "session": server.session,
                                    "workspace": server.workspace})
        if path == "/api/history":
            result = server.store.query(scope=query.get("scope"), all_events=True)
            return self.reply(200, {**result, "workspace": server.workspace})
        if path == "/api/search":
            return self.reply(200, server.library.search(query.get("q", ""), query.get("doc", ""),
                                                         query.get("mode", "keyword")))
        if path == "/api/text":
            return self.reply(200, server.library.text(query.get("doc", ""), int(query.get("page", "1"))))
        if path == "/api/ledger":
            share = query.get("share", "0")
            if share not in {"0", "1"}:
                return self.error(400, "公开链接选项无效")
            data = ew_ledger.render(server.project, tag=query.get("tag", ""), item=query.get("item", ""),
                                    group=query.get("group", ""), share=(share == "1"), base=server.origin)
            return self.reply(200, data.encode("utf8"), "text/markdown; charset=utf-8")
        if path == "/api/export":
            import ew_notes
            fmt = query.get("format", "notes")
            text = ew_notes.render(server.project, server.store.query()["records"],
                                   role=query.get("role", ""), format=fmt)
            mime = "text/tab-separated-values" if fmt == "tsv" else "text/markdown"
            return self.reply(200, text.encode("utf8"), mime + "; charset=utf-8", headers={
                "X-Review-Dataset": server.dataset, "X-Review-Workspace": server.workspace})
        if path.startswith("/pdf/"):
            return self.pdf(path[5:])
        name = path[1:] or "index.html"
        if name in ASSETS:
            f = WEB / name
            if f.is_file() and f.resolve().parent == WEB:
                return self.reply(200, f.read_bytes(), MIME[f.suffix] + "; charset=utf-8")
        return self.error(404, "没有这个资源")

    def identity_error(self):
        self.reply(409, {"code": "review_identity", "error": "稿件或记录目录不一致，请先备份再刷新"})

    def post_resource(self, path):
        if path not in {"/api/save", "/api/snapshot", "/api/stop"}:
            return self.error(404, "没有这个接口")
        server = self.server
        if self.headers.get("Origin") != server.origin:
            return self.error(403, "请从本机审阅台保存")
        if not secrets.compare_digest(self.headers.get("X-Review-Session", "").encode("utf8"), server.session.encode()):
            return self.error(403, "页面会话已更新，请重新连接")
        if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
            return self.error(415, "此接口需要 JSON")
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= MAX_REQUEST:
            return self.error(413, "请求为空或超过 20 MiB")
        data = json.loads(self.rfile.read(length).decode("utf8"))
        if (not isinstance(data, dict) or data.get("dataset") != server.dataset or
                data.get("workspace") != server.workspace):
            return self.identity_error()
        if path == "/api/save":
            return self.reply(200, {**server.store.write(data), "workspace": server.workspace})
        if path == "/api/snapshot":
            file = server.store.backup()
            return self.reply(200, {"dataset": server.dataset, "workspace": server.workspace,
                                    "path": file.name})
        self.reply(200, {"stopping": True})
        threading.Thread(target=server.shutdown, daemon=True).start()

    def dispatch(self):
        try:
            if (self.headers.get_all("Host") != [self.server.host] or
                    self.headers.get("Origin", self.server.origin) != self.server.origin):
                return self.error(403, "仅允许同源本机访问")
            url = urlsplit(self.path)
            if url.scheme or url.netloc:
                return self.error(400, "无效本机地址")
            if self.command == "POST":
                return self.post_resource(url.path)
            values = parse_qs(url.query, max_num_fields=16)
            return self.get_resource(url.path, {k: v[-1] for k, v in values.items()})
        except Invalid as exc:
            self.error(400, str(exc))
        except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
            self.error(400, "请核对编号、页码和请求格式")
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, TimeoutError):
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self.error(500, "请求未完成，请保留当前页面并重试")

    do_GET = do_HEAD = do_POST = dispatch


def local_request(port, path, packet=None, session="", *, headers=None):
    """Loopback only. Do not follow redirects, use proxies, or spawn a browser."""
    con = HTTPConnection(HOST, port, timeout=3)
    try:
        if packet is not None:
            con.request("POST", path, body=pack(packet), headers={"Content-Type": "application/json",
                        "Origin": f"http://{HOST}:{port}", "X-Review-Session": session})
        else:
            con.request("GET", path, headers=headers or {})
        reply = con.getresponse()
        if reply.status != 200:
            raise RuntimeError("端口对应的本机服务不匹配")
        return json.loads(reply.read(100_000))
    finally:
        con.close()


def running(port, project, state):
    # On Windows an unused loopback port may produce a timeout instead of a refusal.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(.20)
        if sock.connect_ex((HOST, port)) != 0:
            return False
    try:
        info = local_request(port, "/api/status")
    except Exception as exc:
        raise RuntimeError(f"{port} 端口已有其他程序，请选择别的端口") from exc
    if info != {"app": APP, "dataset": project.dataset, "workspace": workspace_id(state)}:
        raise RuntimeError(f"{port} 端口对应其他稿件或记录目录，未更改已运行的服务")
    return True


def launch(manifest, project, state, port):
    if running(port, project, state):
        return
    state.mkdir(exist_ok=True, parents=True)
    opts = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    args = [sys.executable, "-B", "-X", "utf8", "-u", str(ROOT / "desk.py"), str(manifest),
            "--port", str(port), "--state-dir", str(state)]
    with (state / "service.log").open("ab") as log:
        child = subprocess.Popen(args, cwd=ROOT, stdin=subprocess.DEVNULL, stderr=log, stdout=log, **opts)
    for _ in range(120):
        if child.poll() is not None:
            break
        if running(port, project, state):
            return
        time.sleep(.15)
    raise RuntimeError("未能启动，请查看记录目录的 service.log")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--state-dir", type=Path, help="private notes folder (default: state next to the manifest)")
    parser.add_argument("--port", type=int, default=PORT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--start", action="store_true", help="start once in the background, or reuse the same project")
    mode.add_argument("--stop", action="store_true", help="stop only the matching local project and state directory")
    mode.add_argument("--check", action="store_true", help="check files and print the dataset without creating records")
    args = parser.parse_args()
    if not (0 <= args.port <= 65535) or (args.port == 0 and (args.start or args.stop)):
        parser.error("Choose a valid port (zero only for a foreground server)")
    manifest = args.manifest.resolve()
    project = Project(manifest)
    state = (args.state_dir or project.state).resolve()
    if state.is_relative_to(ROOT) or manifest.is_relative_to(ROOT):
        parser.error("请将稿件和作者记录保存在代码目录外")
    missing = [name for name in ASSETS if not (WEB / name).is_file()]
    if missing and not args.stop:
        parser.error("审阅台资源不完整 " + ", ".join(missing))
    if args.check:
        print(project.data["name"], len(project.data["items"]), project.dataset)
        return
    if args.start:
        launch(manifest, project, state, args.port)
        print(f"http://{HOST}:{args.port}/")
        return
    if args.stop:
        if running(args.port, project, state):
            creds = local_request(args.port, "/api/records?after=9223372036854775807", headers={
                "X-Review-Dataset": project.dataset, "X-Review-Workspace": workspace_id(state)})
            local_request(args.port, "/api/stop", {"dataset": project.dataset, "workspace": workspace_id(state)}, creds["session"])
        print("服务已停止")
        return
    with Desk(project, state, args.port) as server:
        print(server.origin + "/", flush=True)
        try:
            server.serve_forever(poll_interval=.25)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(str(exc))

