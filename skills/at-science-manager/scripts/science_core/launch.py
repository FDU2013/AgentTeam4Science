"""Candidate registration is portable. Execution approvals belong to this Windows account."""

import hashlib
import json
import os
import re
import subprocess
import threading
from pathlib import Path

from core import atomic, lock
from .schema import Problem, require, token
from .store import digest, encode, read

KINDS = {"bat", "cmd", "ps1", "lnk", "command"}


def candidate(row):
    kind = row.get("kind")
    require(kind in KINDS, "启动类型无效")
    target = row.get("executable" if kind == "command" else "target_path")
    require(isinstance(target, str) and target.strip(), "缺少启动目标")
    if kind != "command":
        require(Path(target).suffix.lower() == "." + kind, "启动类型与目标不一致")
    args = row.get("args", [])
    require(
        isinstance(args, list) and all(isinstance(a, str) and "\0" not in a for a in args),
        "参数应为字符串数组",
    )
    return {
        "id": token(row["id"]),
        "label": str(row.get("label") or target),
        "kind": kind,
        ("executable" if kind == "command" else "target_path"): target,
        "cwd": str(row.get("cwd") or "."),
        "args": args,
    }


def split_args(raw):
    import ctypes
    from ctypes import wintypes

    parse = ctypes.windll.shell32.CommandLineToArgvW
    parse.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    parse.restype = ctypes.POINTER(wintypes.LPWSTR)
    count = ctypes.c_int()
    buf = parse("entry " + raw, ctypes.byref(count))
    require(bool(buf), "快捷方式参数无法解析")
    try:
        return list(buf[: count.value])[1:]
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(buf, ctypes.c_void_p))


def build_command(row, exe, args):
    ext = Path(exe).suffix.lower()
    if ext in (".bat", ".cmd"):
        require(
            not any(re.search(r'[&|<>^%!"\r\n]', a) for a in [exe, *args]),
            "批处理路径或参数含危险字符",
        )
        comspec = os.environ.get("COMSPEC", "cmd.exe")
        quoted = " ".join(f'"{a}"' for a in [exe, *args])
        return f'"{comspec}" /d /v:off /c "call {quoted}"'
    if ext == ".ps1":
        return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "RemoteSigned", "-File", exe, *args]
    require(row["kind"] in ("command", "lnk") and ext in (".exe", ".com"), "未知的可执行类型")
    return [exe, *args]


def inspect(root, entry, row):
    import shutil

    kind = row["kind"]
    cwd = (root / row["cwd"]).resolve(strict=True)
    require(cwd.is_dir(), "工作目录无效")
    raw = row.get("target_path") or row["executable"]
    target = (cwd / raw).resolve()
    if kind == "command" and not target.exists() and Path(raw).name == raw:
        target = Path(shutil.which(raw) or target).resolve()
    require(target.is_file(), "启动文件不存在")
    args = list(row["args"])
    resolved = target
    if kind == "lnk":
        require(os.name == "nt", "快捷方式解析需要 Windows")
        script = (
            "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);"
            "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:SCIENCE_SHORTCUT);"
            "@{target=$s.TargetPath;args=$s.Arguments;cwd=$s.WorkingDirectory}|ConvertTo-Json -Compress"
        )
        obj = json.loads(
            subprocess.check_output(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                env=dict(os.environ, SCIENCE_SHORTCUT=str(target)),
                encoding="utf-8",
                timeout=10,
            )
        )
        resolved = Path(obj["target"]).resolve(strict=True)
        if obj["cwd"]:
            cwd = Path(obj["cwd"]).resolve(strict=True)
        args = split_args(obj["args"] or "") + args
    require(resolved.is_file() and cwd.is_dir(), "启动目标或工作目录无效")
    build_command(row, str(resolved), args)
    files = {str(target): digest(target), str(resolved): digest(resolved)}
    for arg in args:
        p = cwd / arg
        if p.is_file():
            files[str(p.resolve())] = digest(p)
    info = dict(
        project=str(root),
        project_id=read(root / "AT.json")["id"],
        entry_id=entry["id"],
        candidate=row["id"],
        target=str(target),
        resolved_target=str(resolved),
        args=args,
        cwd=str(cwd),
        hashes=files,
    )
    return info, hashlib.sha256(encode(info)).hexdigest()


def action(root, entry, op, q):
    row = next((r for r in entry["workspace"]["launch_candidates"] if r["id"] == q["candidate_id"]), None)
    require(row, "未登记的启动入口")
    info, fingerprint = inspect(root, entry, row)
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "AgentTeamScience"
    local.mkdir(parents=True, exist_ok=True)
    path = local / "launch-approvals.json"
    key = json.dumps([str(root), entry["id"], row["id"]], ensure_ascii=False)
    with lock(local / ".approvals.lock"):
        approvals = read(path) if path.exists() else {}
        if op == "inspect":
            return dict(info, fingerprint=fingerprint, approved=approvals.get(key) == fingerprint)
        if op == "approve":
            require(q.get("fingerprint") == fingerprint, "目标已变化，请重新检查")
            approvals[key] = fingerprint
            atomic(path, encode(approvals))
            return {"approved": True}
        if approvals.get(key) != fingerprint:
            raise Problem("请在网页重新检查并授权", "APPROVAL_REQUIRED", 403)
        cmd = build_command(row, info["resolved_target"], info["args"])
        if os.name == "nt" and q.get("console"):
            child = subprocess.Popen(
                cmd, cwd=info["cwd"], creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
            )
            threading.Thread(target=child.wait, daemon=True).start()
            return {"pid": child.pid, "console": True}
        logs = local / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        import time

        log_path = logs / f"{entry['id']}-{row['id']}-{int(time.time() * 1000)}.log"
        stream = log_path.open("wb")
        try:
            child = subprocess.Popen(
                cmd,
                cwd=info["cwd"],
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except BaseException:
            stream.close()
            raise

        def _reap(proc, fh):
            try:
                proc.wait()
            finally:
                fh.close()

        threading.Thread(target=_reap, args=(child, stream), daemon=True).start()
        exit_code = None
        try:
            exit_code = child.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            pass
        preview = ""
        if exit_code is not None:
            try:
                raw_log = log_path.read_bytes()[:2048]
                try:
                    preview = raw_log.decode("utf-8").strip()
                except UnicodeDecodeError:
                    import locale

                    preview = raw_log.decode(locale.getpreferredencoding(False) or "utf-8", "replace").strip()
            except OSError:
                preview = ""
        return {"pid": child.pid, "log_path": str(log_path), "exit_code": exit_code, "output_preview": preview}
