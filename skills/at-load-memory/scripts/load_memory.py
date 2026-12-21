"""Read the selected AT role's handoff and workspace without starting work."""

import argparse
from contextlib import nullcontext
import os
from pathlib import Path
import subprocess
import sys


SKILLS = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(SKILLS / name / "scripts") for name in ("at-init-team", "at-receive-message")]

from chat_core.tasks_bridge import snapshots
from core import STAGES, dump, inside, lock, member, project, project_root, require, role_dir
from memory_workflow import agent_view, memory_view
from versions import context_role


def detail(tasks, query, warnings):
    matches = [t for t in tasks.values()
               if query in (t["id"], t["code"], "AT-" + t["code"], t["title"])]
    require(matches, "在该角色范围内未找到可核对的需求。" + " ".join(warnings))
    if len(matches) > 1:
        return {"status": "choose_task", "codes": [t["code"] for t in matches]}
    return {"status": "detail", "task": matches[0]}


def load(root, start, identity, query):
    data = project(root)
    current = context_role(root, data, start, purpose="加载记忆")
    roles = [r["name"] for r in data["members"]]
    require(roles, "项目尚未登记角色，无法加载记忆")
    identity = identity or current
    if not identity and len(roles) > 1:
        return {"status": "choose_role", "roles": roles}
    role = member(data, identity or roles[0])
    name = role["name"]
    require(not current or current == name,
            f"当前处于 {current} 目录，请切换到项目根或 {name} 目录后加载")

    # Scope both readers before any task I/O. Memory references can also trigger a workspace scan.
    team = name == "项目负责人"
    scoped = data if team else {**data, "members": [role]}
    for owner in scoped["members"]:
        base = role_dir(root, owner)
        require(base.resolve() == base, f"角色目录被重定向 {base}")
        for stage in STAGES:
            inside(base, "workspace", stage)
    tasks, warnings, _ = snapshots(root, scoped)
    version = data["current_version"]
    result = {"project": data["name"], "role": name, "version": version,
              "scope": "team" if team else "role", "warnings": warnings}
    if query:
        return {**result, **detail(tasks, query, warnings)}

    agent = agent_view(role_dir(root, role))
    memory = memory_view(root, scoped, role, view="handoff")
    active = []
    counts = {version: dict.fromkeys(STAGES[:3], 0)}
    for task in tasks.values():
        if task["stage"] not in STAGES[:3]:
            continue
        active.append({k: task[k] for k in ("id", "code", "title", "owner", "reviewer", "stage", "version")})
        totals = counts.setdefault(task["version"], dict.fromkeys(STAGES[:3], 0))
        totals[task["stage"]] += 1
    return {**result, "status": "partial" if warnings else "loaded", "agent": agent, "memory": memory,
            "counts_by_version": counts, "tasks": active}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", help="登记角色名或角色目录名，默认沿用当前角色")
    parser.add_argument("--task", help="按需求 ID、编号或完整标题只读查询详情，含归档")
    args = parser.parse_args()
    os.environ["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        start = Path.cwd()
        root = project_root(start)
        gate = inside(root, ".at-state", "agent-team.lock")
        # Share the writer's lock when present, without creating state on a read.
        with lock(gate) if gate.exists() else nullcontext():
            result = load(root, start, args.role, args.task)
        print(dump({"ok": True, "result": result}), end="")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired) as exc:
        print(dump({"ok": False, "error": str(exc)}), end="")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
