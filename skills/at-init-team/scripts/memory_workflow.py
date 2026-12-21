"""CLI integration of role memory, project milestones."""

import subprocess

from pathlib import Path

import memory
from core import STAGES, digest, git, git_result, inside, member, require, require_repo_root, role_dir
from tasks import DISPLAY_NAME, effective, role_tasks
from versions import context_role, formal_versions, history


COMMANDS = ("work-context", "memory-read", "memory-sync", "memory-patch", "memory-history")
MAINTENANCE_ERRORS = (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError)


def sync_roles(root, data, roles):
    repairs = []
    for role in roles:
        try:
            memory.update(root, data, role)
        except MAINTENANCE_ERRORS as exc:
            repairs.append({"role": role["name"], "retry": "memory-sync", "error": str(exc)})
    return repairs


def memory_view(root, data, role, *, view=None, if_none_match=None):
    if if_none_match is not None:
        require(isinstance(if_none_match, str) and if_none_match.strip(), "if_none_match 应为非空哈希")
    result = memory.read(root, data, role)
    state = memory.current(root, role)[0]
    if (if_none_match is not None and if_none_match == result["sha256"]
            and "manual_diff" not in result and "recovery" not in result
            and digest(result["content"].encode()) == state["rendered_sha256"]):
        return {"role": result["role"], "sha256": result["sha256"], "bytes": result["bytes"], "unchanged": True,
                "stale_hints": result["stale_hints"],
                "quota": result["quota"]}
    if view == "handoff":
        for key in ("focus", "decisions", "risks"):
            result.pop(key)
    return result


def agent_view(base, known_agent=None):
    agent_path = inside(base, "Agent.md")
    require(agent_path.is_file() and agent_path.resolve() == agent_path, f"找不到角色档案 {agent_path}")
    agent_raw = agent_path.read_bytes()
    agent_sha = digest(agent_raw)
    if known_agent is not None:
        require(isinstance(known_agent, str) and known_agent.strip(), "agent_sha256 应为非空哈希")
    agent = {"path": str(agent_path), "sha256": agent_sha}
    if known_agent == agent_sha:
        agent["unchanged"] = True
    else:
        agent["content"] = agent_raw.decode("utf-8-sig")
    return agent


def work_context(root, data, request, start):
    current = context_role(root, data, start)
    identity = request.get("role", current)
    require(identity, "在项目根目录开工请指定 role")
    role = member(data, identity)
    require(not current or role["name"] == current,
            f"当前处于 {current} 目录，不能代办 {role['name']} 的工作，请切换到项目根或目标角色目录")
    base = role_dir(root, role)
    agent = agent_view(base, request.get("agent_sha256"))
    mem = memory_view(root, data, role, view="handoff", if_none_match=request.get("memory_sha256"))
    skills_dir = inside(base, ".agent")
    personal_skills = sorted(p.relative_to(base).as_posix() for p in skills_dir.rglob("*")
                             if p.is_file() and p.name != ".gitkeep") if skills_dir.is_dir() else []
    wanted = {STAGES[0], STAGES[1]}
    active_tasks = []
    for task in sorted(role_tasks(root, role, repair=False).values(), key=lambda t: t.path.name):
        if STAGES[task.stage] in wanted:
            spec = effective(task.spec, task.events)
            match = DISPLAY_NAME.fullmatch(task.path.name)
            code = "".join(match.groups()[:2]) if match else ""
            active_tasks.append({"id": task.spec["id"], "code": code, "title": task.spec["title"],
                                 "stage": STAGES[task.stage], "path": str(task.path),
                                 "reviewer": spec["reviewer"], "version": spec["version"]})
    tree = inside(base, "repository", Path(data["team_repo"]).name)
    worktree = {"path": str(tree), "expected_branch": role["branch"], "exists": tree.is_dir()}
    if tree.is_dir() and (tree / ".git").exists():
        branch = git(tree, "branch", "--show-current")
        status = [row for row in git(tree, "status", "--porcelain").splitlines() if row]
        behind = git_result(tree, "rev-list", "--count", "HEAD..refs/remotes/origin/main")
        worktree.update({"branch": branch, "branch_matches": branch == role["branch"],
                         "head": git(tree, "rev-parse", "--short", "HEAD"),
                         "clean": not status, "dirty_count": len(status), "dirty_files": status[:20],
                         "behind_origin_main": int(behind.stdout.strip()) if behind.returncode == 0 else None})
    from chat_api import chat_run
    communications = chat_run("workflow", start, {"role": role["name"]})
    return {**communications, "role": role["name"], "version": data["current_version"], "agent": agent, "memory": mem,
            "personal_skills": personal_skills, "tasks": active_tasks, "worktree": worktree}


def command(root, data, name, request, start):
    if name == "work-context":
        return work_context(root, data, request, start)
    if name == "memory-sync" and request.get("all") is True:
        return {"pending": sync_roles(root, data, data["members"])}
    inferred = next((r["name"] for r in data["members"] if start.resolve().is_relative_to(role_dir(root, r))), None)
    identity = request.get("role", inferred)
    role = member(data, identity)
    if name == "memory-read":
        return memory_view(root, data, role, view=request.get("view"), if_none_match=request.get("if_none_match"))
    if name == "memory-sync":
        return memory.update(root, data, role)
    if name == "memory-patch":
        return memory.update(root, data, role, request)
    if name == "memory-history":
        return memory.history(root, role, request)
    raise ValueError("未知记忆命令")


def capture_heads(root, data):
    warnings = sync_roles(root, data, data["members"])
    heads = {}
    for role in data["members"]:
        try:
            repo = role_dir(root, role)
            require_repo_root(repo)
            heads[role["name"]] = git(repo, "rev-parse", "--verify", "HEAD^{commit}")
        except MAINTENANCE_ERRORS as exc:
            warnings.append({"role": role["name"], "snapshot_unavailable": True, "error": str(exc)})
    return {"memory_heads": heads, "memory_warnings": warnings}


def seal(root, data, result):
    """Always use the role commits captured in the original formal release receipt."""
    sealed = formal_versions(history(root))[result["version"]]
    tag = "memory/" + result["version"]
    result["first_formal_revision"] = (sealed["kind"] == result["kind"] and
                                       sealed["revision"] == result["revision"])
    pending = []
    for name, head in sealed["memory_heads"].items():
        try:
            repo = role_dir(root, member(data, name))
            require_repo_root(repo)
            previous = git_result(repo, "rev-parse", "--verify", "refs/tags/" + tag)
            if previous.returncode:
                git(repo, "tag", tag, head)
            else:
                require(previous.stdout.strip() == head, f"已有标签 {tag} 指向不同提交")
        except MAINTENANCE_ERRORS as exc:
            pending.append({"role": name, "retry": "release", "error": str(exc)})
    result["memory_tag"] = tag
    if sealed.get("memory_warnings"):
        result["memory_warnings"] = sealed["memory_warnings"]
    if result["first_formal_revision"]:
        pending.extend(sync_roles(root, data, data["members"]))
    if pending:
        result["pending_memory"] = pending
