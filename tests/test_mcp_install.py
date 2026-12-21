"""Host-specific installation and independent removal with real launch specifications."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

REPO = Path(__file__).resolve().parents[1]
NAMES = {"agent-team-chat", "agent-team-science"}


class HostLifecycle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="双宿主验收-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.codex = self.base / ".codex"
        self.ag = self.base / ".gemini/config"
        self.cwd = self.base / "科研项目"
        self.cwd.mkdir()
        (self.cwd / "AT.json").write_text(json.dumps(dict(format="agent-team/v3", current_version="v1.0",
            name="科研", id="two-hosts", team_repo="public/team", members=[])), encoding="utf-8")
        self.env = dict(os.environ, HOME=str(self.base), USERPROFILE=str(self.base), CODEX_HOME=str(self.codex),
                        ANTIGRAVITY_CONFIG_HOME=str(self.ag), TMP=str(self.base), TEMP=str(self.base), PYTHONUTF8="1")
        self.config = self.ag / "mcp_config.json"
        self.ag.mkdir(parents=True)
        self.foreign = {"mcpServers": {"third-party": {"url": "https://example.invalid"}}, "theme": "original"}
        self.config.write_text(json.dumps(self.foreign), encoding="utf-8-sig")

    def command(self, argv, ok=True):
        p = subprocess.run(argv, env=self.env, cwd=self.cwd, capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(p.returncode == 0, ok, p.stderr + p.stdout)
        return p.stdout

    def install(self, *args, ok=True):
        return self.command([sys.executable, "-B", str(REPO / "install.py"), *args], ok)

    def doc(self):
        return json.loads(self.config.read_text(encoding="utf-8-sig"))

    def test_custom_config_foreign_invalid_and_export(self):
        result = json.loads(self.install("--host", "antigravity", "--print-mcp-config", "--mcp-servers", "science"))
        self.assertEqual(set(result["mcpServers"]), {"agent-team-science"})
        saved = self.config.read_bytes()
        alternate = self.ag / "custom.json"
        alternate.write_bytes(b"")
        self.install("--host", "antigravity", "--mcp-config", str(alternate))
        self.assertEqual(set(json.loads(alternate.read_text(encoding="utf-8"))["mcpServers"]), NAMES)
        self.uninstall("antigravity")
        self.assertEqual(json.loads(alternate.read_text(encoding="utf-8")), {"mcpServers": {}})
        alternate.write_text("bad-json", encoding="utf-8")
        self.install("--dest", str(self.ag / "skills"), "--mcp-config", str(alternate), ok=False)
        self.assertEqual(alternate.read_bytes(), b"bad-json")
        alternate.write_text(json.dumps({"mcpServers": {"agent-team-chat": {"command": "user-managed"}}}))
        self.install("--host", "antigravity", "--mcp-config", str(alternate), ok=False)
        after = json.loads(alternate.read_text(encoding="utf-8"))
        self.assertEqual(after["mcpServers"]["agent-team-chat"], {"command": "user-managed"})
        self.assertIn("agent-team-science", after["mcpServers"])
        self.assertEqual(self.config.read_bytes(), saved)
        self.assertTrue(alternate.with_suffix(".json.bak").exists())
        self.uninstall("antigravity", foreign={"agent-team-chat"})
        self.assertEqual(json.loads(alternate.read_text(encoding="utf-8")), {"mcpServers": {"agent-team-chat": {"command": "user-managed"}}})

    def test_concurrent_registration(self):
        self.install("--host", "antigravity", "--no-mcp")
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda name: self.install("--host", "antigravity", "--mcp-servers", name), ["chat", "science"]))
        self.assertEqual(set(self.doc()["mcpServers"]), NAMES | {"third-party"})
        self.assertEqual(set(json.loads((self.ag / "agent-team-mcp-install.json").read_text())["servers"]), NAMES)

    def uninstall(self, host, foreign=()):
        folder = self.ag if host == "antigravity" else self.codex
        runner = folder / "skills/at-uninstall/scripts/uninstall.py"

        def run(*args, ok=True):
            return json.loads(self.command([sys.executable, "-B", str(runner), *args], ok))

        info = run("prepare", "--host", host, "--cwd", str(self.cwd), "--session", "test")
        runner = Path(info["runner"])
        skills = {p.parent.name for p in (REPO / "skills").glob("at-*/SKILL.md")}
        self.assertCountEqual(info["names"], skills)

        def observe(action, ok=True):
            if host == "codex":
                return run(action, ok=ok)
            # Antigravity's adapter takes a fresh catalog envelope from the active host.
            entries = list((folder / "skills").glob("at-*/SKILL.md"))
            snapshot = runner.with_name("snapshot.json")
            snapshot.write_text(json.dumps({"host": host, "cwd": str(self.cwd), "session": "test",
                "challenge": info["challenge"], "complete": True,
                "skills": [dict(name=p.parent.name, path=str(p)) for p in entries]}), encoding="utf-8")
            return run(action, "--snapshot", str(snapshot), ok=ok)

        info = observe("inventory")
        self.assertCountEqual([e["name"] for e in info["entries"]], skills)
        self.assertEqual(info["mcp_servers"], {n: "foreign" if n in foreign else "owned" for n in NAMES})
        info = run("apply")
        info = observe("verify", ok=False)
        self.assertEqual([r["name"] for r in info["entries"]], ["at-uninstall"])
        info = run("apply")
        info = observe("verify")
        self.assertTrue(info["done"])
        self.assertEqual(info["mcp_servers"], {n: "foreign" if n in foreign else "absent" for n in NAMES})

    def use(self, spec, tool, args):
        frames = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
                  {"method": "notifications/initialized"},
                  {"id": 2, "method": "tools/call", "params": {"name": tool, "arguments": {"working_dir": str(self.cwd), **args}}}]
        data = "".join(json.dumps(dict(jsonrpc="2.0", **m)) + "\n" for m in frames).encode()
        p = subprocess.run([spec["command"], *spec["args"]], input=data, capture_output=True, cwd=self.cwd, env=self.env,
                           timeout=15, check=True)
        result = json.loads(p.stdout.splitlines()[-1])["result"]
        self.assertFalse(result.get("isError"), result)
        return result["structuredContent"]

    @unittest.skipUnless(shutil.which("codex"), "requires Codex CLI")
    def test_legacy_migration_and_two_independent_uninstalls(self):
        self.codex.mkdir()
        spec = json.loads(self.install("--host", "codex", "--print-mcp-config"))["mcpServers"]["agent-team-chat"]
        self.command(["codex", "mcp", "add", "agent-team-chat", "--", spec["command"], *spec["args"]])
        old = self.codex / "agent-team-chat-install.json"
        old.write_text(json.dumps([spec]), encoding="utf-8")
        self.install("--host", "codex")
        self.assertFalse(old.exists())
        marker = json.loads((self.codex / "agent-team-mcp-install.json").read_text(encoding="utf-8"))
        self.assertEqual(set(marker["servers"]), NAMES)
        self.install("--host", "antigravity")
        codex = marker["servers"]["agent-team-science"][0]
        ag = self.doc()["mcpServers"]["agent-team-science"]
        self.assertNotEqual(ag["args"][-1], codex["args"][-1])
        self.use(codex, "science_create_entry", {"kind": "idea", "one_liner": "共享"})
        self.assertEqual(self.use(ag, "science_query", {})["total"], 1)
        self.use(ag, "science_create_entry", {"kind": "paper", "title": "跨宿主"})
        self.uninstall("antigravity")
        self.assertEqual(self.doc(), self.foreign)
        self.assertEqual(self.use(codex, "science_query", {})["total"], 2)
        health = self.use(codex, "science_inspect", {})["lint"]["version_status"]
        self.assertIsNone(health["hosts"]["antigravity"]["installed"])
        self.assertFalse(health["hosts"]["antigravity"]["mcp_entrypoint_present"])
        self.use(marker["servers"]["agent-team-chat"][0], "chat_groups", {})
        self.assertEqual(set(r["name"] for r in json.loads(self.command(["codex", "mcp", "list", "--json"]))), NAMES)
        self.install("--host", "antigravity")
        self.uninstall("codex")
        self.assertEqual(set(self.doc()["mcpServers"]), NAMES | {"third-party"})
        self.assertEqual(self.use(ag, "science_query", {})["total"], 2)
        self.use(self.doc()["mcpServers"]["agent-team-chat"], "chat_groups", {})

    def test_host_auto_detection_shared_roots_and_clean_skills_dir(self):
        from unittest.mock import patch
        sys.path.insert(0, str(REPO / "skills/at-uninstall/scripts"))
        import entries as uninstall_entries
        import mcp_registration as registration

        base_env = {k: v for k, v in os.environ.items() if not k.startswith(("CODEX_", "ANTIGRAVITY_", "DSH_"))}
        with patch.dict(os.environ, {**base_env, "ANTIGRAVITY_AGENT": "1", "ANTIGRAVITY_CONVERSATION_ID": "conv-1"}, clear=True):
            self.assertEqual(registration.select_host("auto"), "antigravity")
        with patch.dict(os.environ, {**base_env, "ANTIGRAVITY_AGENT": "1", "CODEX_THREAD_ID": "t-1"}, clear=True):
            with self.assertRaises(ValueError):
                registration.select_host("auto")
        with patch.dict(os.environ, base_env, clear=True):
            self.assertEqual(registration.select_host("auto"), "codex")

        with patch.dict(os.environ, self.env, clear=True):
            ag_roots, ag_other = uninstall_entries.locations("antigravity", self.cwd)
            shared_agents = (Path.home() / ".agents/skills").resolve()
            self.assertTrue(any(p.resolve() == shared_agents for p in ag_roots))
            self.assertTrue(any(p.resolve() == shared_agents for p in ag_other))

        self.install("--host", "antigravity")
        ag_skills = self.ag / "skills"
        self.assertEqual([p.name for p in ag_skills.iterdir() if p.name.startswith(".")], [])
        self.assertTrue(any(p.name.startswith(".agentteam-skills-") for p in self.ag.iterdir()))

        # Lock timeout must raise a clear ValueError when another process holds the lock.
        holder = subprocess.Popen(
            [sys.executable, "-B", "-c",
             "import sys, time; sys.path.insert(0, sys.argv[1]); import mcp_registration as r; "
             "from pathlib import Path\n"
             "with r.locked(Path(sys.argv[2]), 'timeout.lock'):\n"
             "    print('LOCKED', flush=True); time.sleep(5)",
             str(REPO / "skills/at-uninstall/scripts"), str(self.base)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            self.assertEqual(holder.stdout.readline().strip(), "LOCKED")
            with self.assertRaises(ValueError):
                with registration.locked(self.base, "timeout.lock", wait=0.25):
                    pass
        finally:
            holder.terminate()
            holder.wait(timeout=5)
            holder.stdout.close()
            holder.stderr.close()
