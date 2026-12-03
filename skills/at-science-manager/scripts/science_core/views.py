"""Read-only projections. The caller holds the library lock."""
import base64
import hashlib
import json

from .schema import Problem, require, safe


def resolved_assets(base, entry):
    result = {}
    for slot, record in entry["docs"].items():
        if slot == "summary_html":
            result["summary_html_entry"] = str(safe(base, record["entry_rel_path"]))
            result["summary_html_bundle"] = str(safe(base, record["bundle_dir"]))
        else:
            result[slot] = str(safe(base, record["rel_path"]))
    for group in ("data_tables", "artifacts"):
        result[group] = [{"id": r["id"], "path": str(safe(base, r["rel_path"]))} for r in entry[group]]
    return result


def query_view(root, base, matches, query):
    filters = ("reading_status", "review_state", "stage")
    matches = [e for e in matches if all(key not in query or e.get(key) == query[key] for key in filters)
               and ("priority" not in query or e.get("evaluation", {}).get("priority") == query["priority"])
               and ("tag" not in query or query["tag"] in e["tags"])]
    field = query.get("sort", "id")
    def ordering(e):
        return str(e.get(field, "")).casefold(), e["id"]
    matches.sort(key=ordering, reverse=query.get("order") == "desc")
    criteria = {k: v for k, v in query.items() if k not in ("cursor", "limit", "summary_only")}
    scope = [str(root), criteria, [(e["id"], e["revision"]) for e in matches]]
    offset, stop, cursor = page_range(scope, query.get("cursor"), query.get("limit", 50), len(matches))
    rows = matches[offset:stop]
    if query.get("summary_only", True):
        fields = ("id", "kind", "title", "revision", "reading_status", "review_state", "stage", "tags", "locked_groups")
        rows = [{**{k: e[k] for k in fields if k in e},
                 **({"priority": e["evaluation"]["priority"]} if e["kind"] == "idea" else {})} for e in rows]
    return dict(initialized=safe(base, "manifest.json").is_file(), project_root=str(root),
                total=len(matches), returned=len(rows), entries=rows, next_cursor=cursor)


def page_range(scope, cursor, limit, size):
    digest = hashlib.sha256(json.dumps(scope, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24]
    start = 0
    if cursor is not None:
        try:
            require(isinstance(cursor, str) and len(cursor) <= 256, "游标无效")
            signature, start = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
        except (ValueError, TypeError, UnicodeError) as exc:
            raise Problem("游标无效") from exc
        if signature != digest:
            raise Problem("检索条件或结果已改变，请从首页重新查询", "REVISION_CONFLICT", 409)
        require(type(start) is int and 0 <= start <= size, "游标位置无效")
    stop = min(start + limit, size)
    next_cursor = None
    if stop < size:
        next_cursor = base64.urlsafe_b64encode(json.dumps([digest, stop]).encode()).decode()
    return start, stop, next_cursor
