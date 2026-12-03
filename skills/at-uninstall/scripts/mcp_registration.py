"""Per-host ownership and crash-recoverable registration of the two stdio servers."""
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

SCRIPTS = {"agent-team-chat": "at-receive-message/scripts/at_chat_mcp.py",
           "agent-team-science": "at-science-manager/scripts/sm_mcp.py"}
FORMAT = "agent-team/mcp-install-v1"
SESSION_SIGNALS = {
    "codex": ("CODEX_THREAD_ID", "CODEX_SESSION_ID"),
    "antigravity": ("ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_TRAJECTORY_ID", "ANTIGRAVITY_SESSION_ID"),
    "dsh": ("DSH_SESSION_ID",),
}
HOME_SIGNALS = {
    "codex": ("CODEX_HOME",),
    "antigravity": ("ANTIGRAVITY_CONFIG_HOME",),
    "dsh": ("DSH_HOME",),
}


def home(host):
    defaults = {"codex": ("CODEX_HOME", ".codex"), "antigravity": ("ANTIGRAVITY_CONFIG_HOME", ".gemini/config"),
                "dsh": ("DSH_HOME", ".dsh")}
    variable, folder = defaults[host]
    return Path(os.environ.get(variable) or Path.home() / folder).resolve()


def select_host(host, dest=None):
    if host and host != "auto":
        return host
    if dest is not None:
        path = Path(dest).resolve()
        for candidate in ("antigravity", "codex", "dsh"):
            if path.is_relative_to(home(candidate)):
                return candidate
        parts = [p.casefold() for p in path.parts]
        for i, part in enumerate(parts):
            if parts[i:i + 2] == [".gemini", "config"]:
                return "antigravity"
            if part in (".codex", ".dsh"):
                return part[1:]
        return "other"  # An arbitrary --dest historically installs skills only.
    for signals in (SESSION_SIGNALS, HOME_SIGNALS):
        active = [name for name, keys in signals.items() if any(os.environ.get(key) for key in keys)]
        if len(active) > 1:
            raise ValueError("检测到多个宿主信号，请用 --host 指定本次目标")
        if active:
            return active[0]
    return "codex"


def interpreter():
    if sys.prefix != sys.base_prefix:
        candidate = Path(getattr(sys, "_base_executable", "") or sys.executable)
        if candidate.is_file() and not candidate.resolve().is_relative_to(Path(sys.prefix).resolve()):
            try:
                check = subprocess.run([str(candidate), "-I", "-c", "import sys; sys.exit(sys.version_info < (3, 11))"],
                                       capture_output=True, timeout=10)
                if check.returncode == 0:
                    return str(candidate.resolve())
            except (OSError, subprocess.TimeoutExpired):
                pass
        print("基础 Python 不可用，请保留当前虚拟环境。", file=sys.stderr)
    return sys.executable


def configs(dest, names=SCRIPTS):
    executable = interpreter()
    return {name: {"command": executable, "args": ["-B", "-X", "utf8", str((dest / SCRIPTS[name]).resolve())]}
            for name in names}


def read(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError(f"无法解析 JSON 文件 {path}: {exc}") from exc


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def save(path, data):
    atomic(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())


@contextmanager
def locked(folder, filename=".agentteam-mcp.lock", wait=60):
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / filename).open("a+b") as stream:
        deadline = time.monotonic() + wait
        while True:
            stream.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise ValueError("另一项安装或注册操作正在进行，请重试")
                time.sleep(0.1)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


class CodexAdapter:
    @staticmethod
    def cli(*args):
        executable = shutil.which("codex")
        if not executable:
            raise ValueError("未找到 codex CLI")
        p = subprocess.run([executable, "mcp", *args], capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        if p.returncode:
            raise ValueError(p.stderr.strip() or "Codex MCP 操作失败")
        return p.stdout

    def current(self):
        specs = {}
        for row in json.loads(self.cli("list", "--json")):
            if row["name"] not in SCRIPTS:
                continue
            transport = row.get("transport", {})
            spec = {k: v for k, v in transport.items() if k in ("command", "args") or
                    (k != "type" and v not in (None, [], {}))}
            for key in ("startup_timeout_sec", "tool_timeout_sec", "enabled_tools", "disabled_tools"):
                if row.get(key) is not None:
                    spec[key] = row[key]
            if row.get("enabled") is False:
                spec["enabled"] = False
            specs[row["name"]] = spec
        return specs

    def change(self, changes):
        for name, spec in changes.items():
            if spec is None:
                self.cli("remove", name)
            else:
                self.cli("add", name, "--", spec["command"], *spec["args"])


def antigravity_config(override=None, marker=None):
    folder = home("antigravity")
    if marker is None:
        marker = read(folder / "agent-team-mcp-install.json", {})
    return Path(override or marker.get("mcp_config") or folder / "mcp_config.json").resolve()


class AntigravityAdapter:
    def __init__(self, path):
        self.path = path

    def document(self):
        if self.path.exists():
            try:
                raw = self.path.read_text(encoding="utf-8-sig")
            except UnicodeError as exc:
                raise ValueError(f"无法解析 JSON 文件 {self.path}: {exc}") from exc
            if not raw.strip():
                return {}
        doc = read(self.path, {})
        if not isinstance(doc, dict) or not isinstance(doc.get("mcpServers", {}), dict):
            raise ValueError(f"mcpServers 配置无效 {self.path}")
        return doc

    def current(self):
        return self.document().get("mcpServers", {})

    def change(self, changes):
        doc = self.document()
        servers = doc.setdefault("mcpServers", {})
        for name, spec in changes.items():
            if spec is None:
                servers.pop(name, None)
            else:
                servers[name] = spec
        if self.path.exists():
            atomic(self.path.with_suffix(self.path.suffix + ".bak"), self.path.read_bytes())
        save(self.path, doc)


def manage(host, action="status", *, dest=None, names=SCRIPTS, mcp_config=None):
    """Return statuses after the operation. Foreign services are preserved independently."""
    if host not in ("codex", "antigravity"):
        return dict.fromkeys(names, "unmanaged")
    folder = home(host)
    marker = folder / "agent-team-mcp-install.json"
    legacy = folder / "agent-team-chat-install.json" if host == "codex" else None
    with ExitStack() as stack:
        stack.enter_context(locked(folder))
        owned = read(marker, {"format": FORMAT, "host": host, "servers": {}})
        if not isinstance(owned, dict) or owned.get("format") != FORMAT or owned.get("host") != host or not isinstance(owned.get("servers"), dict):
            raise ValueError(f"无效所有权标记 {marker}")
        servers = owned["servers"]
        if legacy and legacy.is_file():
            previous = read(legacy, [])
            if not isinstance(previous, list):
                raise ValueError(f"无效旧所有权标记 {legacy}")
            specs = servers.setdefault("agent-team-chat", [])
            specs.extend(s for s in previous if s not in specs)
        if host == "antigravity":
            path = antigravity_config(mcp_config, owned)
            if owned.get("mcp_config") and path != Path(owned["mcp_config"]) and servers:
                raise ValueError(f"原托管配置位于 {owned['mcp_config']}")
            if path.parent != folder:
                stack.enter_context(locked(path.parent))
            adapter = AntigravityAdapter(path)
            owned["mcp_config"] = str(path)
        else:
            adapter = CodexAdapter()
            if action != "install" and not shutil.which("codex") and not servers:
                return dict.fromkeys(names, "unmanaged")
        current = adapter.current()
        states = {n: ("absent" if n not in current else "owned" if current[n] in servers.get(n, [])
                      else "foreign") for n in names}
        if action == "status":
            return states
        if action not in ("install", "remove"):
            raise ValueError(f"未知注册操作 {action}")
        changes = {}
        if action == "install":
            owned["skills_dest"] = str(dest)
            desired_specs = configs(dest, names)
            for name, desired in desired_specs.items():
                if states[name] == "foreign":
                    continue
                if current.get(name) != desired:
                    changes[name] = desired
                specs = servers.setdefault(name, [])
                if desired not in specs:
                    specs.append(desired)
            # If the host changes successfully but the process exits before verification,
            # the next run can still recognize both old and new owned specifications.
            save(marker, owned)
        else:
            changes = {n: None for n in names if states[n] == "owned"}
        if changes:
            adapter.change(changes)
            current = adapter.current()
        for name in names:
            if states[name] == "foreign":
                continue
            if action == "install":
                desired = desired_specs[name]
                if current.get(name) != desired:
                    raise ValueError(f"{name} 宿主登记核验失败")
                servers[name] = [desired]
                states[name] = "owned"
            else:
                if name in current:
                    raise ValueError(f"{name} 注销后仍可见")
                servers.pop(name, None)
                states[name] = "absent"
        if servers:
            save(marker, owned)
        if legacy and legacy.is_file():
            legacy.unlink()
        if not servers:
            marker.unlink(missing_ok=True)
        return states
