"""Exercise the actual new-project CLI with isolated role repositories."""

import concurrent.futures
import hashlib
import json

from test_lifecycle import ProjectFixture


class WorkingMemory(ProjectFixture):
    def setUp(self):
        super().setUp()
        self.config = self.cli("init", self.init)
        self.assertEqual(self.config["format"], "agent-team/v3")
        self.assertFalse((self.root / ".at-state").exists())
        self.owner = "工程师"
        self.role_arg = {"role": self.owner}
        self.person = self.cli("add-member", self.role(self.owner))
        self.repo = self.root / self.person["dir"]
        self.doc = self.repo / "Memory.md"
        self.item = {"key": "tutorial", "role": self.owner, "prefix": "Dev", "title": "输入教程",
                     "goal": "完成输入校验", "criteria": ["可复核"], "reviewer": "用户"}

    def read(self):
        return self.cli("memory-read", self.role_arg)

    def patch(self, **kwargs):
        return self.cli("memory-patch", {**self.role_arg, "expected_sha256": self.read()["sha256"], **kwargs})

    def test_bounds_conflicts_and_crash_recovery(self):
        before = self.git(self.repo, "rev-parse", "HEAD")
        self.cli("memory-sync", self.role_arg)
        self.assertEqual(before, self.git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(self.read()["content"].count("\n## "), 5)
        self.assertNotIn("decisions", self.cli("memory-read", {"view": "handoff"}, root=self.repo))
        items = [{**self.item, "key": str(i), "summary": f"长标题{i}", "title": "测" * 100 + str(i)}
                 for i in range(55)]
        self.cli("add-tasks", {"items": items})
        ref = "version:v1.0"
        self.patch(ops=[{"op": "upsert_decision", "summary": "检查目标尺寸" * 4, "ref": ref} for _ in range(12)] +
                       [{"op": "upsert_risk", "summary": "待验证轮廓", "ref": ref} for _ in range(6)])
        view = self.read()
        self.assertIn("其余", view["content"])
        self.assertEqual(view["content"].encode(), self.doc.read_bytes())
        self.assertLessEqual(view["bytes"], 6656)
        fail = {"expected_sha256": view["sha256"], **self.role_arg, "ops": [
                {"op": "upsert_decision", "summary": "多余条目", "ref": ref}]}
        self.assertIn("12", self.cli("memory-patch", fail, fail=True))
        self.assertEqual(view["sha256"], self.read()["sha256"])
        focus = {"current_goal": "图标", "progress": "已验证", "next_step": "复核小图"}
        params = {**self.role_arg, "expected_sha256": view["sha256"], "focus": focus}
        bad = {**params, "focus": {**focus, "progress": "测" * 300}}
        self.assertIn("800", self.cli("memory-patch", bad, fail=True))
        with concurrent.futures.ThreadPoolExecutor(2) as executor:
            outcomes = list(executor.map(lambda p: self.try_patch(p), [params, {**params, "focus": {**focus, "progress": "第二项"}}]))
        self.assertEqual(sorted(outcomes), [False, True])

        self.doc.write_bytes(self.doc.read_bytes() + "额外人工约定\n".encode())
        draft = self.doc.read_bytes()
        manual = self.read()
        self.assertIn("额外人工约定", manual["manual_diff"])
        self.cli("memory-sync", self.role_arg, fail=True)
        hook = self.repo / ".git/hooks/pre-commit"
        hook.write_bytes(b"#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        merge = {**self.role_arg, "expected_sha256": manual["sha256"], "merge_sha256": manual["manual_sha256"],
                 "ops": [{"op": "upsert_decision", "id": "D01", "summary": "额外人工约定", "ref": ref}]}
        self.cli("memory-patch", merge, fail=True)
        hook.unlink()
        self.cli("memory-patch", merge)
        self.assertIn("额外人工约定", self.read()["decisions"]["D01"]["summary"])
        backup = self.root / ".at-state/memory-originals" / (hashlib.sha256(draft).hexdigest() + ".md")
        self.assertEqual(backup.read_bytes(), draft)
        self.assertEqual(self.git(self.repo, "status", "--porcelain"), "")
        self.patch(ops=[{"op": "retire_decision", "id": "D01"}, {"op": "resolve_risk", "id": "R01"}])
        self.assertIn("额外人工约定", self.cli("memory-history", {**self.role_arg, "query": "D01"})["history"])

    def try_patch(self, payload):
        try:
            self.cli("memory-patch", payload)
            return True
        except AssertionError as exc:
            self.assertIn("记忆已变化", str(exc))
            return False

    def test_memory_timestamp_identifiers_and_historical_goal(self):
        self.cli("add-tasks", {"items": [self.item]})
        (self.root / "public/tank_war/input_router.py").write_text("routes = {}", encoding="utf-8")
        state = self.repo / ".memory-state.json"
        def updated():
            return json.loads(state.read_bytes())["updated_at"]
        before = updated()
        self.patch(ops=[{"op": "upsert_risk", "summary": "由输入组确认，回归通过后解除", "ref": "code:input_router.py"}])
        stamp = updated()
        self.assertGreater(stamp, before)
        doc = self.doc.read_text(encoding="utf-8")
        self.assertIn("`code:input_router.py`", doc)
        self.assertIn(stamp, doc)
        self.assertEqual(doc.splitlines(), [row.rstrip() for row in doc.splitlines()])
        head = self.git(self.repo, "rev-parse", "HEAD")
        self.cli("memory-sync", self.role_arg)
        self.assertEqual((self.read()["content"], updated(), self.git(self.repo, "rev-parse", "HEAD")), (doc, stamp, head))
        self.cli("set-iteration", {"version": "1.0", "goal": "输入校验"})
        self.cli("set-iteration", {"version": "1.1"})
        self.patch(ops=[{"op": "upsert_decision", "summary": "延续输入校验", "ref": "version:1.0"}])
        self.assertEqual(self.read()["decisions"]["D01"]["ref"], "version:1.0")
        self.assertIn("未登记", self.cli("memory-patch", {**self.role_arg, "expected_sha256": self.read()["sha256"],
                      "ops": [{"op": "upsert_decision", "summary": "未知版本", "ref": "version:9.0"}]}, fail=True))

    def test_history_query_budget(self):
        for revision in range(6):
            ops = [{"op": "upsert_decision", "summary": f"共识 {revision} {i} " + "保持边界" * 10, "ref": "version:v1.0",
                    **({"id": f"D{i+1:02}"} if revision else {})} for i in range(10)]
            self.patch(ops=ops)
        history = self.cli("memory-history", {**self.role_arg, "query": "共识", "limit": 6})
        self.assertTrue(history["truncated"])
        self.assertLessEqual(len(history["history"].encode()), 8192)
        self.assertNotIn("�", history["history"])
        self.assertFalse(self.cli("memory-history", {**self.role_arg, "query": "共识", "limit": 1})["truncated"])

    def test_work_context_etag_and_role_directory_guard(self):
        other = "美术"
        art = self.cli("add-member", self.role(other))
        art_dir = self.root / art["dir"]
        (self.repo / ".agent/check.md").write_text("# 个人技能", encoding="utf-8")
        task = self.cli("add-tasks", {"items": [self.item]})[0]
        first = self.cli("work-context", {}, root=self.repo, cwd=self.repo)
        self.assertEqual(first["role"], self.owner)
        self.assertIn("content", first["agent"])
        self.assertIn("content", first["memory"])
        self.assertEqual(first["personal_skills"], [".agent/check.md"])
        self.assertEqual([t["id"] for t in first["tasks"]], [task["id"]])
        self.assertTrue(first["worktree"]["clean"])
        self.assertTrue(first["worktree"]["branch_matches"])
        self.assertEqual(first["worktree"]["behind_origin_main"], 0)

        cached = self.cli("work-context", {
            "agent_sha256": first["agent"]["sha256"],
            "memory_sha256": first["memory"]["sha256"],
        }, root=self.repo, cwd=self.repo)
        self.assertTrue(cached["agent"]["unchanged"])
        self.assertNotIn("content", cached["agent"])
        self.assertTrue(cached["memory"]["unchanged"])
        self.assertNotIn("content", cached["memory"])

        etag_read = self.cli("memory-read", {"view": "handoff", "if_none_match": first["memory"]["sha256"]},
                             root=self.repo, cwd=self.repo)
        self.assertTrue(etag_read["unchanged"])
        self.assertNotIn("content", etag_read)

        self.doc.write_bytes(self.doc.read_bytes() + "手动备注\n".encode())
        dirty_mem = self.cli("memory-read", {"view": "handoff", "if_none_match": first["memory"]["sha256"]},
                             root=self.repo, cwd=self.repo)
        self.assertNotIn("unchanged", dirty_mem)
        self.assertIn("手动备注", dirty_mem["manual_diff"])

        tree = self.repo / "repository/tank_war"
        (tree / "wip.txt").write_text("draft", encoding="utf-8")
        dirty_ctx = self.cli("work-context", {"agent_sha256": first["agent"]["sha256"]},
                             root=self.repo, cwd=self.repo)
        self.assertFalse(dirty_ctx["worktree"]["clean"])
        self.assertEqual(dirty_ctx["worktree"]["dirty_count"], 1)
        (tree / "wip.txt").unlink()

        self.assertIn("不能代办", self.cli("work-context", {"role": self.owner}, root=self.root, cwd=art_dir, fail=True))
        self.assertIn("不能代办", self.cli("work-context", {"role": self.owner}, root=art_dir, fail=True))
        self.assertIn("不能代办", self.cli("sync", {"role": self.owner}, root=self.root, cwd=art_dir, fail=True))
        synced = self.cli("sync", {}, root=self.repo, cwd=self.repo)
        self.assertIn("test_this_commit", synced)
        self.assertIn("不能代办", self.cli("deliver", {
            "role": self.owner, "tested_commit": synced["test_this_commit"], "checks": ["ok"]
        }, root=self.root, cwd=art_dir, fail=True))
