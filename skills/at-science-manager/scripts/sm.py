"""ScienceManager deterministic JSON CLI."""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
from science_core.engine import CLI, execute
from science_core.version import default_skill_dir, installed_status


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print(json.dumps({"ok": False, "code": "INVALID", "error": message}, ensure_ascii=False))
        self.exit(1)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = Parser(description=__doc__)
    parser.add_argument("command", choices=sorted(CLI))
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--input", help="UTF-8 JSON 文件或 - 表示标准输入")
    for name in ("id", "trash-id", "kind", "query", "title", "url", "pdf", "one-liner", "idempotency-key"):
        parser.add_argument("--" + name)
    for name in ("replace-pdf", "dry-run", "relations", "history"):
        parser.add_argument("--" + name, action="store_true")
    args = vars(parser.parse_args())
    root, command, source = args.pop("root"), args.pop("command"), args.pop("input")
    try:
        data = (
            json.loads(
                (sys.stdin.buffer.read() if source == "-" else Path(source).read_bytes()).decode("utf-8-sig")
            )
            if source
            else {}
        )
        data.update({k: v for k, v in args.items() if v is not None and v is not False})
        value = execute(root, command, data)
        if command == "lint":
            own = HERE.parent
            selected = own if (own / ".agentteam-install.json").exists() else None
            status = installed_status(selected)
            value["version_status"] = status
            if not status["writable"]:
                value["issues"].append("已安装技能版本与内核不一致")
            for host, copy in status["hosts"].items():
                if copy["installed"] and (not copy["writable"] or not copy["mcp_entrypoint_present"]):
                    msg = f"{host} 科研技能需要同步：python install.py --host {host}"
                    if msg not in value["issues"]:
                        value["issues"].append(msg)
        result = {"ok": True, "result": value}
    except (ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
        result = {
            "ok": False,
            "code": getattr(exc, "code", "INVALID"),
            "error": str(exc),
            **getattr(exc, "details", {}),
        }
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
