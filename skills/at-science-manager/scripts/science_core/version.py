"""Protocol version and read-only inspection of an installed skill."""

import ast
import json
import os
from pathlib import Path

SCIENCE_MANAGER_VERSION = "1.0.0"
SCHEMA = "science-manager/v2"


def default_skill_dir():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "skills/at-science-manager"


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


def installed_status(skill):
    skill = Path(skill)
    if (skill / "at-science-manager").is_dir():
        skill = skill / "at-science-manager"
    installed = None
    source_version = SCIENCE_MANAGER_VERSION
    consistent = True
    if skill.exists():
        try:
            marker = json.loads((skill / ".agentteam-install.json").read_text(encoding="utf-8-sig"))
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
