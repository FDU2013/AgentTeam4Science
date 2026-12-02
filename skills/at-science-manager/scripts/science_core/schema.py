"""Metadata and identifier validation shared by every write surface."""

import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote, urlsplit

from .version import SCHEMA

GROUPS = {
    "bibliographic": {"bibliographic", "title", "short_title", "title_inferred"},
    "summary_takeaways": {"summary", "takeaways", "core", "tags"},
    "metrics": {"metrics"},
    "doc_markdown": {"markdown"},
    "doc_summary_html": {"summary_html"},
    "data_tables": {"data_table", "data_table_status", "no_table_reason"},
    "notes": {"notes"},
}
RISK = ("none", "low", "medium", "high", "critical")
PROTECTED = {
    "id",
    "kind",
    "schema_version",
    "revision",
    "idempotency_key",
    "docs",
    "data_tables",
    "artifacts",
    "runs",
    "created_at",
    "updated_at",
}
SLOTS = {
    "pdf": {".pdf"},
    "markdown": {".md"},
    "data_table": {".md", ".csv", ".tsv", ".json", ".xlsx"},
    "artifact": {".pdf", ".md", ".txt", ".png", ".jpg", ".jpeg", ".webp", ".csv", ".tsv", ".json", ".xlsx"},
}
BUNDLE = {".html", ".css", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".woff", ".woff2", ".svg"}


class Problem(ValueError):
    def __init__(self, message, code="INVALID", status=400, **details):
        super().__init__(message)
        self.code, self.status, self.details = code, status, details


def require(condition, message):
    if not condition:
        raise Problem(message)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def token(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,119}", value), "标识无效")
    return value


def reserved(part):
    if hasattr(os.path, "isreserved"):
        return os.path.isreserved(part)
    return PureWindowsPath(part).is_reserved()


def safe(root, relative):
    raw = str(relative)
    parts = raw.split("/")
    require(
        not PureWindowsPath(raw).anchor
        and "\\" not in raw
        and ":" not in raw
        and all(p not in ("", ".", "..") and p == p.rstrip(" .") and not reserved(p) for p in parts),
        "路径越界",
    )
    dest = root.joinpath(*parts)
    # Inspect directory entries without resolving a path while another process
    # creates its last component or holds the Windows byte lock.
    current = root
    for part in (None, *parts):
        if part is not None:
            current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            break
        redirected = stat.S_ISLNK(info.st_mode) or bool(
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        )
        require(not redirected, f"路径重定向：{current}")
    return dest


OPTIONAL_CLEARABLE = {
    "metrics": {"citations", "github_stars"},
    "evaluation": {"novelty", "feasibility", "impact"},
}


def merge(target, changes, *, parent=None):
    clearable = OPTIONAL_CLEARABLE.get(parent, ())
    for key, value in changes.items():
        if value is None and key in clearable:
            target.pop(key, None)
        elif isinstance(value, dict) and isinstance(target.get(key), dict):
            merge(target[key], value, parent=key)
        else:
            target[key] = value


def new(kind, q, eid):
    one = q.get("one_liner") or q.get("core", {}).get("one_liner")
    title = q.get("title")
    url = q.get("url") or q.get("bibliographic", {}).get("url")
    pdf = q.get("pdf")
    require(
        bool(one) if kind == "idea" else bool(title or url or pdf), "请提供一句话 Idea 或论文标题、URL、PDF"
    )
    fallback = (
        one
        if kind == "idea"
        else (Path(pdf).stem if pdf else unquote(urlsplit(url or "").path.strip("/").split("/")[-1]) or url)
    )
    e = dict(
        schema_version=SCHEMA,
        id=eid,
        idempotency_key=q.get("idempotency_key"),
        kind=kind,
        title=title or fallback,
        title_inferred=not bool(title),
        short_title="",
        summary="",
        tags=[],
        docs={},
        data_table_status="pending",
        no_table_reason=None,
        data_tables=[],
        workspace={"dir": "", "launch_candidates": []},
        runs=[],
        locked_groups=[],
        review_state="draft",
        artifacts=[],
        notes="",
        created_at=now(),
        revision=0,
    )
    if kind == "paper":
        e.update(
            reading_status="unread",
            bibliographic={"authors": [], "url": url},
            metrics={},
            takeaways={"claims": [], "strengths": [], "limitations": []},
        )
    else:
        e.update(
            stage="spark",
            core={"one_liner": one},
            evaluation={"priority": "P2"},
            timeline={"proposed_at": now()[:10]},
            team_links={"task_ids": []},
        )
    return e


def groups_for(e, keys):
    return {group for group in e["locked_groups"] if GROUPS[group].intersection(keys)}


def text_list(value):
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value)


def date_string(value, *, partial=False):
    if value is None:
        return True
    if not isinstance(value, str):
        return False
    try:
        from datetime import date

        if partial and re.fullmatch(r"[0-9]{4}(-[0-9]{2})?", value):
            value += "-01" * (2 - value.count("-"))
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def check(e):
    require(type(e["title_inferred"]) is bool, "title_inferred 应为布尔值")
    require(isinstance(e["title"], str) and e["title"].strip(), "标题不能为空")
    for k in ("short_title", "summary", "notes"):
        require(isinstance(e[k], str), k)
    for k in ("tags", "locked_groups"):
        require(isinstance(e[k], list) and all(isinstance(x, str) for x in e[k]), k)
    require(all(k in GROUPS for k in e["locked_groups"]), "区块锁无效")
    require(e["review_state"] in ("draft", "needs_review", "reviewed"), "复核状态无效")
    require(isinstance(e["workspace"], dict) and isinstance(e["workspace"].get("dir"), str), "代码目录无效")
    require(e["data_table_status"] in ("pending", "has_tables", "none_applicable"), "数据表状态无效")
    if e["data_table_status"] == "none_applicable":
        require(
            isinstance(e["no_table_reason"], str) and e["no_table_reason"].strip(), "请说明无实验表的原因"
        )
        require(not any(t["source_kind"] == "paper_reported" for t in e["data_tables"]), "条目已有论文数据表")
    if e["data_table_status"] == "has_tables":
        require(e["data_tables"], "请先导入数据表")
    if e["kind"] == "paper":
        require(e["reading_status"] in ("unread", "skimmed", "deep_read", "needs_review"), "阅读状态无效")
        b = e["bibliographic"]
        require(
            isinstance(b, dict) and b.get("publication_type") in (None, "published", "preprint"),
            "出版类型无效",
        )
        require(text_list(b.get("authors", [])), "作者应为名称列表")
        for date_key in ("published_date", "preprint_date"):
            require(date_string(b.get(date_key), partial=True), "发表日期格式无效")
        require(isinstance(e["takeaways"], dict) and isinstance(e["metrics"], dict), "论文元数据无效")
        for key, m in e["metrics"].items():
            require(
                key in ("citations", "github_stars")
                and isinstance(m, dict)
                and type(m.get("count")) is int
                and m["count"] >= 0
                and isinstance(m.get("source"), str)
                and m["source"].strip()
                and m.get("collected_at")
                and date_string(m["collected_at"]),
                "指标需要数量、来源和采集日期",
            )
    else:
        require(
            e["stage"]
            in ("spark", "literature_check", "prototyping", "experimenting", "writing", "paused", "dropped"),
            "Idea 阶段无效",
        )
        require(
            isinstance(e["core"].get("one_liner"), str) and e["core"]["one_liner"].strip(),
            "请提供一句话 Idea",
        )
        require(e["evaluation"].get("priority") in ("P0", "P1", "P2", "P3"), "优先级无效")
        for key in ("novelty", "feasibility", "impact"):
            if key in e["evaluation"]:
                require(type(e["evaluation"][key]) is int and 1 <= e["evaluation"][key] <= 5, "评分应为 1–5")
        require(
            isinstance(e["team_links"], dict) and text_list(e["team_links"].get("task_ids")),
            "task_ids 应为编号数组",
        )
        require(
            isinstance(e["timeline"], dict)
            and date_string(e["timeline"].get("proposed_at"))
            and date_string(e["timeline"].get("target_deadline")),
            "Idea 日期格式无效",
        )
