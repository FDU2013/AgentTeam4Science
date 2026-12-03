"""Locked, journaled multi-file transactions. Paths in a journal are project-relative."""

import hashlib
import json
import shutil
import uuid
from contextlib import contextmanager
from pathlib import Path

from core import lock, project, project_root
from .schema import Problem, now, require, safe
from .version import SCHEMA, SCIENCE_MANAGER_VERSION


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def encode(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def remove(path):
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


class Transaction:
    def __init__(self, base):
        self.base = base
        self.stage = safe(base, ".staging/" + uuid.uuid4().hex)
        self.stage.mkdir(parents=True)
        self.ops = {}

    def target(self, rel):
        safe(self.base, rel)
        require(rel not in self.ops, "事务内目标路径重复")
        self.ops[rel] = len(self.ops)
        return self.stage / ("new-" + str(self.ops[rel]))

    def json(self, rel, data):
        self.target(rel).write_bytes(encode(data))

    def commit(self):
        ops = []
        for rel, idx in self.ops.items():
            dest = safe(self.base, rel)
            ops.append([rel, idx, dest.exists()])
        # Publishing the journal precedes any change to the canonical files.
        draft = self.stage / "draft"
        draft.write_bytes(encode(ops))
        draft.replace(self.stage / "journal")
        try:
            for rel, idx, existed in ops:
                dest = safe(self.base, rel)
                dest.parent.mkdir(parents=True, exist_ok=True)
                if existed:
                    dest.replace(self.stage / f"old-{idx}")
                fresh = self.stage / f"new-{idx}"
                if fresh.exists():
                    fresh.replace(dest)
            (self.stage / "journal").replace(self.stage / "done")
        except BaseException:
            recover(self.base, self.stage)
            raise


def recover(base, stage):
    journal = stage / "journal"
    if journal.exists():
        for rel, idx, existed in reversed(read(journal)):
            dest = safe(base, rel)
            backup = stage / f"old-{idx}"
            if backup.exists():
                remove(dest)
                backup.replace(dest)
            elif not existed:
                remove(dest)
    remove(stage)


def directory(root):
    root = project_root(root)
    data = project(root)
    name = "at-science" if Path(data["team_repo"]).name.casefold() == "science" else "science"
    return safe(root, "public/" + name)


@contextmanager
def opened(root, writing=False):
    base = directory(root)
    if not base.exists() and not writing:
        yield base
        return
    base.mkdir(parents=True, exist_ok=True)
    with lock(safe(base, ".lock")):
        staging = safe(base, ".staging")
        if staging.is_dir():
            for stage in staging.iterdir():
                recover(base, safe(base, ".staging/" + stage.name))
        manifest = safe(base, "manifest.json")
        if manifest.exists():
            meta = read(manifest)
            require(meta["schema_version"] == SCHEMA, "科研库格式不匹配")
            if writing and meta["engine_version"] != SCIENCE_MANAGER_VERSION:
                raise Problem("科研库与内核版本不一致", "VERSION_MISMATCH", 409)
        yield base


@contextmanager
def transaction(base):
    tx = Transaction(base)
    try:
        yield tx
        tx.commit()
    finally:
        if tx.stage.exists() and not (tx.stage / "journal").exists():
            remove(tx.stage)


def entries(base):
    for folder in ("papers", "ideas"):
        for path in sorted(safe(base, "entries/" + folder).glob("*.json")):
            yield read(safe(base, path.relative_to(base).as_posix()))


def entry_path(eid):
    from .schema import token

    token(eid)
    require(eid.startswith(("P-", "I-")), "条目 ID 无效")
    folder = "papers" if eid.startswith("P-") else "ideas"
    return f"entries/{folder}/{eid}.json"


def get(base, eid):
    path = safe(base, entry_path(eid))
    if not path.is_file():
        raise Problem("条目不存在", "NOT_FOUND", 404)
    return read(path)


def history_path(eid):
    return entry_path(eid)[:-5] + ".history.jsonl"


def audit(entry, actor, op, changed, skipped=()):
    entry["updated_at"] = now()
    entry["revision"] += 1
    row = dict(
        ts=entry["updated_at"],
        rev=entry["revision"],
        actor=actor,
        op=op,
        changed=sorted(changed),
        skipped_locked_groups=sorted(skipped),
    )
    return (json.dumps(row, ensure_ascii=False) + "\n").encode()


def save(tx, entry, actor, op, changed, skipped=()):
    line = audit(entry, actor, op, changed, skipped)
    tx.json(entry_path(entry["id"]), entry)
    rel = history_path(entry["id"])
    old = safe(tx.base, rel)
    history = tx.target(rel)
    if old.exists():
        shutil.copyfile(old, history)
    with history.open("ab") as out:
        out.write(line)
