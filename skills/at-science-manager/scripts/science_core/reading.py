"""Bounded views of assets named by an entry's managed metadata."""
import codecs
import csv
from itertools import islice
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

from project_registry import project_key
from .schema import Problem, require, safe, token
from .store import entries, get, opened, read
from .views import page_range

MIME = {".md": "text/markdown", ".html": "text/html", ".csv": "text/csv", ".tsv": "text/tab-separated-values",
        ".txt": "text/plain", ".json": "application/json"}
DEFAULT_BYTES = 16384
DEFAULT_ROWS = 100


def descriptors(entry):
    for slot in ("markdown", "summary_html"):
        record = entry["docs"].get(slot)
        if record:
            rel = record.get("entry_rel_path") if slot == "summary_html" else record["rel_path"]
            alias = "summary.html" if slot == "summary_html" else Path(rel).name
            yield slot, None, alias, rel
    for group, slot, prefix in (("data_tables", "data_table", "tables"), ("artifacts", "artifact", "artifacts")):
        for record in entry[group]:
            if Path(record["rel_path"]).suffix.lower() in MIME:
                ident = token(record["id"])
                yield slot, ident, prefix + "/" + ident, record["rel_path"]


def text_page(path, offset, budget):
    with path.open("rb") as stream:
        require(offset <= stream.seek(0, 2), "offset 超出文件")
        stream.seek(offset)
        data = stream.read(budget + 1)
    more = len(data) > budget
    decoder = codecs.getincrementaldecoder("utf-8-sig" if offset == 0 else "utf-8")()
    chunk = data[:budget]
    text = decoder.decode(chunk, final=not more)
    consumed = len(chunk) - len(decoder.getstate()[0])
    return dict(mode="text", text=text, offset=offset, truncated=more,
                next_offset=offset + consumed if more else None)


def byte_size(value):
    return len(json.dumps(value, ensure_ascii=False).encode())


def table_page(path, offset, budget, limit):
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter="\t" if path.suffix.lower() == ".tsv" else ",", strict=True)
        columns = next(reader, [])
        remaining = budget - byte_size(columns)
        if remaining < 0:
            return {**text_page(path, 0, budget), "reason": "列名超出分页预算，后续使用 mode=text"}
        records = islice(reader, offset, None)
        for row in records:
            size = byte_size(row) + 2
            if size > remaining and not rows:
                # Preserve full-record pagination. Text mode can retrieve every byte of this file.
                return dict(mode="rows", columns=columns, rows=[], offset=offset, oversized_row=offset,
                            reason="单条记录超出预算；增大 max_bytes 或使用 mode=text 按字节读取",
                            truncated=True, next_offset=offset + 1 if next(records, None) is not None else None)
            if len(rows) == limit or size > remaining:
                break
            rows.append(row)
            remaining -= size
        else:
            return dict(mode="rows", columns=columns, rows=rows, offset=offset, truncated=False, next_offset=None)
    return dict(mode="rows", columns=columns, rows=rows, offset=offset, truncated=True, next_offset=offset + len(rows))


def read_asset(root, q):
    eid = q["entry_id"]
    with opened(root) as base:
        entry = get(base, eid)
        slot_arg = q.get("slot")
        asset_arg = q.get("asset_id")
        if slot_arg in ("data_table", "artifact") and not asset_arg:
            available = [d[1] for d in descriptors(entry) if d[0] == slot_arg]
            hint = f"；可用 asset_id：{', '.join(available)}" if available else ""
            raise Problem(f"读取 {slot_arg} 须提供 asset_id{hint}", "INVALID", 400)
        if slot_arg in ("markdown", "summary_html") and asset_arg is not None:
            raise Problem(f"读取 {slot_arg} 不应传入 asset_id", "INVALID", 400)
        matches = [d for d in descriptors(entry) if ("slot" not in q or q["slot"] == d[0])
                   and d[1] == asset_arg]
        require(len(matches) <= 1, "数据表与附件使用了同一 ID，请指定 slot")
        for slot, asset_id, alias, rel in matches:
            path = safe(base, rel)
            require(path.is_relative_to(safe(base, "assets/" + eid)), "资产不属于该条目")
            ext = path.suffix.lower()
            require(ext in MIME, "仅支持托管文本")
            offset, budget = q.get("offset", 0), q.get("max_bytes", DEFAULT_BYTES)
            try:
                if ext in (".csv", ".tsv") and q.get("mode") != "text":
                    page = table_page(path, offset, budget, q.get("max_rows", DEFAULT_ROWS))
                else:
                    page = text_page(path, offset, budget)
            except (UnicodeError, csv.Error) as exc:
                raise Problem(f"文本编码、分页位置或表格格式无效：{exc}") from exc
            return dict(entry_id=eid, slot=slot, asset_id=asset_id, revision=entry["revision"],
                        uri=f"science://{project_key(root)}/{eid}/{alias}", mime_type=MIME[ext], **page)
        raise Problem("没有此托管文本资产", "NOT_FOUND", 404)


def resource_list(projects, cursor):
    rows = []
    warnings = []
    for key, root in sorted(projects.items()):
        try:
            with opened(root) as base:
                for folder in ("papers", "ideas"):
                    for path in sorted(safe(base, "entries/" + folder).glob("*.json")):
                        try:
                            entry = read(safe(base, path.relative_to(base).as_posix()))
                            for slot, _, alias, rel in descriptors(entry):
                                mime = MIME[Path(rel).suffix.lower()]
                                if mime in ("text/csv", "text/tab-separated-values"):
                                    mime = "application/json"
                                rows.append({"uri": f"science://{key}/{entry['id']}/{alias}",
                                             "name": f"{entry['id']} · {entry['title']} · {alias}", "mimeType": mime})
                        except (OSError, ValueError, KeyError, TypeError) as exc:
                            warnings.append(f"{root.name}/{path.name}: {exc}")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            warnings.append(f"{root.name}: {exc}")
    rows.sort(key=lambda r: r["uri"])
    start, stop, next_cursor = page_range([r["uri"] for r in rows], cursor, 100, len(rows))
    result = {"resources": rows[start:stop]}
    if next_cursor:
        result["nextCursor"] = next_cursor
    if warnings:
        result["_meta"] = {"warnings": warnings}
    return result


def resource_read(projects, uri):
    parsed = urlsplit(uri)
    require(parsed.scheme == "science" and not parsed.fragment and parsed.netloc in projects, "资源 URI 项目无效")
    root = projects[parsed.netloc]
    parts = parsed.path.split("/")
    require(len(parts) in (3, 4) and parts[0] == "", "资源 URI 路径无效")
    eid = token(parts[1])
    query = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
    require(set(query) <= {"offset", "mode"} and all(len(v) == 1 for v in query.values()), "分页参数无效")
    raw_offset = query.get("offset", ["0"])[0]
    require(re.fullmatch(r"[0-9]{1,18}", raw_offset), "offset 无效")
    mode = query.get("mode", ["auto"])[0]
    require(mode in ("auto", "text"), "读取模式无效")
    if len(parts) == 4:
        require(parts[2] in ("tables", "artifacts"), "资源槽位无效")
        slot, asset_id = ("data_table" if parts[2] == "tables" else "artifact"), token(parts[3])
    else:
        expected = "reading.md" if eid.startswith("P-") else "design.md"
        require(parts[2] in (expected, "summary.html"), "资源未登记")
        slot, asset_id = ("summary_html" if parts[2] == "summary.html" else "markdown"), None
    page = read_asset(root, dict(entry_id=eid, slot=slot, asset_id=asset_id, offset=int(raw_offset), mode=mode))
    meta = {"truncated": page["truncated"]}
    if page["next_offset"] is not None:
        suffix = "&mode=text" if page["mode"] == "text" else ""
        meta["nextUri"] = page["uri"] + "?offset=" + str(page["next_offset"]) + suffix
    if "reason" in page:
        meta["reason"] = page["reason"]
        meta["textUri"] = page["uri"] + "?mode=text"
    is_table = page["mode"] == "rows"
    content = json.dumps(page, ensure_ascii=False) if is_table else page["text"]
    return {"contents": [{"uri": uri, "mimeType": "application/json" if is_table else page["mime_type"],
                          "text": content}], "_meta": meta}
