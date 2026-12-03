import csv
import hashlib
import json
import os
import stat
import zipfile
import shutil
import re
from pathlib import Path

from .schema import BUNDLE, SLOTS, Problem, groups_for, now, require, safe, token
from .store import digest


def is_redirected(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )


def check_no_redirect(path, message="导入源含重定向路径"):
    current = Path(os.path.abspath(path))
    for ancestor in (*reversed(current.parents), current):
        if ancestor == ancestor.parent:
            continue
        try:
            require(not is_redirected(ancestor), message)
        except FileNotFoundError:
            break


def bundle_digest(folder):
    checksum = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        if p.is_file():
            rel = p.relative_to(folder).as_posix()
            checksum.update(rel.encode() + b"\0" + bytes.fromhex(digest(p)))
    return checksum.hexdigest()


def copy_bundle(source, dest):
    if source.is_file():
        require(not is_redirected(source), "资源包中含重定向路径")
        require(source.suffix.lower() in (".html", ".htm"), "HTML 文件格式不支持")
        folder = source.parent
        sibling_bundle = False
        if source.name.lower() == "index.html" and not dest.is_relative_to(folder):
            all_paths = sorted(folder.rglob("*"))
            sibling_bundle = all(
                not is_redirected(p)
                and (not p.is_file() or p.suffix.lower() in BUNDLE)
                for p in all_paths
            )
        if not sibling_bundle:
            out = safe(dest, "index.html")
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, out)
            return bundle_digest(dest)
        source = folder
    folder = source
    require(folder.is_dir(), "HTML 源路径无效")
    require(not dest.is_relative_to(folder), "HTML 源目录不能包含科研库暂存区")
    index = folder / "index.html"
    require(index.is_file(), "HTML 包需要 index.html")
    files = []
    for p in sorted(folder.rglob("*")):
        require(not is_redirected(p), "资源包中含重定向路径")
        if p.is_file():
            require(p.suffix.lower() in BUNDLE, "不支持的 HTML 资源 " + p.name)
            files.append(p)
    for p in files:
        rel = p.relative_to(folder).as_posix()
        out = safe(dest, rel)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, out)
    return bundle_digest(dest)


def validate_table(path, extension):
    if extension == ".xlsx":
        try:
            with zipfile.ZipFile(path) as archive:
                require("xl/workbook.xml" in archive.namelist(), "XLSX 缺少工作簿")
        except zipfile.BadZipFile as exc:
            raise Problem("无效的 XLSX 工作簿") from exc
    elif extension == ".json":
        require(
            isinstance(json.loads(path.read_text(encoding="utf-8-sig")), (list, dict)),
            "JSON 表应为数组或对象",
        )
    elif extension in (".csv", ".tsv"):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, delimiter="," if extension == ".csv" else "\t", strict=True)
            try:
                require(any(next(reader, [])), "数据表缺少列名")
                for _ in reader:
                    pass
            except csv.Error as exc:
                raise Problem("数据表格式错误") from exc
    else:
        require(path.read_text(encoding="utf-8-sig").strip(), "Markdown 表格为空")


def ingest(tx, e, item, actor, human):
    slot = item["slot"]
    require(slot in {*SLOTS, "summary_html"}, "未知附件槽位")
    blocked = groups_for(e, [slot])
    if blocked and not human:
        return [], blocked
    require(("path" in item) != ("content" in item), "path 与 content 需二选一")
    source = None
    if "content" in item:
        require(slot in ("markdown", "summary_html", "data_table"), "该槽位需要路径导入")
        require(isinstance(item["content"], str) and item["content"].strip(), "内联文本内容不能为空")
        if slot == "data_table":
            require(item.get("format") in ("csv", "tsv", "json", "md"), "内联表须指定 csv、tsv、json 或 md 格式")
    else:
        original = Path(item["path"]).expanduser().absolute()
        check_no_redirect(original)
        source = original.resolve(strict=True)
    folder = "assets/" + e["id"] + "/"
    common = {"generated_by": actor, "updated_at": now()}
    if slot == "summary_html":
        rel = folder + "summary"
        target = tx.target(rel)
        if source is None:
            target.mkdir()
            safe(target, "index.html").write_bytes(item["content"].encode("utf-8"))
            h = bundle_digest(target)
        else:
            h = copy_bundle(source, target)
        e["docs"][slot] = dict(
            common, entry_rel_path=rel + "/index.html", bundle_dir=rel, sha256=h, stale_by_pdf_update=False
        )
        return [slot], []
    if source is None:
        ext = "." + item["format"] if slot == "data_table" else ".md"
    else:
        ext = source.suffix.lower()
        require(source.is_file() and ext in SLOTS[slot], "附件格式不支持")
    if slot == "pdf":
        with source.open("rb") as f:
            require(b"%PDF-" in f.read(1024), "PDF 文件头无效")
        name = "paper.pdf"
    elif slot == "markdown":
        name = "reading.md" if e["kind"] == "paper" else "design.md"
    else:
        if source is None:
            default_id = "table-" + hashlib.sha256(item["content"].encode()).hexdigest()[:16]
        else:
            default_id = (source.stem if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,119}", source.stem)
                          else "asset-" + hashlib.sha256(source.name.encode()).hexdigest()[:16])
        ident = token(item.get("id") or default_id)
        name = ("tables/" if slot == "data_table" else "artifacts/") + ident + ext
    rel = folder + name
    target = tx.target(rel)
    if source is None:
        target.write_bytes(item["content"].encode("utf-8"))
    else:
        shutil.copyfile(source, target)
        common["origin_path"] = str(source)
    h = digest(target)
    record = dict(common, rel_path=rel, sha256=h)
    if slot == "pdf":
        old = e["docs"].get("pdf")
        if old and old["sha256"] != h:
            if not item.get("replace_pdf"):
                raise Problem("替换现有 PDF 需要确认", "REPLACE_PDF_REQUIRED", 409)
            if item.get("keep_previous"):
                prev = safe(tx.base, old["rel_path"])
                shutil.copyfile(prev, tx.target(folder + "pdf-prev/" + digest(prev) + ".pdf"))
            if e["kind"] == "paper":
                e["reading_status"] = "needs_review"
            e["review_state"] = "needs_review"
            for doc in ("markdown", "summary_html"):
                if doc in e["docs"]:
                    e["docs"][doc]["stale_by_pdf_update"] = True
        e["docs"][slot] = record
    elif slot == "markdown":
        target.read_text(encoding="utf-8-sig")
        e["docs"][slot] = dict(record, stale_by_pdf_update=False)
    else:
        group = "data_tables" if slot == "data_table" else "artifacts"
        record.update(id=ident, label=item.get("label") or (source.name if source is not None else ident + ext), format=ext[1:])
        if slot == "data_table":
            validate_table(target, ext)
            source_kind = item.get("source_kind")
            require(source_kind in ("paper_reported", "local_run"), "请指定数据表来源")
            record["source_kind"] = source_kind
            for run in e["runs"]:
                if ident in run["result_table_ids"] and (
                    source_kind != "local_run" or run["run_id"] != item.get("run_id")
                ):
                    run["result_table_ids"].remove(ident)
            if source_kind == "paper_reported":
                prov = item.get("provenance", {})
                require(
                    all(
                        isinstance(prov.get(k), str) and prov[k].strip()
                        for k in ("page", "figure_or_table", "section", "dataset", "setting")
                    ),
                    "论文表缺少出处",
                )
                record["provenance"] = prov
            else:
                rid = item.get("run_id")
                require(any(r["run_id"] == rid for r in e["runs"]), "本地表缺少有效 run_id")
                record["run_id"] = rid
                run = next(r for r in e["runs"] if r["run_id"] == rid)
                if ident not in run["result_table_ids"]:
                    run["result_table_ids"].append(ident)
            e["data_table_status"] = "has_tables"
            e["no_table_reason"] = None
        old = next((x for x in e[group] if x["id"] == ident), None)
        if old and old["rel_path"] != rel:
            tx.target(old["rel_path"])
        e[group] = [x for x in e[group] if x["id"] != ident] + [record]
    return [slot], []
