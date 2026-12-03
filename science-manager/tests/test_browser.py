"""Run the UI and installed skill against a real, isolated AT project using headless Edge."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent


def fixture_pdf():
    """One-page offline fixture with a genuine PDF cross-reference table."""
    stream = b"BT /F1 18 Tf 36 720 Td (ScienceManager reading fixture) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{n} 0 obj\n".encode() + obj + b"\nendobj\n")
    start = len(data)
    data.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets:
        data.extend(f"{offset:010} 00000 n \n".encode())
    data.extend(f"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
    return data


@unittest.skipUnless(
    os.environ.get("AT_SCIENCE_PLAYWRIGHT"), "set AT_SCIENCE_PLAYWRIGHT to a local Playwright package"
)
class Browser(unittest.TestCase):
    def test_review_from_installed_mcp(self):
        with tempfile.TemporaryDirectory(prefix="science-browser-") as tmp:
            folder = Path(tmp)
            project = folder / "科研 项目"
            project.mkdir()
            remote = folder / "team.git"
            subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
            dest = folder / "skills"
            subprocess.run(
                [sys.executable, "-B", str(ROOT / "install.py"), "--no-mcp", "--dest", str(dest)],
                check=True,
                capture_output=True,
            )
            env = dict(
                os.environ,
                LOCALAPPDATA=str(folder / "local"),
                GIT_AUTHOR_NAME="Test",
                GIT_COMMITTER_NAME="Test",
                GIT_AUTHOR_EMAIL="test@example.org",
                GIT_COMMITTER_EMAIL="test@example.org",
            )
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(dest / "at-init-team/scripts/at.py"),
                    "init",
                    "--root",
                    str(project),
                    "--input",
                    "-",
                ],
                input=json.dumps({"name": "科研项目", "remote": str(remote)}).encode(),
                check=True,
                capture_output=True,
                env=env,
            )
            material = folder / "materials"
            bundle = material / "summary"
            bundle.mkdir(parents=True)
            real = os.environ.get("AT_SCIENCE_PAPERS")
            if real:
                shutil.copyfile(Path(real) / "transformer.pdf", material / "paper.pdf")
                shutil.copyfile(Path(real) / "ricci.pdf", material / "theory.pdf")
            else:
                for name in ("paper", "theory"):
                    (material / (name + ".pdf")).write_bytes(fixture_pdf())
            reading = (
                "# Attention Is All You Need\n\n编码器和解码器用多头注意力聚合上下文（第 3–5 页，§3）。"
                "标准自注意力每层需要二次序列计算；限制邻域会增加最远位置之间的路径长度（第 6 页，表 1）。"
                "\n\n在 WMT 2014 翻译测试中，base 到 big 的英德 BLEU 从 27.3 升至 28.4，"
                "英法从 38.1 升至 41.8（第 8 页，表 2，§6.1）。表中没有自适应窗口模型的实测值。"
            )
            (material / "reading.md").write_text(reading, encoding="utf-8")
            (material / "results.csv").write_text(
                "Model,EN-DE,EN-FR\nbase,27.3,38.1\nbig,28.4,41.8\n", encoding="utf-8"
            )
            (bundle / "index.html").write_text(
                '<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="style.css">'
                '<h1>注意力与翻译</h1><p>第 8 页表 2 对比 base 与 big。</p><img src="plot.svg" alt="英德 BLEU 对比">',
                encoding="utf-8",
            )
            (bundle / "style.css").write_text("h1 {color:rgb(22,71,55)}")
            (bundle / "plot.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="250" height="70">'
                '<rect x="0" y="3" width="136.5" height="13" fill="teal"/><text x="145" y="16">base 27.3</text>'
                '<rect x="0" y="32" width="142" height="13" fill="teal"/><text x="145" y="45">big 28.4</text></svg>'
            )
            server = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    str(HERE / "serve.py"),
                    "--no-browser",
                    "--port",
                    "0",
                    "--project",
                    str(project),
                    "--skill-dir",
                    str(dest / "at-science-manager"),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=env,
            )
            try:
                url = server.stdout.readline().decode().strip()
                proc = subprocess.run(
                    [
                        "node",
                        str(HERE / "tests/browser.cjs"),
                        url,
                        str(project),
                        str(dest),
                        str(material),
                        sys.executable,
                    ],
                    env=env,
                    timeout=110,
                    capture_output=True,
                )
                self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr).decode("utf-8", "replace"))
            finally:
                server.terminate()
                server.wait(timeout=10)
                server.stdout.close()
