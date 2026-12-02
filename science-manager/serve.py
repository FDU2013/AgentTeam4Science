"""Local ScienceManager web service."""

import argparse
import csv
from functools import lru_cache
import hashlib
import json
import mimetypes
import os
import subprocess
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parent / "skills"
sys.path[:0] = [
    str(SKILLS / "at-init-team/scripts"),
    str(SKILLS / "at-science-manager/scripts"),
    str(SKILLS / "at-receive-message/scripts"),
]
from core import project
from project_registry import Registry
from chat_core.tasks_bridge import snapshots
from science_core import engine
from science_core.schema import Problem, require, safe, token
from science_core.store import encode, get, opened, read
from science_core.version import default_skill_dir, installed_status

CSP = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
SUMMARY = (
    "sandbox; default-src 'none'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self'; "
    "script-src 'none'; object-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'"
)
STATIC = {"/" + n: HERE / n for n in ("index.html", "style.css", "app.js", "render.js")}
STATIC["/"] = HERE / "index.html"
STATIC["/markdown-it.min.js"] = HERE.parent / "dev-visual/vendor/markdown-it.min.js"


def pick(kind):
    return subprocess.check_output(
        [sys.executable, "-B", "-X", "utf8", str(HERE / "picker.py"), kind],
        encoding="utf-8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).strip()


@lru_cache(maxsize=6)
def render_pdf(path, page, modified_ns, size):
    # mtime and size invalidate cached pages after an edit of the managed original.
    if os.name != "nt":
        return {"native_viewer": True}
    cmd = [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "RemoteSigned",
        "-File",
        str(HERE / "render-pdf.ps1"),
        "-DocumentPath",
        str(path),
        "-PageNumber",
        str(page),
    ]
    result = subprocess.run(
        cmd, capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
    if result.returncode:
        raise Problem("系统阅读组件无法渲染此页，可打开 PDF 原文", "PDF_PREVIEW_UNAVAILABLE", 422)
    return json.loads(result.stdout)


def records(entry):
    return [*entry["docs"].values(), *entry["data_tables"], *entry["artifacts"]]


def asset_path(base, entry, rel):
    require(any(r.get("rel_path") == rel for r in records(entry)), "未登记的托管文件")
    require(rel.startswith("assets/" + entry["id"] + "/"), "错误的附件归属")
    return safe(base, rel)


def is_library_write(method, parts):
    if method == "GET":
        return False
    if method == "POST":
        if parts == ["api", "projects", "pick"]:
            return False
        if len(parts) == 4 and parts[:2] == ["api", "projects"] and parts[3] in ("select", "remove"):
            return False
        if (
            len(parts) == 6
            and parts[:2] == ["api", "projects"]
            and parts[3] == "entries"
            and parts[5] in ("open-folder", "unlock")
        ):
            return False
        if (
            len(parts) == 7
            and parts[:2] == ["api", "projects"]
            and parts[3] == "entries"
            and parts[5:] == ["launch", "inspect"]
        ):
            return False
    return True


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        if sys.stderr is not None:
            super().log_message(fmt, *args)

    def reply(
        self,
        status,
        body=b"",
        mime="application/json; charset=utf-8",
        *,
        policy=CSP,
        tag=None,
        attachment=False,
    ):
        self.send_response(status)
        for k, v in {
            "Content-Type": mime,
            "Content-Length": str(len(body)),
            "Cache-Control": "no-cache",
            "Content-Security-Policy": policy,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        }.items():
            self.send_header(k, v)
        if attachment:
            self.send_header("Content-Disposition", "attachment")
        if tag:
            self.send_header("ETag", tag)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def file(self, path, policy=CSP, attachment=False):
        ext = path.suffix.lower()
        mime = {
            ".html": "text/html; charset=utf-8",
            ".htm": "text/html; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".mjs": "text/javascript; charset=utf-8",
            ".md": "text/plain; charset=utf-8",
            ".txt": "text/plain; charset=utf-8",
            ".csv": "text/csv; charset=utf-8",
            ".tsv": "text/tab-separated-values; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".svg": "image/svg+xml; charset=utf-8",
            ".pdf": "application/pdf",
        }.get(ext, mimetypes.guess_type(str(path))[0] or "application/octet-stream")
        self.reply(200, path.read_bytes(), mime, policy=policy, attachment=attachment)

    def dispatch(self):
        method = self.command
        host = f"127.0.0.1:{self.server.server_port}"
        url = unquote(urlsplit(self.path).path)
        parts = url.strip("/").split("/")
        origin = self.headers.get("Origin")
        writing = method != "GET"
        opaque_resource = not writing and len(parts) >= 5 and parts[3] == "summary-view" and origin == "null"
        if (
            self.headers.get("Host") != host
            or (origin and origin != "http://" + host and not opaque_resource)
            or (writing and (origin != "http://" + host or self.headers.get("X-Science-Request") != "1"))
        ):
            return self.reply(403)
        try:
            ver = installed_status(self.server.skill_dir)
            if is_library_write(method, parts) and not ver["writable"]:
                raise Problem("运行 python install.py 同步技能后刷新", "VERSION_MISMATCH", 409)
            size = int(self.headers.get("Content-Length", "0"))
            require(0 <= size <= 4 * 1024 * 1024, "请求体过大")
            q = json.loads(self.rfile.read(size)) if writing and size else {}
            require(isinstance(q, dict), "请求需为 JSON 对象")
            registry = self.server.registry
            if method == "GET" and url in STATIC:
                return self.file(STATIC[url])
            if method == "GET" and url == "/api/health":
                out = {"app": "agent-team-science", "version": 1, "pid": os.getpid()}
            elif method == "GET" and url == "/api/version-status":
                out = ver
            elif url == "/api/projects" and method == "GET":
                out = registry.state()
            elif url == "/api/projects/pick" and method == "POST":
                if not registry.picking.acquire(blocking=False):
                    raise Problem("已有选择窗口打开", "PICKER_BUSY", 409)
                try:
                    folder = pick("directory")
                finally:
                    registry.picking.release()
                out = registry.select(folder=folder) if folder else registry.state()
            elif parts[:2] == ["api", "projects"] and len(parts) >= 4:
                pid = parts[2]
                route = parts[3:]
                if route == ["remove"] and method == "POST":
                    out = registry.remove(pid)
                else:
                    root = registry.root(pid)
                    out = self.project_route(root, pid, route, method, q)
                    if out is None:
                        return
            else:
                raise Problem("未知接口", "NOT_FOUND", 404)
            body = encode(out)
            tag = '"' + hashlib.sha256(body).hexdigest() + '"'
            if not writing and self.headers.get("If-None-Match") == tag:
                return self.reply(304, tag=tag)
            self.reply(200, body, tag=tag)
        except FileNotFoundError as exc:
            self.reply(404, encode({"error": str(exc), "code": "NOT_FOUND"}))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
            self.reply(
                getattr(exc, "status", 400),
                encode(
                    {
                        "error": str(exc),
                        "code": getattr(exc, "code", "INVALID"),
                        **getattr(exc, "details", {}),
                    }
                ),
            )

    do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = dispatch

    def project_route(self, root, pid, r, method, q):
        def act(op, **fields):
            return engine.execute(root, op, {**q, **fields}, human=True)

        if r == ["select"] and method == "POST":
            return self.server.registry.select(pid)
        if r == ["pick-file"] and method == "POST":
            if not self.server.registry.picking.acquire(blocking=False):
                raise Problem("已有选择窗口打开", "PICKER_BUSY", 409)
            try:
                return {"path": pick("directory" if q.get("directory") else "file")}
            finally:
                self.server.registry.picking.release()
        if r == ["snapshot"] and method == "GET":
            out = act("snapshot")
            # External editors change canonical assets independently of entry revisions.
            with opened(root) as base:
                stamps = {}
                for e in out["entries"]:
                    for doc in records(e):
                        if doc.get("bundle_dir"):
                            bundle = safe(base, doc["bundle_dir"])
                            paths = [p for p in bundle.rglob("*") if p.is_file()]
                        else:
                            paths = [safe(base, doc["rel_path"])]
                        for path in paths:
                            rel = path.relative_to(base).as_posix()
                            path = safe(base, rel)
                            try:
                                stat = path.stat()
                                stamps[rel] = [str(stat.st_mtime_ns), stat.st_size]
                            except FileNotFoundError:
                                stamps[rel] = None
                out["asset_stamps"] = stamps
            tasks, warnings, _ = snapshots(root, project(root))
            wanted = {tid for e in out["entries"] for tid in e.get("team_links", {}).get("task_ids", [])}
            out.update(
                tasks={
                    k: {"stage": v["stage"], "title": v["title"]} for k, v in tasks.items() if k in wanted
                },
                warnings=warnings,
            )
            return out
        if r == ["entries"] and method == "POST":
            require(q.get("kind") in ("paper", "idea"), "条目类型无效")
            return act("add-" + q["kind"])
        if r[0] == "entries" and len(r) >= 2:
            eid = token(r[1])
            if method == "PATCH" and len(r) == 2:
                require(type(q.get("expected_revision")) is int, "保存需要 expected_revision")
                return act("update", id=eid)
            actions = {
                "lock": "lock",
                "heartbeat": "heartbeat",
                "unlock": "unlock",
                "force-unlock": "force-unlock",
                "ingest": "ingest",
                "runs": "add-run",
                "delete": "delete",
                "register-launch": "register-launch",
            }
            if method == "POST" and len(r) == 3 and r[2] in actions:
                if r[2] in ("ingest", "runs", "register-launch", "delete") and not q.get("dry_run"):
                    require(type(q.get("expected_revision")) is int, "保存需要 expected_revision")
                return act(actions[r[2]], id=eid)
            if (
                method == "POST"
                and len(r) == 4
                and r[2] == "launch"
                and r[3] in ("inspect", "approve", "run")
            ):
                return act(r[3], id=eid)
            if method == "POST" and r[2:] == ["open-folder"]:
                with opened(root) as base:
                    e = get(base, eid)
                    if q.get("summary"):
                        rel = e["docs"]["summary_html"]["entry_rel_path"]
                        require(rel == f"assets/{eid}/summary/index.html", "资源路径无效")
                        subprocess.Popen(["explorer.exe", "/select,", str(safe(base, rel))])
                    elif q.get("rel_path"):
                        path = asset_path(base, e, q["rel_path"])
                        if q.get("locate") or path.suffix.lower() not in (
                            ".pdf",
                            ".md",
                            ".xlsx",
                            ".csv",
                            ".tsv",
                            ".txt",
                        ):
                            subprocess.Popen(["explorer.exe", "/select,", str(path)])
                        else:
                            os.startfile(path)
                    else:
                        require(e["workspace"]["dir"], "尚未登记代码目录")
                        path = (root / e["workspace"]["dir"]).resolve(strict=True)
                        require(path.is_dir(), "代码目录无效")
                        os.startfile(path)
                return {"opened": True}
        if r[0] == "relations":
            if method == "PUT" and len(r) == 1:
                return act("link")
            if method == "DELETE" and len(r) == 2:
                return act("unlink", id=r[1])
            if method == "POST" and len(r) == 3 and r[2] == "mark-review":
                return act("mark-review", id=r[1])
        if r == ["trash"] and method == "GET":
            return act("trash")
        if len(r) == 3 and r[0] == "trash" and method == "POST" and r[2] in ("restore", "purge"):
            return act(r[2], trash_id=r[1])
        if method == "GET" and len(r) == 3 and r[0] == "pdf-page":
            number = int(r[2])
            require(number >= 1, "页码从 1 开始")
            with opened(root) as base:
                e = get(base, token(r[1]))
                path = asset_path(base, e, e["docs"]["pdf"]["rel_path"])
                stat = path.stat()
            return render_pdf(path, number, stat.st_mtime_ns, stat.st_size)
        if method == "GET" and len(r) >= 3 and r[0] in ("assets", "summary-view", "table"):
            with opened(root) as base:
                e = get(base, token(r[1]))
                if r[0] == "summary-view":
                    bundle = e["docs"]["summary_html"]["bundle_dir"]
                    require(bundle == "assets/" + e["id"] + "/summary", "HTML 包路径无效")
                    return self.file(safe(safe(base, bundle), "/".join(r[2:])), SUMMARY)
                if r[0] == "table":
                    t = next((t for t in e["data_tables"] if t["id"] == r[2]), None)
                    require(t is not None, "数据表不存在")
                    path = asset_path(base, e, t["rel_path"])
                    if t["format"] in ("csv", "tsv"):
                        with path.open(encoding="utf-8-sig", newline="") as f:
                            rows = list(csv.reader(f, delimiter="," if t["format"] == "csv" else "\t"))
                    elif t["format"] == "json":
                        rows = read(path)
                    elif t["format"] == "md":
                        rows = path.read_text(encoding="utf-8-sig")
                    else:
                        rows = None
                    return {"table": t, "rows": rows}
                path = asset_path(base, e, "/".join(r))
                return self.file(
                    path,
                    (
                        "default-src 'none'; object-src 'self'; frame-ancestors 'self'"
                        if path.suffix.lower() == ".pdf"
                        else "default-src 'none'; frame-ancestors 'self'"
                    ),
                    attachment=path.suffix.lower()
                    not in (".pdf", ".md", ".csv", ".tsv", ".txt", ".png", ".jpg", ".jpeg", ".webp"),
                )
        raise Problem("未知项目接口", "NOT_FOUND", 404)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=47363)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--strict-port", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--skill-dir", type=Path, default=default_skill_dir())
    args = parser.parse_args()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError:
        if args.strict_port:
            raise
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    with server:
        server.registry = Registry(args.project, application="AgentTeamScience")
        server.skill_dir = args.skill_dir
        url = f"http://127.0.0.1:{server.server_port}/"
        print(url, flush=True) if sys.stdout else None
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
