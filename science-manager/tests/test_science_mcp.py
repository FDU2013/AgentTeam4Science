"""Exercise the wire protocol and the host against disposable AT projects."""
import json
import os
from pathlib import Path
from urllib.request import urlopen
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "skills/at-science-manager/scripts/sm_mcp.py"
sys.path.insert(0, str(SCRIPT.parent))
from science_core.engine import execute


class Rpc:
    def __init__(self, cmd, cwd, env=None):
        self.process = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL)
        self.lines = queue.Queue()
        self.seq = 0
        self.roots = []
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        for line in self.process.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def send(self, **msg):
        self.process.stdin.write((json.dumps({"jsonrpc": "2.0", **msg}) + "\n").encode())
        self.process.stdin.flush()

    def request(self, method, **params):
        self.seq += 1
        self.send(id=self.seq, method=method, params=params)
        while True:
            line = self.lines.get(timeout=40)
            if line is None:
                raise AssertionError("RPC process exited")
            frame = json.loads(line)
            if frame.get("method") == "roots/list":
                self.send(id=frame["id"], result={"roots": self.roots})
            elif frame.get("id") == self.seq:
                return frame

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.reader.join()
        self.process.stdout.close()


class ScienceMcp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="科研 MCP-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "团队"
        self.role = self.root / "AT_研究员"
        self.role.mkdir(parents=True)
        self.config = {"format": "agent-team/v3", "current_version": "v1.0", "team_repo": "public/team",
                       "members": [], "id": "project1", "name": "科研"}
        (self.root / "AT.json").write_text(json.dumps(self.config), encoding="utf-8")
        self.env = dict(os.environ, CODEX_HOME=str(self.base / ".codex"),
                        ANTIGRAVITY_CONFIG_HOME=str(self.base / ".gemini/config"))
        self.rpc = Rpc([sys.executable, "-B", str(SCRIPT)], self.root, self.env)
        self.addCleanup(self.rpc.close)
        self.rpc.roots = [{"uri": self.root.as_uri()}]
        self.hello = self.rpc.request("initialize", protocolVersion="2025-11-25", capabilities={"roots": {}})["result"]
        self.rpc.send(method="notifications/initialized")

    def invoke(self, name, **args):
        return self.rpc.request("tools/call", name="science_" + name,
                                arguments={"working_dir": str(self.role), **args})

    def call(self, name, **args):
        result = self.invoke(name, **args)["result"]
        self.assertFalse(result.get("isError"), result)
        self.assertEqual(result["structuredContent"], json.loads(result["content"][0]["text"]))
        return result["structuredContent"]

    def problem(self, code, name, **args):
        result = self.invoke(name, **args)["result"]
        self.assertTrue(result["isError"])
        body = json.loads(result["content"][0]["text"])
        self.assertEqual(body["code"], code, body)
        return body

    def test_discovery_and_boundaries(self):
        self.assertEqual(self.hello["serverInfo"]["name"], "agent-team-science")
        self.assertIn("preview_delete", self.hello["instructions"])
        catalog = self.rpc.request("tools/list")["result"]["tools"]
        self.assertEqual(len(catalog), 12)
        self.assertEqual(len([t for t in catalog if t["name"] != "science_read_asset"]), 11)
        self.assertEqual(sum(t["annotations"]["readOnlyHint"] for t in catalog), 4)
        self.assertEqual(sum(t["annotations"]["destructiveHint"] for t in catalog), 2)
        for tool in catalog:
            self.assertFalse(tool["inputSchema"]["additionalProperties"])
        self.assertFalse(self.call("query")["initialized"])
        self.assertFalse((self.root / "public").exists())
        self.problem("INVALID", "query", working_dir=str(self.base))
        self.problem("INVALID", "query", working_dir=".")
        self.assertEqual(self.invoke("query", limit=True)["error"]["code"], -32602)
        for name in ("approve", "run", "purge", "lock", "unlock"):
            self.assertEqual(self.invoke(name)["error"]["code"], -32602)
        self.assertEqual(self.invoke("query", human=True)["error"]["code"], -32602)
        for roots in (None, []):
            self.rpc.roots = roots
            self.assertFalse(self.call("inspect")["initialized"])
        self.assertEqual(self.rpc.request("ping")["result"], {})

    def test_protocol_versions_and_invalid_frames(self):
        for version in ("2025-06-18", "2025-03-26", "2024-11-05"):
            rpc = Rpc([sys.executable, "-B", str(SCRIPT)], self.root, self.env)
            try:
                self.assertEqual(rpc.request("initialize", protocolVersion=version)["result"]["protocolVersion"], version)
                rpc.send(method="notifications/initialized")
                rpc.process.stdin.write(b"invalid-json\n")
                rpc.process.stdin.flush()
                self.assertEqual(json.loads(rpc.lines.get(timeout=5))["error"]["code"], -32700)
                reply = rpc.request("tools/call", name="science_query", arguments={"working_dir": str(self.role)})["result"]
                self.assertEqual("structuredContent" in reply, version == "2025-06-18")
                self.assertFalse(json.loads(reply["content"][0]["text"])["initialized"])
                self.assertEqual(rpc.request("unknown/method")["error"]["code"], -32601)
            finally:
                rpc.close()

    def test_reading_runs_graph_and_recycle(self):
        idea = self.call("create_entry", kind="idea", one_liner="一次实验")["entry"]["id"]
        pdf = self.base / "外部 原文.pdf"
        pdf.write_bytes(b"%PDF-1.4\n")
        paper = self.call("create_entry", kind="paper", pdf=str(pdf), idempotency_key="arxiv:1")["entry"]
        self.assertTrue(self.call("create_entry", kind="paper", pdf=str(pdf), idempotency_key="arxiv:1")["replayed"])
        eid = paper["id"]
        bundle = self.base / "摘要"
        bundle.mkdir()
        (bundle / "index.html").write_text('<img src="plot.svg">', encoding="utf-8")
        (bundle / "plot.svg").write_text("<svg/>", encoding="utf-8")
        md = self.base / "笔记.md"
        md.write_text("实验见第 2 页", encoding="utf-8")
        table = self.base / "results.csv"
        table.write_text("model,metric\na,10\n")
        provenance = dict.fromkeys(("page", "figure_or_table", "section", "dataset", "setting"), "2")
        ingested = self.call("ingest_assets", id=eid, expected_revision=paper["revision"], complete_reading=True,
                             files=[{"slot": "markdown", "path": str(md)}, {"slot": "summary_html", "path": str(bundle)},
                                    {"slot": "data_table", "path": str(table), "id": "t1", "source_kind": "paper_reported",
                                     "provenance": provenance}])["entry"]
        self.assertEqual((ingested["reading_status"], ingested["review_state"]), ("deep_read", "needs_review"))
        graph = self.call("link_entries", source_id=eid, target_id=idea, relation_types=["baseline"], relevance_score=70,
                          novelty_risk="low", novelty_risk_reason="评估", overlaps=dict.fromkeys(("problem", "method", "contribution"), "比较"),
                          differentiation="差异")
        rel = graph["relations"][0]["id"]
        err = self.problem("REVISION_CONFLICT", "update_relation", relation_id=rel, action="mark_review", reason="修订",
                           expected_graph_revision=0)
        self.assertEqual(err["revision"], graph["revision"])
        self.call("update_relation", relation_id=rel, action="mark_review", reason="修订")
        self.call("record_run", id=eid, run=dict(run_id="run1", status="succeeded", git_commit="abc", params="default",
                                               dataset="fixture", conclusion="成功"))
        self.call("ingest_assets", id=eid, files=[dict(slot="data_table", id="local", source_kind="local_run",
                                                       run_id="run1", path=str(table))])
        self.call("register_launch", id=eid, candidate=dict(id="candidate", kind="ps1", target_path="run.ps1"))
        view = self.call("get", id=eid, include_history=True, include_relations=True)
        self.assertTrue(view["history"])
        self.assertEqual(view["entry"]["runs"][0]["result_table_ids"], ["local"])
        self.assertTrue(Path(view["resolved_assets"]["summary_html_entry"]).is_file())
        self.assertTrue((Path(view["resolved_assets"]["summary_html_bundle"]) / "plot.svg").is_file())
        self.assertEqual(self.call("inspect")["lint"]["issues"], [])
        self.assertTrue(self.call("recycle_entry", id=eid, action="preview_delete")["detached_relations"])
        deleted = self.call("recycle_entry", id=eid, action="soft_delete", expected_revision=view["entry"]["revision"])
        self.assertTrue(pdf.is_file())
        self.call("recycle_entry", action="restore", trash_id=deleted["trash_id"])
        self.assertEqual(self.call("get", id=eid, include_relations=True)["relations"][0]["id"], rel)
        self.call("update_relation", action="unlink", relation_id=rel)

    def test_web_lease_protection_and_revision(self):
        e = self.call("create_entry", kind="paper", title="测试")["entry"]
        eid = e["id"]
        lease = execute(self.root, "lock", {"id": eid}, human=True)
        self.assertIn("remaining", self.problem("ENTRY_LOCKED", "update_entry", id=eid, patch={"title": "新"}))
        execute(self.root, "unlock", {"id": eid, "session_id": lease["session_id"]}, human=True)
        self.assertEqual(self.problem("REVISION_CONFLICT", "update_entry", id=eid, patch={}, expected_revision=0)["revision"], e["revision"])
        for patch in ({"review_state": "reviewed"}, {"locked_groups": ["notes"]}):
            self.problem("FORBIDDEN", "update_entry", id=eid, patch=patch)
        execute(self.root, "update", {"id": eid, "patch": {"locked_groups": ["notes"]}}, human=True)
        changed = self.call("update_entry", id=eid, patch={"notes": "受保护", "summary": "更新"})
        self.assertEqual(changed["skipped_locked_groups"], ["notes"])
        self.assertTrue(self.call("update_entry", id=eid, patch={"notes": "受保护"})["no_op"])
        pdf = self.base / "test.pdf"
        files = [dict(slot="pdf", path=str(pdf))]
        pdf.write_bytes(b"%PDF-1.4\n")
        self.call("ingest_assets", id=eid, files=files)
        pdf.write_bytes(b"%PDF-1.5\n")
        self.problem("REPLACE_PDF_REQUIRED", "ingest_assets", id=eid, files=files)
        self.call("ingest_assets", id=eid, files=files, replace_pdf=True)

    def test_inline_assets_paging_and_resources(self):
        e = self.call("create_entry", kind="paper", title="理论论文")["entry"]
        eid = e["id"]
        body = "甲乙丙丁🙂" * 2000
        summary = "<h1>摘要</h1>"
        self.call("ingest_assets", id=eid, files=[dict(slot="markdown", content=body),
                  dict(slot="summary_html", content=summary)])
        self.assertEqual(self.call("inspect")["lint"]["issues"], [])
        q = dict(entry_id=eid, slot="markdown")
        first = self.call("read_asset", **q, max_bytes=19)
        second = self.call("read_asset", **q, offset=first["next_offset"])
        self.assertTrue(body.startswith(first["text"] + second["text"]))
        self.assertEqual(first["next_offset"], len(first["text"].encode()))
        view = self.call("get", id=eid)
        self.assertEqual(Path(view["resolved_assets"]["markdown"]).read_text(encoding="utf-8"), body)
        self.assertEqual(Path(view["resolved_assets"]["summary_html_entry"]).read_text(encoding="utf-8"), summary)
        self.problem("INVALID", "ingest_assets", id=eid, files=[dict(slot="pdf", content="binary")])
        self.assertIn("error", self.invoke("ingest_assets", id=eid, files=[dict(slot="markdown", content="x", path="a.md")]))
        provenance = dict.fromkeys(("page", "figure_or_table", "section", "dataset", "setting"), "1")
        table = 'key,value\n' + ''.join(f'{i},"中文,数据\n第二行"\n' for i in range(240))
        table_spec = dict(slot="data_table", id="table1", source_kind="paper_reported", provenance=provenance)
        self.call("ingest_assets", id=eid, files=[{**table_spec, "content": table, "format": "csv"}])
        old_rev = self.call("get", id=eid)["entry"]["revision"]
        self.problem("INVALID", "ingest_assets", id=eid, files=[dict(slot="markdown", content="rollback"),
                     {**table_spec, "format": "json", "content": "broken"}])
        self.assertEqual(self.call("get", id=eid)["entry"]["revision"], old_rev)
        self.assertEqual(Path(view["resolved_assets"]["markdown"]).read_text(encoding="utf-8"), body)
        table_args = dict(entry_id=eid, slot="data_table", asset_id="table1")
        next_offset = 0
        collected = []
        while next_offset is not None:
            page = self.call("read_asset", **table_args, offset=next_offset, max_rows=27, max_bytes=1024)
            self.assertEqual(page["columns"], ["key", "value"])
            collected.extend(page["rows"])
            next_offset = page["next_offset"]
        self.assertEqual(collected, [[str(i), "中文,数据\n第二行"] for i in range(240)])
        by_id = self.call("read_asset", entry_id=eid, asset_id="table1", max_rows=1)
        self.assertEqual(by_id["rows"], collected[:1])
        small = self.call("read_asset", **table_args, max_bytes=25)
        self.assertEqual(small["oversized_row"], 0)
        self.assertEqual(self.call("read_asset", **table_args, mode="text", max_bytes=8)["text"], "key,valu")
        self.assertIn("resources", self.hello["capabilities"])
        rows = self.rpc.request("resources/list")["result"]["resources"]
        self.assertEqual(len(rows), 3)
        text_uri = next(r["uri"] for r in rows if r["uri"].endswith("reading.md"))
        first_resource = self.rpc.request("resources/read", uri=text_uri)["result"]
        self.assertTrue(first_resource["_meta"]["truncated"])
        second_resource = self.rpc.request("resources/read", uri=first_resource["_meta"]["nextUri"])["result"]
        self.assertTrue(body.startswith(first_resource["contents"][0]["text"] + second_resource["contents"][0]["text"]))
        uri = next(r["uri"] for r in rows if "/tables/" in r["uri"])
        res = self.rpc.request("resources/read", uri=uri)["result"]
        self.assertEqual(json.loads(res["contents"][0]["text"])["rows"], collected[:100])
        for bad in (uri.replace("tables/table1", "../manifest.json"), uri + "%2f..", uri + "?offset=-5"):
            self.assertIn("error", self.rpc.request("resources/read", uri=bad))
        other = self.base / "第二项目"
        other.mkdir()
        (other / "AT.json").write_text(json.dumps(self.config))
        self.rpc.roots.append({"uri": other.as_uri()})
        other_e = self.call("create_entry", working_dir=str(other), kind="paper", title="不同项目")["entry"]
        self.assertEqual(other_e["id"], eid)
        self.call("ingest_assets", working_dir=str(other), id=eid, files=[dict(slot="markdown", content="第二份")])
        rows = self.rpc.request("resources/list")["result"]["resources"]
        other_uri = next(r["uri"] for r in rows if r["uri"].endswith("reading.md") and r["uri"] != text_uri)
        self.assertEqual(self.rpc.request("resources/read", uri=other_uri)["result"]["contents"][0]["text"], "第二份")
        self.rpc.roots = [{"uri": other.as_uri()}]
        self.assertIn("error", self.rpc.request("resources/read", uri=text_uri))

    def test_query_filters_and_cursor(self):
        for i in range(105):
            execute(self.root, "add-idea", {"one_liner": f"测试 {i % 5}", "patch": {"tags": ["实验"],
                    "stage": "prototyping", "evaluation": {"priority": "P1" if i % 2 else "P2"}}})
        self.call("create_entry", kind="paper", title="另一个条目", patch={"reading_status": "skimmed"})
        q = dict(stage="prototyping", review_state="draft", tag="实验", priority="P1", sort="title", order="desc", limit=7)
        result = self.call("query", **q)
        self.assertEqual(result["total"], 52)
        rows = list(result["entries"])
        cursor = result["next_cursor"]
        self.problem("REVISION_CONFLICT", "query", **{**q, "tag": "其他"}, cursor=cursor)
        while cursor:
            page = self.call("query", **q, cursor=cursor)
            rows.extend(page["entries"])
            cursor = page["next_cursor"]
        self.assertEqual(len({r["id"] for r in rows}), len(rows))
        keys = [(r["title"], r["id"]) for r in rows]
        self.assertEqual(keys, sorted(keys, reverse=True))
        self.assertEqual(self.call("query", kind="paper", reading_status="skimmed")["returned"], 1)
        self.assertEqual(self.call("query", stage="writing")["total"], 0)

    def test_multi_host_health(self):
        from science_core.version import installed_status
        from unittest.mock import patch
        ag = Path(self.env["ANTIGRAVITY_CONFIG_HOME"]) / "skills/at-science-manager"
        codex = Path(self.env["CODEX_HOME"]) / "skills/at-science-manager"
        def copy(folder, version):
            core = folder / "scripts/science_core"
            core.mkdir(parents=True)
            (core / "version.py").write_text('SCIENCE_MANAGER_VERSION = "' + version + '"')
            (folder / ".agentteam-install.json").write_text(json.dumps({"science_manager_version": version}))
            (folder / "scripts/sm_mcp.py").touch()
        copy(ag, "1.0.0")
        with patch.dict(os.environ, self.env):
            self.assertEqual(installed_status()["active_host"], "antigravity")
            status = self.call("inspect")["lint"]["version_status"]
            self.assertIsNone(status["hosts"]["codex"]["installed"])
            self.assertTrue(status["hosts"]["antigravity"]["writable"])
            copy(codex, "0.9.0")
            self.assertFalse(installed_status()["writable"])
            self.assertTrue(installed_status(ag)["writable"])
            self.assertFalse(self.call("inspect")["lint"]["version_status"]["hosts"]["codex"]["writable"])
            web_env = dict(self.env, LOCALAPPDATA=str(self.base / "local"))
            with subprocess.Popen([sys.executable, "-B", str(REPO / "science-manager/serve.py"), "--no-browser",
                                   "--port", "0", "--project", str(self.root), "--skill-dir", str(ag)], env=web_env,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as web:
                try:
                    url = web.stdout.readline().decode().strip().rstrip("/")
                    with urlopen(url + "/api/version-status", timeout=5) as response:
                        status = json.load(response)
                    self.assertEqual(status["active_host"], "antigravity")
                    self.assertTrue(status["writable"])
                    self.assertFalse(status["hosts"]["codex"]["writable"])
                finally:
                    web.terminate()

    @unittest.skipUnless(shutil.which("codex"), "requires Codex app-server")
    def test_real_codex_tool_call(self):
        home = self.base / "codex"
        home.mkdir()
        env = dict(os.environ, CODEX_HOME=str(home))
        subprocess.run([sys.executable, "-B", str(REPO / "install.py"), "--host", "codex"],
                       cwd=self.root, env=env, check=True, capture_output=True)
        host = Rpc(["codex", "app-server", "--stdio"], self.root, env)
        self.addCleanup(host.close)
        host.request("initialize", clientInfo=dict(name="science_test", version="1"), capabilities=dict(experimentalApi=True))
        host.send(method="initialized")
        catalog = host.request("skills/list", cwds=[str(self.root)], forceReload=True)["result"]["data"][0]
        for name in ("at-read-paper", "at-science-manager"):
            self.assertTrue(any(s["name"] == name and Path(s["path"]).is_relative_to(home) for s in catalog["skills"]))
        thread = host.request("thread/start", cwd=str(self.root), ephemeral=True)
        tid = thread["result"]["thread"]["id"]

        def call(name, **args):
            frame = host.request("mcpServer/tool/call", server="agent-team-science", threadId=tid, tool="science_" + name,
                                 arguments={"working_dir": str(self.role), **args})
            self.assertIn("result", frame, frame)
            self.assertFalse(frame["result"].get("isError"), frame)
            return json.loads(frame["result"]["content"][0]["text"])

        self.assertFalse(call("query")["initialized"])
        paper = call("create_entry", kind="paper", title="论文")["entry"]["id"]
        idea = call("create_entry", kind="idea", one_liner="思路")["entry"]["id"]
        pdf = self.base / "外部.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        call("ingest_assets", id=paper, files=[dict(slot="pdf", path=str(pdf))])
        call("link_entries", source_id=paper, target_id=idea, relation_types=["extends"], relevance_score=80,
             novelty_risk="low", novelty_risk_reason="测试", differentiation="差异",
             overlaps=dict.fromkeys(("problem", "method", "contribution"), "部分"))
        self.assertTrue(call("recycle_entry", id=paper, action="preview_delete")["detached_relations"])
        deleted = call("recycle_entry", id=paper, action="soft_delete")
        call("recycle_entry", action="restore", trash_id=deleted["trash_id"])

    def test_acceptance_regressions_p0_to_p2(self):
        from science_core.version import installed_status
        from unittest.mock import patch

        # F-02: initialize with capabilities: null must succeed.
        rpc_null = Rpc([sys.executable, "-B", str(SCRIPT)], self.root, self.env)
        try:
            init = rpc_null.request("initialize", protocolVersion="2025-11-25", capabilities=None)
            self.assertIn("result", init, init)
            self.assertEqual(init["result"]["serverInfo"]["name"], "agent-team-science")
        finally:
            rpc_null.close()

        # F-04: tilde (~) path expansion must work before joining with working_dir.
        tilde_pdf = self.base / "tilde_paper.pdf"
        tilde_pdf.write_bytes(b"%PDF-1.4\ntilde")
        tilde_env = dict(self.env, HOME=str(self.base), USERPROFILE=str(self.base))
        rpc_tilde = Rpc([sys.executable, "-B", str(SCRIPT)], self.root, tilde_env)
        try:
            rpc_tilde.request("initialize", protocolVersion="2025-11-25", capabilities={})
            rpc_tilde.send(method="notifications/initialized")
            created = rpc_tilde.request("tools/call", name="science_create_entry", arguments={
                "working_dir": str(self.role), "kind": "paper", "pdf": "~/tilde_paper.pdf", "title": "TildePaper"
            })["result"]
            self.assertFalse(created.get("isError"), created)
            eid = created["structuredContent"]["entry"]["id"]
        finally:
            rpc_tilde.close()

        # F-03: Windows 8.3 short paths must be accepted while real symlinks/junctions stay rejected.
        long_dir = self.base / "VeryLongFolderName 12345"
        long_dir.mkdir()
        long_pdf = long_dir / "LongDocumentName.pdf"
        long_pdf.write_bytes(b"%PDF-1.4\nshort")
        if os.name == "nt":
            import ctypes
            buf = ctypes.create_unicode_buffer(512)
            if ctypes.windll.kernel32.GetShortPathNameW(str(long_pdf), buf, 512) and buf.value != str(long_pdf):
                short_res = self.call("create_entry", kind="paper", pdf=buf.value, title="ShortPathPaper")
                self.assertTrue(short_res["entry"]["docs"]["pdf"]["rel_path"].endswith("paper.pdf"))
        link_dir = self.base / "linked_dir"
        created_link = False
        try:
            os.symlink(long_dir, link_dir, target_is_directory=True)
            created_link = True
        except OSError:
            if os.name == "nt":
                cp = subprocess.run(["cmd", "/c", "mklink", "/J", str(link_dir), str(long_dir)],
                                    capture_output=True)
                created_link = cp.returncode == 0
        if created_link:
            self.problem("INVALID", "create_entry", kind="paper", pdf=str(link_dir / "LongDocumentName.pdf"))

        # F-06: empty / whitespace inline content must be rejected by both MCP schema and engine.
        for empty_text in ("", "   "):
            self.assertEqual(
                self.invoke("ingest_assets", id=eid, files=[{"slot": "markdown", "content": empty_text}])["error"]["code"],
                -32602,
            )
            with self.assertRaises(ValueError):
                execute(self.root, "ingest", {"id": eid, "files": [{"slot": "summary_html", "content": empty_text}]})

        # F-11: science_read_asset missing asset_id for data_table returns INVALID with hint, not NOT_FOUND.
        prov = dict.fromkeys(("page", "figure_or_table", "section", "dataset", "setting"), "1")
        self.call("ingest_assets", id=eid, files=[
            {"slot": "markdown", "content": "# 笔记"},
            {"slot": "data_table", "id": "tbl1", "format": "csv", "content": "k,v\n1,2\n",
             "source_kind": "paper_reported", "provenance": prov},
        ])
        err_missing = self.problem("INVALID", "read_asset", entry_id=eid, slot="data_table")
        self.assertIn("tbl1", err_missing["error"])
        self.problem("INVALID", "read_asset", entry_id=eid, slot="markdown", asset_id="extra")

        # F-12: preview_delete succeeds during active web edit lease and reports active_lease_remaining.
        lease = execute(self.root, "lock", {"id": eid}, human=True)
        try:
            preview = self.call("recycle_entry", id=eid, action="preview_delete")
            self.assertEqual(preview["entry_id"], eid)
            self.assertIn("active_lease_remaining", preview)
            self.problem("ENTRY_LOCKED", "recycle_entry", id=eid, action="soft_delete")
        finally:
            execute(self.root, "unlock", {"id": eid, "session_id": lease["session_id"]}, human=True)

        # F-07: resources/list isolates a corrupt project so healthy projects still list.
        corrupt = self.base / "损坏项目"
        corrupt.mkdir()
        (corrupt / "AT.json").write_text(json.dumps(self.config), encoding="utf-8")
        bad_dir = corrupt / "public/science/entries/papers"
        bad_dir.mkdir(parents=True)
        (bad_dir / "P-2026-0001.json").write_text("{broken", encoding="utf-8")
        self.rpc.roots = [{"uri": self.root.as_uri()}, {"uri": corrupt.as_uri()}]
        res_list = self.rpc.request("resources/list")["result"]
        self.assertTrue(any(r["uri"].endswith("/reading.md") for r in res_list["resources"]))
        self.assertTrue(res_list.get("_meta", {}).get("warnings"))

        # F-08 & F-09: custom --dest stale copy reported in science_inspect, and symmetric dual-host writable gate.
        custom_dest = self.base / "custom_skills"
        clean_env = {k: v for k, v in os.environ.items() if not k.startswith(("CODEX_", "ANTIGRAVITY_", "DSH_"))}
        clean_env.update(CODEX_HOME=str(self.base / "sym_codex"), ANTIGRAVITY_CONFIG_HOME=str(self.base / "sym_ag"))
        subprocess.run([sys.executable, "-B", str(REPO / "install.py"), "--host", "other", "--dest", str(custom_dest)],
                       env=clean_env, check=True, capture_output=True)
        manifest = custom_dest / "at-science-manager/.agentteam-install.json"
        mdata = json.loads(manifest.read_text(encoding="utf-8"))
        mdata["science_manager_version"] = "0.9.0"
        manifest.write_text(json.dumps(mdata), encoding="utf-8")
        rpc_custom = Rpc([sys.executable, "-B", str(custom_dest / "at-science-manager/scripts/sm_mcp.py")], self.root, clean_env)
        try:
            rpc_custom.request("initialize", protocolVersion="2025-11-25", capabilities={})
            rpc_custom.send(method="notifications/initialized")
            insp = rpc_custom.request("tools/call", name="science_inspect",
                                      arguments={"working_dir": str(self.role)})["result"]["structuredContent"]
            self.assertFalse(insp["lint"]["version_status"]["writable"])
            self.assertTrue(insp["lint"]["issues"])
        finally:
            rpc_custom.close()

        # F-09 symmetry: codex=1.0.0 + antigravity=0.9.0 must also make installed_status(None)["writable"] False.
        for folder, ver_str in ((self.base / "sym_codex/skills/at-science-manager", "1.0.0"),
                                (self.base / "sym_ag/skills/at-science-manager", "0.9.0")):
            (folder / "scripts/science_core").mkdir(parents=True)
            (folder / "SKILL.md").write_text("---\nname: at-science-manager\n---\n", encoding="utf-8")
            (folder / "scripts/science_core/version.py").write_text(f'SCIENCE_MANAGER_VERSION = "{ver_str}"\n', encoding="utf-8")
            (folder / ".agentteam-install.json").write_text(json.dumps({"files": {"SKILL.md": "x"}, "science_manager_version": ver_str}), encoding="utf-8")
            (folder / "scripts/sm_mcp.py").touch()
        with patch.dict(os.environ, clean_env):
            sym = installed_status(None)
            self.assertFalse(sym["writable"])
            self.assertEqual(sym["active_host"], "antigravity")
            self.assertTrue(installed_status(self.base / "sym_codex/skills/at-science-manager")["writable"])
