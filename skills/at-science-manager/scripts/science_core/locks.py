import secrets
import time
from .schema import Problem, safe
from .store import read, transaction

TTL = 90


def active(base, eid):
    path = safe(base, f".locks/{eid}.lock.json")
    state = read(path) if path.exists() else {}
    return state if state.get("expires_at", 0) > time.time() else {}


def guard(base, entry, q, human):
    lease = active(base, entry["id"])
    if lease and (not human or q.get("session_id") != lease["session_id"]):
        raise Problem(
            "条目正在网页编辑", "ENTRY_LOCKED", 409, remaining=round(lease["expires_at"] - time.time())
        )
    if "expected_revision" in q and q["expected_revision"] != entry["revision"]:
        raise Problem("条目已更新，请重读后合并", "REVISION_CONFLICT", 409, revision=entry["revision"])


def change(base, entry, op, q):
    eid = entry["id"]
    lease = active(base, eid)
    if op != "force-unlock":
        guard(base, entry, q, True)
    if op == "heartbeat" and not lease:
        raise Problem("租约已到期，请重新进入编辑", "LEASE_EXPIRED", 409)
    with transaction(base) as tx:
        rel = f".locks/{eid}.lock.json"
        if op in ("lock", "heartbeat"):
            lease = {
                "session_id": lease.get("session_id") or secrets.token_urlsafe(28),
                "expires_at": time.time() + TTL,
            }
            tx.json(rel, lease)
        else:
            tx.target(rel)
            lease = {}
    return dict(lease, revision=entry["revision"])
