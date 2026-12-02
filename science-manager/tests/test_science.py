import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import serve
from science_core import engine
from science_core.version import SCIENCE_MANAGER_VERSION
from science_core.schema import Problem
from science_core.store import directory, history_path


class Science(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root = self.tmp / "科研 项目"
        self.root.mkdir()
        self.config = dict(
            format="agent-team/v3",
            name="项目",
            current_version="v1.0",
            id="test-01",
            team_repo="public/team",
            members=[],
        )
        (self.root / "AT.json").write_text(json.dumps(self.config), encoding="utf-8")
        self.pdf = self.tmp / "研究.pdf"
        self.pdf.write_bytes(b"%PDF-1.4\nfixture")
        self.base = directory(self.root)

    def call(self, op, **q):
        return engine.execute(self.root, op, q)

    def web(self, op, **q):
        return engine.execute(self.root, op, q, human=True)

    def cli(self, op, **q):
        p = subprocess.run(
            [
                sys.executable,
                "-B",
                str(ROOT / "skills/at-science-manager/scripts/sm.py"),
                op,
                "--root",
                str(self.root),
                "--input",
                "-",
            ],
            input=json.dumps(q).encode(),
            capture_output=True,
        )
        return p.returncode, json.loads(p.stdout)

    def test_minimal_concurrent_projects(self):
        self.assertEqual(self.call("list"), [])
        self.assertFalse(self.base.exists())
        with ThreadPoolExecutor(4) as pool:
            result = list(
                pool.map(lambda _: self.cli("add-paper", pdf=str(self.pdf), idempotency_key="pdf"), range(4))
            )
        self.assertTrue(all(code == 0 for code, row in result), result)
        self.assertEqual(len({v["result"]["entry"]["id"] for _, v in result}), 1)
        for fields, title in [
            ({"url": "https://example.org/text/paper"}, "paper"),
            ({"title": "Title"}, "Title"),
        ]:
            e = self.call("add-paper", **fields)["entry"]
            self.assertEqual(e["title"], title)
            self.assertEqual(e["title_inferred"], "title" not in fields)
        self.assertEqual(self.call("add-idea", one_liner="试一试")["entry"]["stage"], "spark")
        self.config["team_repo"] = "public/science"
        elsewhere = self.tmp / "第二项目"
        elsewhere.mkdir()
        (elsewhere / "AT.json").write_text(json.dumps(self.config))
        self.assertEqual(engine.execute(elsewhere, "list", {}), [])
        self.assertEqual(Path(engine.execute(elsewhere, "init", {})["directory"]).name, "at-science")

    def test_locked_materials_and_pdf_replacement(self):
        md = self.tmp / "reading.md"
        md.write_text("见第 1 页", encoding="utf-8")
        bundle = self.tmp / "summary"
        bundle.mkdir()
        (bundle / "index.html").write_text("<p>Summary</p>")
        files = [{"slot": "markdown", "path": str(md)}, {"slot": "summary_html", "path": str(bundle)}]
        e = self.call("add-paper", pdf=str(self.pdf), files=files)["entry"]
        eid = e["id"]
        self.call(
            "ingest",
            id=eid,
            patch={"data_table_status": "none_applicable", "no_table_reason": "纯理论"},
            complete_reading=True,
        )
        self.web("update", id=eid, patch={"locked_groups": ["bibliographic", "notes", "doc_markdown"]})
        reply = self.call(
            "update",
            id=eid,
            patch={"bibliographic": {"venue": "X"}, "summary": "新摘要", "notes": "bad"},
            files=files[:1],
        )
        self.assertEqual(set(reply["skipped_locked_groups"]), {"bibliographic", "notes", "doc_markdown"})
        self.assertEqual(reply["entry"]["notes"], "")
        self.assertEqual(reply["entry"]["summary"], "新摘要")
        self.assertEqual(
            read_history(self.base, eid)[-1]["skipped_locked_groups"], reply["skipped_locked_groups"]
        )
        self.pdf.write_bytes(b"%PDF-1.7\nnew")
        q = {"id": eid, "files": [{"slot": "pdf", "path": str(self.pdf), "keep_previous": True}]}
        with self.assertRaisesRegex(Problem, "确认"):
            self.call("ingest", **q)
        e = self.call("ingest", **q, replace_pdf=True)["entry"]
        self.assertEqual(e["reading_status"], "needs_review")
        self.assertTrue(all(e["docs"][k]["stale_by_pdf_update"] for k in ("markdown", "summary_html")))
        self.assertEqual(len(list((self.base / "assets" / eid / "pdf-prev").glob("*.pdf"))), 1)
        idea = self.call("add-idea", one_liner="draft", pdf=str(self.pdf))["entry"]
        self.assertIn("pdf", idea["docs"])
        self.assertFalse(list(self.base.rglob("*.csv")))

    def test_graph_runs_trash(self):
        p = self.call("add-paper", pdf=str(self.pdf), patch={"workspace": {"dir": str(self.tmp)}})["entry"]
        i = self.call("add-idea", one_liner="local attention")["entry"]
        link = dict(
            source_id=i["id"],
            target_id=p["id"],
            relation_types=["baseline", "competing"],
            relevance_score=92,
            novelty_risk="low",
            novelty_risk_reason="不同贡献",
            overlaps=dict(problem="相似", method="部分", contribution="无"),
            differentiation="局部窗口",
        )
        rel = self.call("link", **link)["relations"][0]
        self.call("update", id=i["id"], patch={"summary": "new"})
        self.assertFalse(self.web("snapshot")["graph"]["relations"][0]["needs_review"])
        self.call("mark-review", id=rel["id"], reason="核对原文")
        for rid, status in [("r1", "failed"), ("r2", "succeeded")]:
            e = self.call(
                "add-run",
                id=p["id"],
                run=dict(
                    run_id=rid,
                    status=status,
                    git_commit="abcdef0",
                    params="k=8",
                    dataset="sample",
                    conclusion="完成",
                ),
            )["entry"]
        table = self.tmp / "result.csv"
        table.write_text("x,y\n1,2")
        e = self.call(
            "ingest",
            id=p["id"],
            files=[dict(slot="data_table", id="out", path=str(table), source_kind="local_run", run_id="r2")],
        )["entry"]
        self.assertEqual(e["runs"][-1]["result_table_ids"], ["out"])
        self.assertEqual([r["status"] for r in e["runs"]], ["failed", "succeeded"])
        self.assertEqual(e["reading_status"], "unread")
        preview = self.call("delete", id=p["id"], dry_run=True)
        self.assertEqual(preview["external_paths_untouched"], [str(self.tmp)])
        self.assertEqual(len(preview["managed_assets_moved"]), 2)
        tid = self.call("delete", id=p["id"])["trash_id"]
        self.assertTrue(self.pdf.exists())
        self.assertFalse(self.web("snapshot")["graph"]["relations"])
        self.call("restore", trash_id=tid)
        with self.assertRaisesRegex(Problem, "已更新"):
            self.call("update", id=e["id"], expected_revision=e["revision"], patch={"notes": "旧页面"})
        self.assertTrue(self.web("snapshot")["graph"]["relations"][0]["needs_review"])
        tid = self.call("delete", id=i["id"])["trash_id"]
        self.assertNotEqual(
            subprocess.run(
                [sys.executable, "-B", str(ROOT / "skills/at-science-manager/scripts/sm.py"), "purge"],
                capture_output=True,
            ).returncode,
            0,
        )
        with self.assertRaises(Problem):
            self.web("purge", trash_id=tid, confirm="wrong")
        self.web("purge", trash_id=tid, confirm=tid)

    def test_interrupted_commit_and_retry(self):
        with self.assertRaises(FileNotFoundError):
            self.call("add-paper", pdf=str(self.tmp / "missing.pdf"))
        self.assertFalse((self.base / "manifest.json").exists())
        self.assertFalse((self.base / "relations.json").exists())
        self.call("init")
        q = {"title": "Transactional", "idempotency_key": "repeat", "pdf": str(self.pdf)}
        original = Path.replace

        def fail(path, dest):
            if str(dest).endswith(".history.jsonl"):
                raise OSError("test failure")
            return original(path, dest)

        with patch.object(Path, "replace", fail), self.assertRaises(OSError):
            self.call("add-paper", **q)
        self.assertEqual(self.call("list"), [])
        self.assertFalse(list((self.base / ".staging").iterdir()))
        # Kill a real writer immediately after publishing the entry, before its history.
        script = """
import os, sys, json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import serve
real=Path.replace
def crash(self,dest):
    result=real(self,dest)
    if str(dest).endswith(".json") and Path(dest).parent.name=="papers": os._exit(71)
    return result
Path.replace=crash
serve.engine.execute(Path(sys.argv[2]),"add-paper",json.loads(sys.argv[3]))
"""
        p = subprocess.run([sys.executable, "-B", "-c", script, str(HERE), str(self.root), json.dumps(q)])
        self.assertEqual(p.returncode, 71)
        self.assertEqual(self.call("list"), [])
        a = self.call("add-paper", **q)
        self.assertEqual(self.call("add-paper", **q)["entry"], a["entry"])

    def test_lease(self):
        eid = self.call("add-idea", one_liner="x")["entry"]["id"]
        lease = self.web("lock", id=eid)
        self.assertNotIn("session_id", str(self.web("snapshot")["locks"]))
        self.web("heartbeat", id=eid, session_id=lease["session_id"])
        status, result = self.cli("update", id=eid, patch={"notes": "agent"})
        self.assertEqual((status, result["code"]), (1, "ENTRY_LOCKED"))
        with patch("science_core.locks.time.time", return_value=time.time() + 100):
            self.call("update", id=eid, patch={"notes": "agent"})
            with self.assertRaisesRegex(Problem, "已更新"):
                self.web(
                    "update",
                    id=eid,
                    session_id=lease["session_id"],
                    expected_revision=lease["revision"],
                    patch={"notes": "web"},
                )
        self.web("force-unlock", id=eid)

    @unittest.skipUnless(os.name == "nt", "Windows launch approvals")
    def test_local_launch_approval(self):
        eid = self.call("add-idea", one_liner="启动测试")["entry"]["id"]
        batch = self.tmp / "验证.cmd"
        batch.write_bytes(b"@echo off\r\necho ok>batch.done\r\n")
        script = self.tmp / "test.py"
        script.write_text("from pathlib import Path\nPath('python.done').write_text('ok')\n")
        shortcut = self.tmp / "入口.lnk"
        env = dict(
            os.environ,
            SCIENCE_TEST_LINK=str(shortcut),
            SCIENCE_TEST_PY=sys.executable,
            SCIENCE_TEST_CWD=str(self.tmp),
        )
        subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:SCIENCE_TEST_LINK);"
                "$s.TargetPath=$env:SCIENCE_TEST_PY;$s.Arguments='test.py';$s.WorkingDirectory=$env:SCIENCE_TEST_CWD;$s.Save()",
            ],
            check=True,
            env=env,
            capture_output=True,
        )
        with patch.dict(os.environ, LOCALAPPDATA=str(self.tmp / "local")):
            for kind, target, marker in [("cmd", batch, "batch.done"), ("lnk", shortcut, "python.done")]:
                row = dict(
                    id=kind, label=kind, kind=kind, target_path=str(target), cwd=str(self.tmp), args=[]
                )
                self.call("register-launch", id=eid, candidate=row)
                q = dict(id=eid, candidate_id=kind)
                info = self.web("inspect", **q)
                self.assertFalse(info["approved"])
                if kind == "lnk":
                    self.assertEqual(Path(info["resolved_target"]), Path(sys.executable))
                    self.assertEqual(info["args"], ["test.py"])
                with self.assertRaisesRegex(Problem, "授权"):
                    self.web("run", **q)
                self.web("approve", **q, fingerprint=info["fingerprint"])
                self.web("run", **q)
                for _ in range(100):
                    if (self.tmp / marker).is_file():
                        break
                    time.sleep(0.03)
                self.assertTrue((self.tmp / marker).is_file())
                edited = batch if kind == "cmd" else script
                with edited.open("ab") as out:
                    out.write(b" ")
                with self.assertRaisesRegex(Problem, "授权"):
                    self.web("run", **q)
                row["args"] = ["changed"]
                self.call("register-launch", id=eid, candidate=row)
                self.assertFalse(self.web("inspect", **q)["approved"])
            self.assertFalse(list(self.root.rglob("launch-approvals.json")))

    def test_http_contract(self):
        srv = serve.ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
        srv.registry = serve.Registry(self.root, application="AgentTeamScience")
        srv.skill_dir = self.tmp / "installed"
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        origin = f"http://127.0.0.1:{srv.server_port}"
        pid = srv.registry.state()["active"]
        base = origin + "/api/projects/" + pid
        headers = {"Origin": origin, "X-Science-Request": "1"}

        def post(headers):
            return urlopen(
                Request(base + "/entries", data=b'{"kind":"idea","one_liner":"test"}', headers=headers)
            )

        with self.assertRaises(HTTPError) as err:
            post({})
        self.assertEqual(err.exception.code, 403)
        err.exception.close()
        with post(headers) as resp:
            self.assertEqual(resp.status, 200)
        entry_id = json.loads(urlopen(base + "/snapshot").read())["entries"][0]["id"]
        bat = self.tmp / "ok.bat"
        bat.write_text("@echo off\r\necho ok\r\n", encoding="utf-8")
        self.web(
            "register-launch",
            id=entry_id,
            candidate={"id": "c1", "label": "c1", "kind": "bat", "target_path": str(bat), "cwd": str(self.tmp), "args": []},
        )
        with urlopen(origin + "/app.js") as resp:
            self.assertIn("charset=utf-8", resp.headers["Content-Type"].lower())
        with urlopen(base + "/snapshot") as resp:
            tag = resp.headers["ETag"]
        with self.assertRaises(HTTPError) as err:
            urlopen(Request(base + "/snapshot", headers={"If-None-Match": tag}))
        self.assertEqual(err.exception.code, 304)
        err.exception.close()
        src = srv.skill_dir / "scripts/science_core/version.py"
        src.parent.mkdir(parents=True)
        src.write_text("SCIENCE_MANAGER_VERSION = " + repr(SCIENCE_MANAGER_VERSION))
        manifest = srv.skill_dir / ".agentteam-install.json"
        manifest.write_text('{"science_manager_version":"0.9.0"}')
        with self.assertRaises(HTTPError) as err:
            post(headers)
        self.assertEqual((err.exception.code, json.load(err.exception)["code"]), (409, "VERSION_MISMATCH"))
        err.exception.close()
        # Read-only mode must still allow project selection, launch inspection and unlock.
        for ro_path, ro_body in [
            (base + "/select", b"{}"),
            (base + f"/entries/{entry_id}/launch/inspect", b'{"candidate_id":"c1"}'),
            (base + f"/entries/{entry_id}/unlock", b"{}"),
        ]:
            with urlopen(Request(ro_path, data=ro_body, headers=headers)) as resp:
                self.assertEqual(resp.status, 200)
        manifest.write_text(json.dumps({"science_manager_version": SCIENCE_MANAGER_VERSION}))
        with post(headers) as resp:
            self.assertEqual(resp.status, 200)
        # Verify installed copy also detects source_root version drift.
        fake_src = self.tmp / "fake_repo/skills/at-science-manager/scripts/science_core"
        fake_src.mkdir(parents=True)
        (fake_src / "version.py").write_text('SCIENCE_MANAGER_VERSION = "2.0.0"')
        manifest.write_text(
            json.dumps({"science_manager_version": SCIENCE_MANAGER_VERSION, "source_root": str(self.tmp / "fake_repo")})
        )
        from science_core.version import installed_status

        self.assertFalse(installed_status(srv.skill_dir)["writable"])

    def test_clear_metrics_noop_lock_and_relation_validation(self):
        p = self.call("add-paper", title="Clear Metrics")["entry"]
        p = self.web(
            "update",
            id=p["id"],
            expected_revision=p["revision"],
            patch={
                "metrics": {
                    "citations": {"count": 12, "source": "SS", "collected_at": "2026-12-01"},
                    "github_stars": {"count": 34, "source": "GH", "collected_at": "2026-12-01"},
                }
            },
        )["entry"]
        p = self.web(
            "update",
            id=p["id"],
            expected_revision=p["revision"],
            patch={"metrics": {"github_stars": None}},
        )["entry"]
        self.assertNotIn("github_stars", p["metrics"])
        self.assertIn("citations", p["metrics"])
        p = self.web(
            "update",
            id=p["id"],
            expected_revision=p["revision"],
            patch={"metrics": {}},
            replace_fields=["metrics"],
        )["entry"]
        self.assertEqual(p["metrics"], {})
        p = self.web(
            "update",
            id=p["id"],
            expected_revision=p["revision"],
            patch={"locked_groups": ["notes", "metrics"], "notes": "keep"},
        )["entry"]
        rev = p["revision"]
        noop = self.call(
            "update",
            id=p["id"],
            expected_revision=rev,
            patch={"notes": "overwrite", "metrics": {"citations": {"count": 1, "source": "X", "collected_at": "2026-12-01"}}},
            replace_fields=["metrics"],
        )
        self.assertTrue(noop.get("no_op"))
        self.assertEqual(noop["entry"]["revision"], rev)
        self.assertEqual(set(noop["skipped_locked_groups"]), {"notes", "metrics"})
        i = self.call("add-idea", one_liner="check rel")["entry"]
        with self.assertRaisesRegex(Problem, "关系标签仅支持"):
            self.call(
                "link",
                source_id=i["id"],
                target_id=p["id"],
                relation_types=["invalid_tag"],
                relevance_score=50,
                novelty_risk="low",
                novelty_risk_reason="r",
                overlaps={"problem": "p", "method": "m", "contribution": "c"},
                differentiation="d",
            )

    def test_standalone_html_lint_coverage_and_port_fallback(self):
        p = self.call("add-paper", pdf=str(self.pdf))["entry"]
        ext = self.tmp / "standalone"
        ext.mkdir()
        single = ext / "overview.html"
        single.write_text("<meta charset='utf-8'><h1>Single</h1>", encoding="utf-8")
        p = self.call("ingest", id=p["id"], files=[{"slot": "summary_html", "path": str(single)}])["entry"]
        self.assertEqual(p["docs"]["summary_html"]["entry_rel_path"], f"assets/{p['id']}/summary/index.html")
        mixed = self.tmp / "mixed"
        mixed.mkdir()
        (mixed / "index.html").write_text("<meta charset='utf-8'><h1>Mixed</h1>", encoding="utf-8")
        (mixed / "unrelated.txt").write_text("ignore", encoding="utf-8")
        p = self.call(
            "ingest",
            id=p["id"],
            files=[{"slot": "summary_html", "path": str(mixed / "index.html")}],
            patch={"workspace": {"dir": str(self.tmp / "missing_repo")}},
        )["entry"]
        i = self.call(
            "add-idea",
            one_liner="linked idea",
            patch={"team_links": {"task_ids": ["AT-00000000000000000000000000000000"]}},
        )["entry"]
        (self.base / p["docs"]["summary_html"]["entry_rel_path"]).write_text("<h1>tampered</h1>", encoding="utf-8")
        orphan = self.base / "assets" / p["id"] / "orphan.bin"
        orphan.write_bytes(b"orphan")
        rel_path = self.base / "relations.json"
        rel_data = json.loads(rel_path.read_text(encoding="utf-8"))
        rel_data["relations"].append(
            {
                "id": "REL-bad",
                "source_id": i["id"],
                "target_id": "P-2099-9999",
                "relation_types": ["baseline"],
                "relevance_score": 10,
                "novelty_risk": "none",
                "novelty_risk_reason": "r",
                "overlaps": {"problem": "", "method": "", "contribution": ""},
                "differentiation": "d",
                "assessed_by": "test",
                "assessed_at": "2026-12-01T00:00:00Z",
                "needs_review": False,
                "needs_review_reason": None,
            }
        )
        rel_path.write_text(json.dumps(rel_data), encoding="utf-8")
        issues = "\n".join(self.call("lint")["issues"])
        for expected in ("精读 HTML 正本已编辑", "代码目录不存在", "关联需求不存在", "引用了不存在的条目", "孤儿托管文件"):
            self.assertIn(expected, issues)
        # Verify port fallback when --strict-port is omitted vs strict failure when passed.
        import socket

        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        busy = sock.getsockname()[1]
        self.addCleanup(sock.close)
        strict = subprocess.run(
            [sys.executable, "-B", str(HERE / "serve.py"), "--port", str(busy), "--strict-port", "--no-browser"],
            capture_output=True,
            timeout=10,
        )
        self.assertNotEqual(strict.returncode, 0)
        fallback = subprocess.Popen(
            [sys.executable, "-B", str(HERE / "serve.py"), "--port", str(busy), "--no-browser"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        try:
            url = fallback.stdout.readline().decode().strip()
            self.assertTrue(url.startswith("http://127.0.0.1:"))
            self.assertNotEqual(int(url.rstrip("/").rsplit(":", 1)[1]), busy)
        finally:
            fallback.terminate()
            fallback.wait(timeout=10)
            fallback.stdout.close()

    @unittest.skipUnless(os.name == "nt", "Windows launch paths and ps1")
    def test_launch_parens_path_ps1_and_inspect_during_lease(self):
        eid = self.call("add-idea", one_liner="括号与ps1启动")["entry"]["id"]
        d = self.tmp / "exp(v1)"
        d.mkdir()
        bat = d / "run.bat"
        bat.write_bytes(b"@echo off\r\necho ok>bat.done\r\n")
        ps1 = d / "run.ps1"
        ps1.write_text("Set-Content -Path 'ps1.done' -Value 'ok'\n", encoding="utf-8")
        with patch.dict(os.environ, LOCALAPPDATA=str(self.tmp / "local2")):
            for cid, kind, path, marker in [("b1", "bat", bat, "bat.done"), ("p1", "ps1", ps1, "ps1.done")]:
                self.call(
                    "register-launch",
                    id=eid,
                    candidate={"id": cid, "label": cid, "kind": kind, "target_path": str(path), "cwd": str(d), "args": []},
                )
            lease = self.web("lock", id=eid)
            # Inspect must work even while entry has an active edit lease.
            info_b = self.web("inspect", id=eid, candidate_id="b1")
            self.assertFalse(info_b["approved"])
            self.web("unlock", id=eid, session_id=lease["session_id"])
            for cid, marker in [("b1", "bat.done"), ("p1", "ps1.done")]:
                info = self.web("inspect", id=eid, candidate_id=cid)
                self.web("approve", id=eid, candidate_id=cid, fingerprint=info["fingerprint"])
                res = self.web("run", id=eid, candidate_id=cid)
                for _ in range(100):
                    if (d / marker).is_file():
                        break
                    time.sleep(0.05)
                self.assertTrue((d / marker).is_file(), res)
                self.assertTrue(Path(res["log_path"]).is_file())


def read_history(base, eid):
    return [json.loads(line) for line in (base / history_path(eid)).read_text(encoding="utf-8").splitlines()]
