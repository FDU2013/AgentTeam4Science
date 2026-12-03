"""Protocol version and read-only inspection of an installed skill."""

import ast
import json
import os
from pathlib import Path

SCIENCE_MANAGER_VERSION = "1.0.0"
SCHEMA = "science-manager/v2"


def host_skill_dirs():
    roots = {"codex": Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"),
             "antigravity": Path(os.environ.get("ANTIGRAVITY_CONFIG_HOME") or Path.home() / ".gemini/config")}
    paths = {}
    for host, folder in roots.items():
        dest = folder / "skills"
        marker = folder / "agent-team-mcp-install.json"
        if marker.is_file():
            try:
                data = json.loads(marker.read_text(encoding="utf-8-sig"))
                if data["host"] == host and Path(data["skills_dest"]).is_absolute():
                    dest = Path(data["skills_dest"])
            except (OSError, ValueError, KeyError, TypeError):
                pass
        paths[host] = dest / "at-science-manager"
    return paths


def default_skill_dir():
    paths = host_skill_dirs()
    return next((p for p in paths.values() if (p / "SKILL.md").is_file()), paths["codex"])


def read_version_literal(path):
    source = Path(path).read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    values = [
        node.value.value
        for node in module.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "SCIENCE_MANAGER_VERSION" for t in node.targets)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    ]
    if len(values) != 1:
        raise ValueError("缺少唯一版本声明")
    return values[0]


def copy_status(skill):
    skill = Path(skill)
    if (skill / "at-science-manager").is_dir():
        skill = skill / "at-science-manager"
    installed = None
    source_version = SCIENCE_MANAGER_VERSION
    consistent = True
    if skill.exists():
        try:
            marker = json.loads((skill / ".agentteam-install.json").read_text(encoding="utf-8-sig"))
            # Uninstall detaches SKILL.md but intentionally keeps scripts for the boards.
            if "SKILL.md" in marker.get("files", {}) and not (skill / "SKILL.md").is_file():
                return {"version": source_version, "installed": None, "writable": True}
            installed = read_version_literal(skill / "scripts/science_core/version.py")
            consistent = installed == marker["science_manager_version"]
            src_root = marker.get("source_root")
            if src_root:
                src_file = Path(src_root) / "skills/at-science-manager/scripts/science_core/version.py"
                if src_file.is_file():
                    source_version = read_version_literal(src_file)
                    consistent = consistent and installed == source_version
        except (OSError, KeyError, SyntaxError, TypeError, ValueError):
            installed, consistent = "unknown", False
    return {
        "version": source_version,
        "installed": installed,
        "writable": consistent and installed in (None, source_version) and SCIENCE_MANAGER_VERSION == source_version,
    }


def installed_status(skill=None):
    paths = host_skill_dirs()
    hosts = {}
    for host, path in paths.items():
        status = copy_status(path)
        hosts[host] = {**status, "path": str(path), "mcp_entrypoint_present":
                       status["installed"] is not None and (path / "scripts/sm_mcp.py").is_file()}
    if skill is None:
        installed_hosts = [h for h, s in hosts.items() if s["installed"] is not None]
        unwritable = [h for h in installed_hosts if not hosts[h]["writable"]]
        if unwritable:
            active = unwritable[0]
            status = {**hosts[active], "writable": False}
        elif installed_hosts:
            active = installed_hosts[0]
            status = hosts[active]
        else:
            active = None
            status = copy_status(paths["codex"])
        return {**status, "active_host": active, "hosts": hosts}
    selected = Path(skill).resolve()
    if (selected / "at-science-manager").is_dir():
        selected = selected / "at-science-manager"
    active = next((h for h, p in paths.items() if p.resolve() == selected), None)
    status = hosts[active] if active else copy_status(selected)
    return {**status, "active_host": active, "hosts": hosts}
