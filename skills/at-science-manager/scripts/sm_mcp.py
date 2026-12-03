"""ScienceManager MCP server. Only UTF-8 JSON-RPC frames go to stdout."""
import sys

if __name__ == "__main__":
    wire = sys.stdout.buffer
    sys.stdout = sys.stderr

import json
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

from science_core import tools
from science_core.schema import require
from science_core.reading import resource_list, resource_read
from project_registry import project_key
from science_core.version import SCIENCE_MANAGER_VERSION
from core import project_root

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
INSTRUCTIONS = ("从会话绝对目录 working_dir 操作当前 AT 项目。新建或修改 Idea 只保存条目，用户要求时才比较论文。"
                "替换不同 PDF 前征得用户确认。软删前调用 preview_delete 展示影响并确认。"
                "ENTRY_LOCKED 按 remaining 等待后重读，REVISION_CONFLICT 重读条目或关系图再合并。"
                "按 skipped_locked_groups 报告跳过的区块。复核、区块锁、永久清空、启动授权和执行仅限网页。")


def boundaries(roots):
    if roots is None or roots == []:
        return []
    require(isinstance(roots, list), "宿主 roots 无效")
    allowed = []
    for row in roots:
        require(isinstance(row, dict) and isinstance(row.get("uri"), str), "宿主 root URI 无效")
        uri = urlsplit(row["uri"])
        if uri.scheme == "file" and uri.netloc.lower() in ("", "localhost"):
            path = Path(url2pathname(uri.path))
            if path.is_absolute():
                allowed.append(path.resolve())
    require(allowed, "宿主未提供有效的本机工作区")
    return allowed


class Server:
    def __init__(self, output):
        self.output = output
        self.version = None
        self.ready = False
        self.use_roots = False
        self.pending = {}
        self.serial = 0
        self.working_dirs = set()

    def emit(self, **data):
        frame = json.dumps({"jsonrpc": "2.0", **data}, ensure_ascii=False, allow_nan=False)
        self.output.write((frame + "\n").encode("utf-8", errors="backslashreplace"))
        self.output.flush()

    def error(self, rid, code, message):
        self.emit(id=rid, error={"code": code, "message": message})

    def projects(self, allowed):
        # roots may name a role subdirectory. Recheck session paths against fresh roots
        # on every request, including reads of a URI the client already knows.
        candidates = set(allowed) | self.working_dirs
        if not allowed:
            candidates.add(Path.cwd())
        result = {}
        for path in candidates:
            if not path.is_dir() or (allowed and not any(path.is_relative_to(r) for r in allowed)):
                continue
            try:
                root = project_root(path)
            except ValueError:
                continue
            result[project_key(root)] = root
        return result

    def operation(self, rid, method, params, roots=None, root_error=False):
        try:
            require(not root_error, "查询宿主工作区失败，请重试")
            allowed = boundaries(roots)
            if method.startswith("resources/"):
                projects = self.projects(allowed)
                if method == "resources/list":
                    result = resource_list(projects, params.get("cursor"))
                else:
                    result = resource_read(projects, params["uri"])
                return self.emit(id=rid, result=result)
            args = params["arguments"]
            path = Path(args["working_dir"])
            require(path.is_absolute() and path.is_dir(), "working_dir 必须是存在的绝对目录")
            path = path.resolve()
            require(not allowed or any(path.is_relative_to(r) for r in allowed), "working_dir 不在宿主工作区内")
            result = tools.call(project_root(path), params["name"], args)
            self.working_dirs.add(path)
            failed = False
        except (ValueError, TypeError, KeyError, OSError, AttributeError, RecursionError) as exc:
            if method.startswith("resources/"):
                missing = getattr(exc, "code", None) == "NOT_FOUND" or isinstance(exc, FileNotFoundError)
                return self.error(rid, -32002 if missing else -32602, str(exc))
            default = "NOT_FOUND" if isinstance(exc, FileNotFoundError) else "INVALID"
            result = dict(ok=False, code=getattr(exc, "code", default), error=str(exc), **getattr(exc, "details", {}))
            failed = True
        reply = {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
        if failed:
            reply["isError"] = True
        if self.version in VERSIONS[:2]:
            reply["structuredContent"] = result
        self.emit(id=rid, result=reply)

    def frame(self, msg):
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return self.error(None, -32600, "Invalid Request")
        rid = msg.get("id")
        method = msg.get("method")
        if method is None and isinstance(rid, str) and rid in self.pending:
            request = self.pending.pop(rid)
            response = msg.get("result")
            valid = isinstance(response, dict) and "roots" in response and "error" not in msg
            return self.operation(*request, roots=response["roots"] if valid else None, root_error=not valid)
        if not isinstance(method, str) or ("id" in msg and type(rid) not in (int, str)):
            return self.error(None, -32600, "Invalid Request")
        if "id" not in msg:
            if method == "notifications/initialized" and self.version:
                self.ready = True
            return
        params = msg.get("params", {})
        try:
            if not isinstance(params, dict):
                raise ValueError("params 应为对象")
            if method == "initialize":
                wanted = params["protocolVersion"]
                if not isinstance(wanted, str):
                    raise ValueError("protocolVersion 应为字符串")
                self.version = wanted if wanted in VERSIONS else VERSIONS[0]
                caps = params.get("capabilities")
                if caps is None:
                    caps = {}
                if not isinstance(caps, dict):
                    raise ValueError("capabilities 应为对象")
                self.use_roots = isinstance(caps.get("roots"), dict)
                result = {"protocolVersion": self.version, "capabilities": {"tools": {}, "resources": {}},
                          "serverInfo": {"name": "agent-team-science", "version": SCIENCE_MANAGER_VERSION},
                          "instructions": INSTRUCTIONS}
            elif method == "ping":
                result = {}
            elif not self.ready:
                return self.error(rid, -32002, "Server not initialized")
            elif method == "tools/list":
                result = {"tools": list(tools.TOOLS.values())}
            elif method in ("tools/call", "resources/list", "resources/read"):
                if method == "tools/call":
                    spec = tools.TOOLS.get(params["name"])
                    if not spec:
                        raise ValueError("未知科研工具")
                    tools.validate(params.get("arguments", {}), spec["inputSchema"])
                elif method == "resources/read" and not isinstance(params.get("uri"), str):
                    raise ValueError("需要资源 URI")
                if self.use_roots:
                    self.serial += 1
                    key = f"roots-{self.serial}"
                    self.pending[key] = (rid, method, params)
                    return self.emit(id=key, method="roots/list", params={})
                return self.operation(rid, method, params)
            else:
                return self.error(rid, -32601, "Method not found")
            self.emit(id=rid, result=result)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            self.error(rid, -32602, str(exc))


def invalid_constant(value):
    raise ValueError(f"非法 JSON 数值 {value}")


if __name__ == "__main__":
    server = Server(wire)
    for line in sys.stdin.buffer:
        try:
            message = json.loads(line.decode("utf-8"), parse_constant=invalid_constant)
        except (ValueError, UnicodeError, RecursionError):
            server.error(None, -32700, "Parse error")
            continue
        server.frame(message)
