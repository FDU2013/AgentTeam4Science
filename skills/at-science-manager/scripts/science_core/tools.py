"""Public MCP tool descriptions and the mapping to shared engine operations."""
import re
from pathlib import Path

from . import engine
from .reading import read_asset
from .schema import Problem, RISK, SLOTS, safe
from .store import directory
from .version import installed_status

TEXT = {"type": "string", "minLength": 1}
STRING = {"type": "string"}
FLAG = {"type": "boolean"}
INT = {"type": "integer", "minimum": 0}
META = {"type": "object"}
ENTRY = {**TEXT, "pattern": "^[PI]-[A-Za-z0-9_-]+$"}


def obj(fields, required=()):
    return {"type": "object", "properties": fields, "required": list(required), "additionalProperties": False}


def enum(values):
    return {"type": "string", "enum": list(values)}


def array(items):
    return {"type": "array", "items": items}


KIND = enum(("paper", "idea"))
FILE = obj({"slot": enum((*SLOTS, "summary_html")), "path": TEXT, "id": TEXT, "label": TEXT,
            "source_kind": enum(("paper_reported", "local_run")), "provenance": META, "run_id": TEXT,
            "replace_pdf": FLAG, "keep_previous": FLAG, "content": TEXT,
            "format": enum(("csv", "tsv", "json", "md"))}, ["slot"])
FILE["oneOf"] = [{"required": ["path"]}, {"required": ["content"]}]
RUN = obj({"run_id": TEXT, "status": enum(("succeeded", "failed")), "git_commit": TEXT, "params": TEXT,
           "dataset": TEXT, "conclusion": TEXT, "code_dir": STRING, "result_table_ids": array(TEXT)},
          ["status", "git_commit", "params", "dataset", "conclusion"])
RUN["additionalProperties"] = True
CANDIDATE = obj({"id": TEXT, "kind": enum(("command", "ps1", "bat", "cmd", "lnk")), "label": TEXT,
                 "target_path": TEXT, "executable": TEXT, "args": array(STRING), "cwd": TEXT}, ["id", "kind"])
ASSESSMENT = {"source_id": ENTRY, "target_id": ENTRY, "relation_types": {**array(enum(engine.RELATION_TYPES)), "minItems": 1},
              "relevance_score": {**INT, "maximum": 100}, "novelty_risk": enum(RISK), "novelty_risk_reason": TEXT,
              "overlaps": obj(dict.fromkeys(("problem", "method", "contribution"), STRING), ["problem", "method", "contribution"]),
              "differentiation": TEXT}
REV = {"id": ENTRY, "expected_revision": INT}
MATERIAL = {"patch": META, "files": array(FILE), "complete_reading": FLAG}


def tool(name, description, fields, required=(), *, read=False, destructive=False, idempotent=False):
    fields = {"working_dir": TEXT, **fields}
    if not read:
        fields["skill"] = TEXT
    return {"name": "science_" + name, "description": description,
            "inputSchema": obj(fields, ["working_dir", *required]),
            "annotations": {"readOnlyHint": read, "destructiveHint": destructive,
                            "idempotentHint": read or idempotent, "openWorldHint": False}}


TOOLS = {t["name"]: t for t in (
    tool("query", "检索论文或 Idea；默认返回 50 条摘要。", {"kind": KIND, "query": STRING, "summary_only": FLAG,
         "limit": {**INT, "minimum": 1, "maximum": 200}, "cursor": TEXT, "tag": TEXT,
         "reading_status": enum(("unread", "skimmed", "deep_read", "needs_review")),
         "review_state": enum(("draft", "needs_review", "reviewed")),
         "stage": enum(("spark", "literature_check", "prototyping", "experimenting", "writing", "paused", "dropped")),
         "priority": enum(("P0", "P1", "P2", "P3")), "sort": enum(("id", "title", "updated_at")),
         "order": enum(("asc", "desc"))}, read=True),
    tool("get", "读取条目、托管正本路径及可选关系和历史。", {"id": ENTRY, "include_history": FLAG,
         "include_relations": FLAG}, ["id"], read=True),
    tool("inspect", "检查科研库一致性、版本和回收站。", {"run_lint": FLAG, "include_trash": FLAG}, read=True),
    tool("read_asset", "分页读取托管文本或解析后的 CSV/TSV；offset 为字节或记录序号，沿用 next_offset。",
         {"entry_id": ENTRY, "slot": enum(("markdown", "summary_html", "data_table", "artifact")), "asset_id": TEXT,
          "offset": INT, "max_bytes": {**INT, "minimum": 4, "maximum": 65536},
          "max_rows": {**INT, "minimum": 1, "maximum": 200}, "mode": enum(("auto", "text"))},
         ["entry_id"], read=True),
    tool("create_entry", "论文需标题、URL 或 PDF；Idea 需 one_liner。用稳定幂等键重试。",
         {"kind": KIND, "idempotency_key": TEXT, "title": TEXT, "url": TEXT, "pdf": TEXT, "one_liner": TEXT,
          **MATERIAL}, ["kind"], idempotent=True),
    tool("update_entry", "按 revision 更新元数据；返回跳过的人工锁定区块。", {**REV, "patch": META,
         "replace_fields": array(enum(sorted(engine.REPLACEABLE)))}, ["id", "patch"]),
    tool("ingest_assets", "在一个事务中归档材料、出处和精读状态。", {**REV, **MATERIAL, "replace_pdf": FLAG}, ["id", "files"]),
    tool("record_run", "记录提交、参数、数据集及实验结论。", {**REV, "run": RUN}, ["id", "run"], idempotent=True),
    tool("register_launch", "登记供网页用户审查的启动候选。", {**REV, "candidate": CANDIDATE}, ["id", "candidate"], idempotent=True),
    tool("link_entries", "建立或重评条目关系，分别记录相关度和新颖性风险。", {**ASSESSMENT, "expected_graph_revision": INT},
         ASSESSMENT, idempotent=True),
    tool("update_relation", "标记关系待复核或解除关系。", {"action": enum(("mark_review", "unlink")), "relation_id": TEXT,
         "reason": TEXT, "expected_graph_revision": INT}, ["action", "relation_id"], destructive=True),
    tool("recycle_entry", "先预检并展示影响，确认后软删；按 trash_id 恢复。", {**REV, "trash_id": TEXT,
         "action": enum(("preview_delete", "soft_delete", "restore"))}, ["action"], destructive=True),
)}

TOOLS["science_read_asset"]["inputSchema"]["anyOf"] = [{"required": ["slot"]}, {"required": ["asset_id"]}]


def validate(value, schema, path="arguments"):
    types = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int}
    if type(value) is not types[schema["type"]] or ("enum" in schema and value not in schema["enum"]):
        raise ValueError(f"{path} 类型或取值无效")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        missing = set(schema.get("required", ())) - value.keys()
        unknown = value.keys() - props.keys() if schema.get("additionalProperties") is False else set()
        if missing or unknown:
            raise ValueError(f"{path} 缺少 {sorted(missing)} 或含未知字段 {sorted(unknown)}")
        if "anyOf" in schema and not any(set(alt["required"]) <= value.keys() for alt in schema["anyOf"]):
            raise ValueError(f"{path} 需要提供 slot 或 asset_id")
        alternatives = schema.get("oneOf")
        if alternatives and sum(set(alt["required"]) <= value.keys() for alt in alternatives) != 1:
            raise ValueError(f"{path} 需且仅能选择一种输入")
        for key in value.keys() & props.keys():
            validate(value[key], props[key], f"{path}.{key}")
    elif isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            raise ValueError(f"{path} 数组过短")
        for index, item in enumerate(value):
            validate(item, schema["items"], f"{path}[{index}]")
    elif isinstance(value, str):
        if len(value.strip()) < schema.get("minLength", 0) or ("pattern" in schema and not re.fullmatch(schema["pattern"], value)):
            raise ValueError(f"{path} 文本无效")
    elif type(value) is int and not schema.get("minimum", value) <= value <= schema.get("maximum", value):
        raise ValueError(f"{path} 超出允许范围")


def resolve_input_path(working_dir, raw):
    path = Path(raw).expanduser()
    return str(path if path.is_absolute() else working_dir / path)


def call(root, name, args):
    q = dict(args)
    working_dir = Path(q.pop("working_dir"))
    if "pdf" in q:
        q["pdf"] = resolve_input_path(working_dir, q["pdf"])
    if "files" in q:
        q["files"] = [{**item, "path": resolve_input_path(working_dir, item["path"])} if "path" in item else item for item in q["files"]]
    own = Path(__file__).resolve().parents[2]
    installed_copy = (own / ".agentteam-install.json").is_file()
    if not TOOLS[name]["annotations"]["readOnlyHint"] and q.get("action") != "preview_delete" and installed_copy:
        if not installed_status(own)["writable"]:
            raise Problem("当前科研技能版本需要同步，请在原安装目录更新", "VERSION_MISMATCH", 409)
    if name == "science_read_asset":
        return read_asset(root, q)
    if name == "science_query":
        return engine.execute(root, "search", {**q, "query_view": True})
    if name == "science_get":
        return engine.execute(root, "show", dict(id=q["id"], relations=q.get("include_relations"),
                              history=q.get("include_history"), resolved_assets=True))
    if name == "science_inspect":
        result = {"initialized": safe(directory(root), "manifest.json").is_file()}
        if q.get("run_lint", True):
            result["lint"] = engine.execute(root, "lint", {})
            status = installed_status(own if installed_copy else None)
            result["lint"]["version_status"] = status
            if status["active_host"] is None and not status["writable"]:
                result["lint"]["issues"].append(f"当前科研技能副本需要同步：{own}")
            for host, copy in status["hosts"].items():
                if copy["installed"] and (not copy["writable"] or not copy["mcp_entrypoint_present"]):
                    result["lint"]["issues"].append(f"{host} 科研技能需要同步：python install.py --host {host}")
        if q.get("include_trash", True):
            result["trash"] = engine.execute(root, "trash", {})
        return result
    if name == "science_create_entry":
        op = "add-" + q.pop("kind")
    elif name == "science_update_relation":
        op = q.pop("action").replace("_", "-")
        q["id"] = q.pop("relation_id")
    elif name == "science_recycle_entry":
        action = q.pop("action")
        op = "restore" if action == "restore" else "delete"
        if ("trash_id" if op == "restore" else "id") not in q:
            raise Problem("restore 需要 trash_id，删除及预检需要 id")
        q["dry_run"] = action == "preview_delete"
    else:
        op = {"science_update_entry": "update", "science_ingest_assets": "ingest", "science_record_run": "add-run",
              "science_register_launch": "register-launch", "science_link_entries": "link"}[name]
    result = engine.execute(root, op, q, human=False)
    if op == "update":
        result.setdefault("no_op", False)
    return result
