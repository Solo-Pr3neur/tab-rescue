"""Durable review state: what the person decided on the review page, saved on disk as they go.

One SQLite file (<out>/state.sqlite) replaces browser storage when the page is served by
`tab-rescue review`:

  review  one row per scan: the page's edits (``dec``), skipped questions, setup answers and the
          page's own progress counts; ``revision`` increases on every save
  undo    up to UNDO_MAX earlier states per scan, so Back works after a reload

A save is acknowledged only after the transaction is committed with synchronous=FULL, so an "ok"
means the edit is on disk. A save carries the revision it was based on: a stale page (another tab,
an old reload) gets a conflict instead of silently overwriting newer work. Saving the same state
twice is harmless, so the page can simply retry a failed save.

This is the working copy, not a backup: snapshot.py copies it before every risky step.
"""

from __future__ import annotations

import datetime as _dt
import json
import sqlite3
import threading
from pathlib import Path

FILE = "state.sqlite"
UNDO_MAX = 200


class Conflict(Exception):
    """The page's state is older than what is on disk."""

    def __init__(self, revision: int):
        super().__init__(f"state changed elsewhere (revision {revision})")
        self.revision = revision


def _now() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _locked(fn):
    def wrapper(self, *a, **k):
        with self.lock:
            return fn(self, *a, **k)
    wrapper.__doc__ = fn.__doc__
    return wrapper


class Store:
    def __init__(self, out_dir: Path):
        self.path = Path(out_dir) / FILE
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()     # one connection, shared by the server's request threads
        self.db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS review (scan_id TEXT PRIMARY KEY, revision INTEGER NOT NULL,
                state TEXT NOT NULL, skipped TEXT NOT NULL, meta TEXT NOT NULL, updated TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS undo (id INTEGER PRIMARY KEY AUTOINCREMENT, scan_id TEXT NOT NULL,
                state TEXT NOT NULL, skipped TEXT NOT NULL, meta TEXT NOT NULL, created TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS undo_scan ON undo(scan_id, id);
        """)

    def close(self) -> None:
        self.db.close()

    @_locked
    def get(self, scan_id: str) -> dict:
        row = self.db.execute("SELECT revision, state, skipped, meta, updated FROM review WHERE scan_id = ?",
                              (scan_id,)).fetchone()
        undo = self.db.execute("SELECT COUNT(*) FROM undo WHERE scan_id = ?", (scan_id,)).fetchone()[0]
        if not row:
            return {"revision": 0, "state": {}, "skipped": [], "meta": {}, "updated": "", "undo": undo}
        return {"revision": row[0], "state": json.loads(row[1]), "skipped": json.loads(row[2]),
                "meta": json.loads(row[3]), "updated": row[4], "undo": undo}

    @_locked
    def put(self, scan_id: str, base: int, state: dict, skipped: list, meta: dict, checkpoint: bool = False) -> dict:
        """Save the page's state. checkpoint=True keeps the previous state as one Back step."""
        if not isinstance(state, dict) or not isinstance(skipped, list) or not isinstance(meta, dict):
            raise ValueError("state must be an object, skipped a list and meta an object")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            cur = self.get(scan_id)
            if base != cur["revision"]:
                same = (cur["state"], cur["skipped"], cur["meta"]) == (state, skipped, meta)
                if not same:
                    raise Conflict(cur["revision"])
                self.db.execute("COMMIT")      # a retried save that already landed
                return {"revision": cur["revision"], "updated": cur["updated"], "undo": cur["undo"]}
            if checkpoint and cur["revision"]:
                self.db.execute("INSERT INTO undo (scan_id, state, skipped, meta, created) VALUES (?, ?, ?, ?, ?)",
                                (scan_id, json.dumps(cur["state"]), json.dumps(cur["skipped"]),
                                 json.dumps(cur["meta"]), _now()))
                self.db.execute("DELETE FROM undo WHERE scan_id = ? AND id NOT IN "
                                "(SELECT id FROM undo WHERE scan_id = ? ORDER BY id DESC LIMIT ?)",
                                (scan_id, scan_id, UNDO_MAX))
            rev, now = cur["revision"] + 1, _now()
            self.db.execute("INSERT INTO review (scan_id, revision, state, skipped, meta, updated) "
                            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(scan_id) DO UPDATE SET revision = excluded.revision, "
                            "state = excluded.state, skipped = excluded.skipped, meta = excluded.meta, "
                            "updated = excluded.updated",
                            (scan_id, rev, json.dumps(state), json.dumps(skipped), json.dumps(meta), now))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return {"revision": rev, "updated": now, "undo": self.get(scan_id)["undo"]}

    @_locked
    def undo(self, scan_id: str) -> dict | None:
        """Go back one checkpoint; None when there is nothing to undo."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute("SELECT id, state, skipped, meta FROM undo WHERE scan_id = ? ORDER BY id DESC LIMIT 1",
                                  (scan_id,)).fetchone()
            if not row:
                self.db.execute("COMMIT")
                return None
            cur = self.get(scan_id)
            self.db.execute("DELETE FROM undo WHERE id = ?", (row[0],))
            self.db.execute("UPDATE review SET revision = ?, state = ?, skipped = ?, meta = ?, updated = ? WHERE scan_id = ?",
                            (cur["revision"] + 1, row[1], row[2], row[3], _now(), scan_id))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return self.get(scan_id)

    @_locked
    def backup_to(self, dest: Path) -> None:
        """A consistent copy of the whole database (safe while the server is running)."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        target = sqlite3.connect(dest)
        try:
            self.db.backup(target)
        finally:
            target.close()


def import_progress(store: Store, scan_id: str, progress: dict, fingerprints: dict[str, str]) -> int:
    """Seed an empty store from a browser 'Backup progress' file of the same scan (migration).

    Only edits whose source context is unchanged are taken over. Returns the number of edits."""
    if (not isinstance(progress, dict) or progress.get("format") != "tab-rescue-progress"
            or progress.get("scanId") != scan_id or not isinstance(progress.get("state"), dict)):
        return 0
    state = {i: d for i, d in progress["state"].items()
             if isinstance(d, dict) and fingerprints.get(i) and progress.get("sources", {}).get(i) == fingerprints[i]}
    if not state or store.get(scan_id)["revision"]:
        return 0
    store.put(scan_id, 0, state, [s for s in progress.get("skipped", []) if isinstance(s, str)],
              {"migrated_from": progress.get("exported", "")})
    return len(state)
