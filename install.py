"""Install the Agent Team skills into the global Codex skill directory."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import runpy
import tempfile
import sys


SOURCE = Path(__file__).resolve().parent / "skills"
OWNER = ".agentteam-install.json"


def replace(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        f.write(data)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def install(dest):
    dest.mkdir(parents=True, exist_ok=True)
    plans = []
    for src in sorted(SOURCE.glob("at-*")):
        target = dest / src.name
        if target.resolve() != target:
            raise ValueError(f"目标技能目录已重定向 {target}")
        files = {p.relative_to(src).as_posix(): p.read_bytes() for p in src.rglob("*")
                 if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"}
        if src.name == "at-start-board":
            board = SOURCE.parent / "board"
            runtime = [board / name for name in ("package.json", "package-lock.json", "index.html",
                                                  "vite.config.ts", "tsconfig.json")]
            for folder in ("src", "server"):
                runtime.extend(p for p in (board / folder).rglob("*") if p.is_file())
            for path in runtime:
                files["assets/board/" + path.relative_to(board).as_posix()] = path.read_bytes()
        manifest = target / OWNER
        previous = {}
        if manifest.exists():
            previous = json.loads(manifest.read_text(encoding="utf-8"))["files"]
        elif target.exists():
            raise ValueError(f"已有非本安装器管理的技能 {target}")
        hashes = {n: hashlib.sha256(blob).hexdigest() for n, blob in files.items()}
        for name in set(previous) | set(files):
            path = target / name
            if not path.resolve().is_relative_to(target) or path.resolve() == target:
                raise ValueError(f"技能清单中的路径越界 {name}")
            if path.exists():
                actual = hashlib.sha256(path.read_bytes()).hexdigest()
                if actual not in (previous.get(name), hashes.get(name)):
                    raise ValueError(f"全局副本已被独立修改，先合并到源文件 {path}")
        plans.append((target, files, hashes, previous))
    for target, files, hashes, previous in plans:
        metadata = {"files": hashes}
        if target.name == "at-science-manager":
            metadata["science_manager_version"] = runpy.run_path(str(SOURCE / target.name / "scripts/science_core/version.py"))["SCIENCE_MANAGER_VERSION"]
            metadata["source_root"] = str(SOURCE.parent)
        if target.name == "at-start-board":
            metadata["source_root"] = str(SOURCE.parent)
        manifest_bytes = json.dumps(metadata, indent=2).encode("utf-8")
        if not target.exists():
            with tempfile.TemporaryDirectory(dir=dest, prefix=".at-install-") as tmp:
                ready = Path(tmp) / target.name
                for name, blob in files.items():
                    replace(ready / name, blob)
                replace(ready / OWNER, manifest_bytes)
                ready.rename(target)
            print(target)
            continue
        for name, blob in files.items():
            path = target / name
            if not path.exists() or path.read_bytes() != blob:
                replace(path, blob)
        for name in previous.keys() - files.keys():
            (target / name).unlink(missing_ok=True)
        if (target / OWNER).read_bytes() != manifest_bytes:
            replace(target / OWNER, manifest_bytes)
        print(target)
    return len(plans)


if __name__ == "__main__":
    sys.path.insert(0, str(SOURCE / "at-uninstall/scripts"))
    import mcp_registration as registration

    parser = argparse.ArgumentParser(description="安装 AgentTeam 技能和当前宿主的 stdio MCP")
    parser.add_argument("--dest", type=Path, help="目标技能目录")
    parser.add_argument("--no-mcp", action="store_true", help="仅安装技能")
    parser.add_argument("--print-mcp-config", action="store_true", help="输出所选 MCP 的标准 JSON 并退出")
    parser.add_argument("--mcp-servers", default="chat,science", help="逗号分隔的 chat、science")
    parser.add_argument("--mcp-config", type=Path, help="Antigravity MCP 配置文件")
    parser.add_argument("--host", default="auto", choices=("auto", "codex", "antigravity", "dsh", "other"))
    args = parser.parse_args()
    try:
        host = registration.select_host(args.host, args.dest)
        if host == "other" and args.dest is None:
            parser.error("--host other 需要 --dest")
        dest = (args.dest or registration.home(host) / "skills").resolve()
        names = list(dict.fromkeys("agent-team-" + n.strip() for n in args.mcp_servers.split(",")))
        if set(names) - registration.SCRIPTS.keys():
            parser.error("--mcp-servers 可选 chat,science")
        if args.mcp_config and host != "antigravity":
            parser.error("--mcp-config 适用于 --host antigravity")
        if args.print_mcp_config:
            print(json.dumps({"mcpServers": registration.configs(dest, names)}, ensure_ascii=False, indent=2))
        else:
            lock_dir = (
                registration.home(host)
                if host in ("codex", "antigravity", "dsh") and dest.is_relative_to(registration.home(host))
                else Path(tempfile.gettempdir())
            )
            lock_name = f".agentteam-skills-{hashlib.sha256(str(dest).encode()).hexdigest()[:12]}.lock"
            with registration.locked(lock_dir, lock_name):
                installed = install(dest)
            if not args.no_mcp and host == "codex" and not shutil.which("codex"):
                print(f"{installed} 项技能已安装。未找到 codex CLI，MCP 尚未注册。可在宿主中使用以下配置。", file=sys.stderr)
                print(json.dumps({"mcpServers": registration.configs(dest, names)}, ensure_ascii=False, indent=2))
            elif not args.no_mcp and host in ("codex", "antigravity"):
                states = registration.manage(host, "install", dest=dest, names=names, mcp_config=args.mcp_config)
                print(json.dumps({"host": host, "mcp_servers": states}, ensure_ascii=False))
                if "foreign" in states.values():
                    parser.exit(1, "已保留同名的用户自管 MCP，其余服务已分别处理。\n")
            if args.host == "auto" and args.dest is None and host == "codex":
                print("Antigravity 安装命令为 python install.py --host antigravity")
    except (ValueError, OSError, subprocess.SubprocessError) as ex:
        parser.exit(1, f"{ex}\n")
