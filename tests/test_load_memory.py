"""Exercise the read-only Q&A entry point against real role repositories."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys

from test_chat import Client
from test_lifecycle import ACTIVE, CLI, DONE, NEW, REVIEW, ProjectFixture


LEAD, DEV, ART = "项目负责人", "工程师", "美术"
LOADER = CLI.resolve().parents[2] / "at-load-memory/scripts/load_memory.py"


class LoadMemory(ProjectFixture):
    def load(self, *args, cwd=None, fail=False, script=LOADER):
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(script), *args],
                              cwd=cwd or self.root, env=self.env, capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(proc.returncode, int(fail), proc.stderr + proc.stdout)
        result = json.loads(proc.stdout)
        self.assertEqual(result["ok"], not fail)
        return result["error" if fail else "result"]

    def snapshot(self):
        # Include Git refs, logs and indexes, pending messages and hand-edited files.
        return {path: hashlib.sha256(path.read_bytes()).digest()
                for path in self.root.rglob("*") if path.is_file()}

    def test_installed_identity_selection_and_empty_workspace(self):
        dest = self.base / "中文 技能目录"
        installer = Path(__file__).resolve().parents[1] / "install.py"
        subprocess.run([sys.executable, "-B", str(installer), "--no-mcp", "--dest", str(dest)],
                       env=self.env, capture_output=True, check=True)
        script = dest / "at-load-memory/scripts/load_memory.py"
        self.assertIn("AT.json", self.load(script=script, fail=True))
        self.cli("init", self.init)
        self.assertIn("尚未登记", self.load(script=script, fail=True))
        self.cli("add-member", self.role(DEV))
        sole = self.load(script=script)
        self.assertEqual(sole["role"], DEV)
        self.assertEqual(sole["counts_by_version"], {"v1.0": {NEW: 0, ACTIVE: 0, REVIEW: 0}})
        self.cli("add-member", self.role(LEAD))
        self.assertEqual(self.load(script=script), {"status": "choose_role", "roles": [DEV, LEAD]})
        self.assertIn("未注册", self.load("--role", ART, script=script, fail=True))
        cwd = self.root / ("AT_" + DEV) / "workspace" / NEW
        self.assertEqual(self.load(cwd=cwd, script=script)["role"], DEV)
        self.assertIn("切换", self.load("--role", LEAD, "--task", "Dev00001", cwd=cwd, script=script, fail=True))
        self.assertIn("切换", self.load("--role", LEAD, cwd=cwd, script=script, fail=True))

    def test_scope_reassignment_archive_and_read_only_handoff(self):
        self.cli("init", self.init)
        for name in (LEAD, DEV, ART):
            self.cli("add-member", self.role(name))
        dev = self.root / ("AT_" + DEV)
        lead = self.root / ("AT_" + LEAD)

        def item(key, title, owner, reviewer, version="v1.0"):
            return {"role": owner, "reviewer": reviewer, "prefix": "Dev" if owner == DEV else "Art",
                    "title": title, "key": key, "version": version, "goal": title, "criteria": ["已核对"]}

        sent, own, assigned, other, archived = self.cli("add-tasks", {"items": [
            item("sent", "碰撞检测", DEV, LEAD), item("own", "完善输入", DEV, DEV),
            item("assigned", "碰撞演示", ART, LEAD), item("other", "独立背景", ART, "用户", "v1.1"),
            item("done", "完善输入", DEV, LEAD)]})

        def move(job, before, after, actor):
            self.cli("move", {"role": DEV, "actor": actor, "id": job["id"], "key": before,
                              "from": before, "to": after, "reason": "进度更新", "evidence": ["测试记录"]})

        for job in (sent, archived):
            move(job, NEW, ACTIVE, DEV)
            move(job, ACTIVE, REVIEW, DEV)
        memory = self.cli("memory-read", {"role": DEV})
        self.cli("memory-patch", {"role": DEV, "expected_sha256": memory["sha256"],
                                 "focus": {"current_goal": "核对输入延迟", "progress": "已送验", "next_step": "等待反馈"},
                                 "ops": [{"op": "upsert_risk", "summary": "等待复核",
                                          "ref": "task:" + archived["id"]}]})
        move(archived, REVIEW, DONE, LEAD)
        self.cli("move", {"role": ART, "actor": ART, "id": assigned["id"], "key": "begin",
                          "from": NEW, "to": ACTIVE, "reason": "准备演示"})
        self.cli("amend", {"role": ART, "actor": ART, "id": assigned["id"], "key": "change",
                           "changes": {"reviewer": DEV, "criteria": ["斜角演示"]}, "reason": "改派"})
        client = Client(self)
        message = client.tool("settle", dev, model="gpt", send=[{"task_id": sent["id"],
                              "kind": "review_request", "body": "请验收", "to": [LEAD], "idempotency_key": "sent"}])
        self.assertIn("sent", message)
        self.assertEqual(self.cli("work-context", root=lead)["inbox_summary"]["pending"], 1)
        with (dev / "Memory.md").open("ab") as stream:
            stream.write("人工补充的记录\n".encode())

        before = self.snapshot()
        team = self.load("--role", "AT_" + LEAD)
        self.assertEqual((team["role"], team["scope"]), (LEAD, "team"))
        self.assertEqual(team["counts_by_version"], {"v1.0": {NEW: 1, ACTIVE: 1, REVIEW: 1},
                                                     "v1.1": {NEW: 1, ACTIVE: 0, REVIEW: 0}})
        self.assertEqual({t["id"] for t in team["tasks"]}, {t["id"] for t in (sent, own, assigned, other)})
        self.assertEqual((team["status"], team["warnings"]), ("loaded", []))
        self.assertNotIn("人工补充", str(team))
        self.assertNotIn("请验收", str(team))
        personal = self.load(cwd=dev)
        self.assertEqual(personal["scope"], "role")
        self.assertEqual(personal["agent"]["content"], (dev / "Agent.md").read_text(encoding="utf-8"))
        self.assertIn("核对输入延迟", personal["memory"]["content"])
        self.assertIn("人工补充", personal["memory"]["manual_diff"])
        self.assertTrue(personal["memory"]["stale_hints"])
        self.assertEqual(personal["counts_by_version"], {"v1.0": {NEW: 1, ACTIVE: 0, REVIEW: 1}})
        self.assertNotIn(other["id"], str(personal))
        self.assertNotIn("inbox_summary", personal)
        self.assertIn("未找到", self.load("--task", other["id"], cwd=dev, fail=True))
        self.assertNotIn(assigned["id"], str(personal))
        self.assertIn("未找到", self.load("--task", assigned["id"], cwd=dev, fail=True))
        revised = self.load("--task", assigned["id"], cwd=lead)["task"]
        self.assertEqual((revised["reviewer"], revised["criteria"]), (DEV, ["斜角演示"]))
        self.assertEqual(self.load("--task", "完善输入", cwd=dev)["status"], "choose_task")
        self.assertEqual(self.load("--task", "Dev00003", cwd=dev)["task"]["stage"], DONE)
        self.assertEqual(before, self.snapshot())

        # Simulate an interrupted move. A normal show/list can rename this file.
        path = Path(own["path"])
        wrong = path.parent.parent / ACTIVE / path.name
        path.rename(wrong)
        before = self.snapshot()
        partial = self.load("--role", LEAD)
        self.assertEqual(partial["status"], "partial")
        self.assertIn("不符", str(partial["warnings"]))
        self.assertNotIn(own["id"], {t["id"] for t in partial["tasks"]})
        self.assertIn("不一致", self.load(cwd=dev, fail=True))
        self.assertIn("不符", self.load("--role", LEAD, "--task", own["id"], fail=True))
        self.assertEqual(before, self.snapshot())

    def test_memory_references_never_expand_personal_scope(self):
        self.cli("init", self.init)
        for name in (DEV, ART):
            self.cli("add-member", self.role(name))
        dev, art = (self.root / ("AT_" + name) for name in (DEV, ART))
        external, = self.cli("add-tasks", {"items": [
            {"role": ART, "prefix": "Art", "title": "外部材料", "goal": "提供素材",
             "key": "external", "criteria": ["齐全"], "reviewer": DEV}]})
        self.cli("memory-patch", {"role": DEV, "expected_sha256": self.cli("memory-read", {"role": DEV})["sha256"],
                                  "ops": [{"op": "upsert_risk", "summary": "等待素材",
                                           "ref": "task:" + external["id"]}]})
        # A global scan followed by filtering would fail or leak this diagnostic.
        Path(external["path"]).write_text("broken", encoding="utf-8")
        (art / "Agent.md").unlink()
        (self.root / ".at-state/agent-team.lock").unlink(missing_ok=True)
        before = self.snapshot()
        personal = self.load("--role", DEV)
        self.assertEqual((personal["status"], personal["tasks"], personal["warnings"]), ("loaded", [], []))
        self.assertIn("等待素材", personal["memory"]["content"])
        self.assertNotIn("外部材料", str(personal))
        error = self.load("--task", external["id"], cwd=dev, fail=True)
        self.assertIn("未找到", error)
        self.assertNotIn(ART, error)
        self.assertEqual(before, self.snapshot())

    def test_missing_profile_or_memory_is_not_an_empty_workspace(self):
        self.cli("init", self.init)
        self.cli("add-member", self.role(LEAD))
        lead = self.root / ("AT_" + LEAD)
        for name in ("Agent.md", "Memory.md"):
            path = lead / name
            saved = path.read_bytes()
            path.unlink()
            before = self.snapshot()
            self.assertIn(name, self.load(cwd=lead, fail=True))
            self.assertEqual(before, self.snapshot())
            path.write_bytes(saved)
