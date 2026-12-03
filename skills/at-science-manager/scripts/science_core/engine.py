import json
import shutil
import time
import uuid
from datetime import date
from pathlib import Path

from . import launch, locks
from core import project_root
from .assets import bundle_digest, ingest
from .schema import PROTECTED, RISK, Problem, check, groups_for, merge, new, now, require, safe, token
from .store import (
    audit,
    digest,
    encode,
    entries,
    entry_path,
    get,
    history_path,
    opened,
    read,
    save,
    transaction,
)
from .version import SCHEMA, SCIENCE_MANAGER_VERSION

READ = {"list", "show", "search", "snapshot", "trash", "lint", "inspect"}
REPLACEABLE = {"bibliographic", "metrics", "takeaways", "core", "evaluation", "timeline", "team_links"}
RELATION_TYPES = ("baseline", "competing", "inspired_by", "extends", "contrast")
CLI = {
    "init",
    "add-paper",
    "add-idea",
    "update",
    "ingest",
    "add-run",
    "register-launch",
    "link",
    "unlink",
    "mark-review",
    "delete",
    "restore",
    "list",
    "show",
    "search",
    "lint",
    "trash",
}


def new_manifest():
    return {"schema_version": SCHEMA, "engine_version": SCIENCE_MANAGER_VERSION, "counters": {}}


def graph(base):
    path = safe(base, "relations.json")
    return read(path) if path.exists() else {"schema_version": SCHEMA, "revision": 0, "relations": []}


def trash(base):
    return [
        read(safe(base, p.relative_to(base).as_posix()))
        for p in sorted(safe(base, ".trash").glob("*/manifest.json"))
    ]


def change_entry(e, patch, human, replace_fields=()):
    require(isinstance(patch, dict), "patch 应为对象")
    require(isinstance(replace_fields, (list, tuple, set)), "replace_fields 应为数组")
    replace_set = set(replace_fields)
    require(replace_set <= REPLACEABLE, "不允许整块替换该字段")
    changed, skipped = [], set()
    for key, val in patch.items():
        require(key in e and key not in PROTECTED, "此字段不能直接编辑 " + key)
        if not human and (key == "locked_groups" or (key == "review_state" and val == "reviewed")):
            raise Problem("仅限网页人工复核或锁定区块", "FORBIDDEN", 403)
        if key == "workspace":
            require(isinstance(val, dict) and set(val) <= {"dir"}, "请用 register-launch 登记候选")
        blocked = groups_for(e, [key])
        if blocked and not human:
            skipped.update(blocked)
        else:
            if key == "title" and val != e["title"]:
                e["title_inferred"] = False
            if key in replace_set and isinstance(val, dict):
                e[key] = {}
                merge(e[key], val, parent=key)
            else:
                merge(e, {key: val})
            changed.append(key)
    return changed, skipped


def run_record(e, q, actor):
    row = dict(q)
    rid = token(row.get("run_id") or ("RUN-" + uuid.uuid4().hex[:12]))
    row.update(run_id=rid, recorded_at=now(), recorded_by=actor)
    require(row.get("status") in ("succeeded", "failed"), "运行状态无效")
    require(
        all(row.get(k) for k in ("git_commit", "params", "dataset", "conclusion")),
        "请填写提交、参数、数据集和结论",
    )
    row.setdefault("result_table_ids", [])
    require(
        isinstance(row["result_table_ids"], list)
        and all(
            any(t["id"] == tid and t.get("run_id") == rid for t in e["data_tables"])
            for tid in row["result_table_ids"]
        ),
        "结果表 ID 无效",
    )
    old = next((r for r in e["runs"] if r["run_id"] == rid), None)
    if old:
        row["result_table_ids"] = list(dict.fromkeys(old["result_table_ids"] + row["result_table_ids"]))
    e["runs"] = [r for r in e["runs"] if r["run_id"] != rid] + [row]


def relation(base, op, q, actor, human):
    g = graph(base)
    if "expected_graph_revision" in q and q["expected_graph_revision"] != g["revision"]:
        raise Problem("关系图已变更", "REVISION_CONFLICT", 409, revision=g["revision"])
    rows = g["relations"]
    if op == "link":
        a, b = q["source_id"], q["target_id"]
        require(a != b, "不能关联自身")
        found = next((r for r in rows if {r["source_id"], r["target_id"]} == {a, b}), None)
        rid = found["id"] if found else "REL-" + uuid.uuid4().hex
        tags = q["relation_types"]
        require(
            isinstance(tags, list) and tags and all(isinstance(t, str) and t in RELATION_TYPES for t in tags),
            "关系标签仅支持 " + "/".join(RELATION_TYPES),
        )
        require(
            type(q["relevance_score"]) is int
            and 0 <= q["relevance_score"] <= 100
            and q["novelty_risk"] in RISK,
            "相关度或风险无效",
        )
        require(
            all(isinstance(q["overlaps"].get(k), str) for k in ("problem", "method", "contribution"))
            and q.get("differentiation")
            and q.get("novelty_risk_reason"),
            "请说明重合、差异和风险理由",
        )
        row = {
            k: q[k]
            for k in (
                "source_id",
                "target_id",
                "relation_types",
                "relevance_score",
                "novelty_risk",
                "novelty_risk_reason",
                "overlaps",
                "differentiation",
            )
        }
        row.update(id=rid, assessed_by=actor, assessed_at=now(), needs_review=False, needs_review_reason=None)
    else:
        rid = token(q["id"])
        row = next((r for r in rows if r["id"] == rid), None)
        require(row, "没有此关系")
        if op == "mark-review":
            require(q.get("reason"), "请说明复核原因")
            row.update(needs_review=True, needs_review_reason=q["reason"])
    for eid in (row["source_id"], row["target_id"]):
        locks.guard(base, get(base, eid), {"session_id": q.get("session_id")}, human)
    g["relations"] = [r for r in rows if r["id"] != rid]
    if op != "unlink":
        g["relations"].append(row)
    g["revision"] += 1
    with transaction(base) as tx:
        tx.json("relations.json", g)
    return g


def recycle(base, op, q, actor, human):
    g = graph(base)
    if op == "delete":
        e = get(base, q["id"])
        eid = e["id"]
        affected = [r for r in g["relations"] if eid in (r["source_id"], r["target_id"])]
        folder = safe(base, "assets/" + eid)
        info = dict(
            entry_id=eid,
            entry_title=e["title"],
            kind=e["kind"],
            detached_relations=affected,
            managed_assets_moved=[p.relative_to(base).as_posix() for p in folder.rglob("*") if p.is_file()],
            external_paths_untouched=[e["workspace"]["dir"]] if e["workspace"]["dir"] else [],
        )
        if q.get("dry_run"):
            lease = locks.active(base, eid)
            if lease:
                info["active_lease_remaining"] = max(0, round(lease["expires_at"] - time.time()))
            return info
        locks.guard(base, e, q, human)
        tid = "TRASH-" + uuid.uuid4().hex
        info.update(trash_id=tid, deleted_at=now(), deleted_by=actor)
        with transaction(base) as tx:
            bundle = tx.target(".trash/" + tid)
            bundle.mkdir()
            (bundle / "manifest.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
            for rel, name in (
                (entry_path(eid), "entry.json"),
                (history_path(eid), "history.jsonl"),
                ("assets/" + eid, "assets"),
            ):
                path = safe(base, rel)
                if path.exists():
                    (shutil.copytree if path.is_dir() else shutil.copyfile)(path, bundle / name)
                    tx.target(rel)
            line = audit(e, actor, "delete", ["trash"])
            (bundle / "entry.json").write_bytes(encode(e))
            with (bundle / "history.jsonl").open("ab") as history:
                history.write(line)
            tx.target(f".locks/{eid}.lock.json")
            g["relations"] = [r for r in g["relations"] if r not in affected]
            g["revision"] += 1
            tx.json("relations.json", g)
        return info
    tid = token(q["trash_id"])
    rel = ".trash/" + tid
    bundle = safe(base, rel)
    info = read(safe(base, rel + "/manifest.json"))
    eid = info["entry_id"]
    with transaction(base) as tx:
        if op == "restore":
            require(not safe(base, entry_path(eid)).exists(), "条目 ID 已占用")
            e = read(safe(bundle, "entry.json"))
            require(e["id"] == eid, "回收站条目标识不匹配")
            line = audit(e, actor, "restore", ["trash"])
            tx.json(entry_path(eid), e)
            history = tx.target(history_path(eid))
            shutil.copyfile(safe(bundle, "history.jsonl"), history)
            with history.open("ab") as out:
                out.write(line)
            assets = safe(bundle, "assets")
            if assets.exists():
                shutil.copytree(assets, tx.target("assets/" + eid))
            living = {e["id"] for e in entries(base)} | {eid}
            for r in info["detached_relations"]:
                if {r["source_id"], r["target_id"]} <= living and not any(
                    x["id"] == r["id"] for x in g["relations"]
                ):
                    g["relations"].append(r)
            g["revision"] += 1
            tx.json("relations.json", g)
        else:
            require(human and q.get("confirm") == tid, "永久清空需要网页二次确认")
        tx.target(rel)
    return info


def execute(root, op, q, *, human=False):
    root = project_root(Path(root))
    require(isinstance(q, dict), "需要 JSON 对象")
    if not human and op not in CLI:
        raise Problem("仅限网页人工操作", "FORBIDDEN", 403)
    actor = "human:web" if human else "skill:" + str(q.get("skill", "at-science-manager"))
    with opened(root, op not in READ and not (op == "delete" and q.get("dry_run"))) as base:
        if op in ("list", "search", "snapshot", "lint"):
            rows = list(entries(base))
            if op == "snapshot":
                leases = {e["id"]: s["expires_at"] for e in rows if (s := locks.active(base, e["id"]))}
                return dict(entries=rows, graph=graph(base), trash=trash(base), locks=leases)
            if op == "lint":
                issues = []
                living = {e["id"] for e in rows}
                referenced_files = set()
                referenced_dirs = set()
                project_tasks = None
                try:
                    from core import project as load_project
                    from tasks import role_tasks

                    proj = load_project(root)
                    project_tasks = set()
                    for m in proj.get("members", []):
                        try:
                            project_tasks.update(role_tasks(root, m, repair=False))
                        except (ValueError, OSError):
                            pass
                except (ImportError, ValueError, OSError):
                    project_tasks = None
                for e in rows:
                    eid = e["id"]
                    try:
                        check(e)
                    except (ValueError, OSError) as exc:
                        issues.append(f"{eid} {exc}")
                    for r in [*e["docs"].values(), *e["data_tables"], *e["artifacts"]]:
                        try:
                            if r.get("bundle_dir"):
                                bdir = safe(base, r["bundle_dir"])
                                entry_file = safe(base, r["entry_rel_path"])
                                require(entry_file.is_file(), "缺少文件 " + str(entry_file))
                                referenced_dirs.add(r["bundle_dir"].rstrip("/") + "/")
                                if bundle_digest(bdir) != r.get("sha256"):
                                    issues.append(eid + " 精读 HTML 正本已编辑 " + r["bundle_dir"])
                            else:
                                path = safe(base, r["rel_path"])
                                require(path.is_file(), "缺少文件 " + str(path))
                                referenced_files.add(r["rel_path"])
                                if digest(path) != r["sha256"]:
                                    issues.append(eid + " 托管正本已编辑 " + r["rel_path"])
                        except (ValueError, OSError, KeyError) as exc:
                            issues.append(f"{eid} {exc}")
                    wdir = e.get("workspace", {}).get("dir")
                    if wdir:
                        try:
                            if not (root / wdir).resolve().is_dir():
                                issues.append(f"{eid} 代码目录不存在 {wdir}")
                        except OSError as exc:
                            issues.append(f"{eid} 代码目录不可访问 {wdir}: {exc}")
                    if project_tasks is not None and e.get("kind") == "idea":
                        for tid in e.get("team_links", {}).get("task_ids", []):
                            if tid not in project_tasks:
                                issues.append(f"{eid} 关联需求不存在 {tid}")
                g = graph(base)
                seen_pairs = set()
                for rel in g.get("relations", []):
                    pair = frozenset((rel.get("source_id"), rel.get("target_id")))
                    if rel.get("source_id") not in living or rel.get("target_id") not in living:
                        issues.append(f"关系 {rel.get('id')} 引用了不存在的条目")
                    elif pair in seen_pairs:
                        issues.append(f"关系 {rel.get('id')} 存在重复条目对")
                    seen_pairs.add(pair)
                assets_root = safe(base, "assets")
                if assets_root.is_dir():
                    for p in sorted(assets_root.rglob("*")):
                        if not p.is_file():
                            continue
                        rel_p = p.relative_to(base).as_posix()
                        parts = rel_p.split("/")
                        owner = parts[1] if len(parts) > 2 else ""
                        if owner in living and len(parts) >= 4 and parts[2] == "pdf-prev":
                            continue
                        if rel_p in referenced_files or any(rel_p.startswith(d) for d in referenced_dirs):
                            continue
                        issues.append(f"孤儿托管文件 {rel_p}")
                return {"entries": len(rows), "issues": issues}
            needle = str(q.get("query", "")).casefold()
            matches = [
                e
                for e in rows
                if (not q.get("kind") or e["kind"] == q["kind"])
                and (not needle or needle in json.dumps(e, ensure_ascii=False).casefold())
            ]
            if q.get("query_view"):
                from .views import query_view
                return query_view(root, base, matches, q)
            return matches
        manifest = safe(base, "manifest.json")
        if op == "init":
            if not manifest.exists():
                with transaction(base) as tx:
                    tx.json("manifest.json", new_manifest())
                    tx.json("relations.json", graph(base))
            return {"directory": str(base), "manifest": read(manifest)}
        if op == "show":
            e = get(base, q["id"])
            if q.get("relations") or q.get("history") or q.get("resolved_assets"):
                view = {"entry": e}
                if q.get("resolved_assets"):
                    from .views import resolved_assets
                    view["resolved_assets"] = resolved_assets(base, e)
                if q.get("relations"):
                    g = graph(base)
                    view.update(
                        graph_revision=g["revision"],
                        relations=[r for r in g["relations"] if e["id"] in (r["source_id"], r["target_id"])],
                    )
                if q.get("history"):
                    log = safe(base, history_path(e["id"]))
                    view["history"] = [
                        json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()
                    ]
                return view
            return e
        if op == "trash":
            return trash(base)
        if op in ("delete", "restore", "purge"):
            return recycle(base, op, q, actor, human)
        if op in ("link", "unlink", "mark-review"):
            return relation(base, op, q, actor, human)
        creating = op in ("add-paper", "add-idea")
        if creating:
            key = q.get("idempotency_key")
            if key:
                old = next((e for e in entries(base) if e["idempotency_key"] == key), None)
                if old:
                    require(old["kind"] == op[4:], "幂等键已用于另一种条目")
                    return {"entry": old, "skipped_locked_groups": [], "replayed": True}
                for t in trash(base):
                    archived = read(safe(base, ".trash/" + token(t["trash_id"]) + "/entry.json"))
                    require(archived["idempotency_key"] != key, "同一条目在回收站，请先恢复")
            meta = read(manifest) if manifest.exists() else new_manifest()
            prefix = ("P" if op == "add-paper" else "I") + "-" + str(date.today().year)
            seq = meta["counters"].get(prefix, 0) + 1
            meta["counters"][prefix] = seq
            e = new(op[4:], q, f"{prefix}-{seq:04d}")
        else:
            e = get(base, q["id"])
            if op == "inspect":
                return launch.action(root, e, op, q)
            if op in ("lock", "heartbeat", "unlock", "force-unlock"):
                return locks.change(base, e, op, q)
            locks.guard(base, e, q, human)
            if human and q.get("session_id") and not locks.active(base, e["id"]):
                raise Problem("编辑租约已到期，请重新进入编辑", "LEASE_EXPIRED", 409)
            if op in ("approve", "run"):
                return launch.action(root, e, op, q)
        with transaction(base) as tx:
            changed, skipped = [], set()
            if creating:
                if not manifest.exists():
                    tx.json("relations.json", graph(base))
                tx.json("manifest.json", meta)
                changed.append("created")
            patch = q.get("patch", {})
            if creating:
                patch = {
                    **{k: v for k, v in q.items() if k in e and k not in PROTECTED and (k != "title" or v)},
                    **patch,
                }
            if op in ("update", "ingest") or creating:
                ch, sk = change_entry(e, patch, human, q.get("replace_fields", ()))
                changed.extend(ch)
                skipped.update(sk)
            if op == "add-run":
                run_record(e, q["run"], actor)
                changed.append("runs")
            if op == "register-launch":
                row = launch.candidate(q["candidate"])
                candidates = e["workspace"]["launch_candidates"]
                e["workspace"]["launch_candidates"] = [r for r in candidates if r["id"] != row["id"]] + [row]
                changed.append("launch_candidates")
            files = list(q.get("files", []))
            if creating and q.get("pdf"):
                files.insert(0, {"slot": "pdf", "path": q["pdf"]})
            for item in files:
                ch, sk = ingest(
                    tx,
                    e,
                    {**item, "replace_pdf": item.get("replace_pdf") or q.get("replace_pdf")},
                    actor,
                    human,
                )
                changed.extend(ch)
                skipped.update(sk)
            if q.get("complete_reading"):
                require(
                    e["kind"] == "paper"
                    and all(k in e["docs"] for k in ("pdf", "markdown", "summary_html"))
                    and e["data_table_status"] != "pending",
                    "精读材料不完整",
                )
                e.update(reading_status="deep_read", review_state="needs_review")
                changed.extend(["reading_status", "review_state"])
            check(e)
            if not creating and not changed:
                return {"entry": e, "skipped_locked_groups": sorted(skipped), "no_op": True}
            save(tx, e, actor, op, changed, skipped)
        return {"entry": e, "skipped_locked_groups": sorted(skipped)}
