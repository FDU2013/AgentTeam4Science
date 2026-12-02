"""Local viewer project registry. Board registrations are read-only."""
import hashlib
import os
import threading
from pathlib import Path
from core import dump, project, read_json, require, write


def project_key(root):
    return hashlib.sha256(os.path.normcase(str(root)).encode()).hexdigest()[:24]


class Registry:
    def __init__(self, initial=None, *, application='AgentTeamChat'):
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share")
        self.board = local / "AgentTeamBoard/projects.json"
        self.config = local / application / "projects.json"
        self.initial = initial
        self.guard = threading.RLock()
        self.selected = None
        self.picking = threading.Lock()

    def state(self):
        with self.guard:
            own = read_json(self.config) if self.config.exists() else {}
            board = read_json(self.board) if self.board.exists() else {}
            paths = ([self.initial] if self.initial else []) + own.get("paths", [])
            paths.extend(row["root"] for row in sorted(board.get("projects", []), key=lambda row: row["id"] != board.get("active")))
            rows, unavailable = {}, {}
            hidden = set(own.get("hidden", []))
            for candidate in paths:
                root = Path(candidate).resolve()
                key = project_key(root)
                if key in rows or key in unavailable or key in hidden:
                    continue
                try:
                    data = project(root)
                    rows[key] = {"id": key, "name": data["name"], "root": str(root)}
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    unavailable[key] = {"id": key, "name": root.name, "root": str(root), "error": str(exc)}
            active = self.selected or (None if self.initial else own.get("active"))
            return {"projects": list(rows.values()), "active": active if active in rows else next(iter(rows), None),
                    "unavailable": list(unavailable.values()),
                    "warnings": [r["root"] + ": " + r["error"] for r in unavailable.values()]}

    def select(self, key=None, folder=None):
        with self.guard:
            own = read_json(self.config) if self.config.exists() else {"paths": []}
            if folder:
                root = Path(folder).resolve()
                project(root)
                if str(root) not in own["paths"]:
                    own["paths"].append(str(root))
                key = project_key(root)
                own["hidden"] = [k for k in own.get("hidden", []) if k != key]
            else:
                self.root(key)
            self.selected = own["active"] = key
            write(self.config, dump(own))
            return self.state()

    def remove(self, key):
        with self.guard:
            listing = self.state()
            require(any(r["id"] == key for r in listing["projects"] + listing["unavailable"]), "未登记项目")
            own = read_json(self.config) if self.config.exists() else {}
            own["paths"] = [p for p in own.get("paths", []) if project_key(Path(p).resolve()) != key]
            own["hidden"] = sorted(set(own.get("hidden", [])) | {key})
            if own.get("active") == key or self.selected == key:
                self.selected = own["active"] = None
            write(self.config, dump(own))
            return self.state()

    def root(self, key):
        row = next((r for r in self.state()["projects"] if r["id"] == key), None)
        require(row, "未登记项目")
        return Path(row["root"])
