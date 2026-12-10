"""Automatic backups before every risky step (scan, apply, star-sort handoff).

Each snapshot is a folder under <out>/snapshots/<time>-<reason>/ with:

  tab-rescue's own records   inventory, routes, applied ledger, handoffs, verification, review state
  the browser, read-only     places.sqlite (+ -wal) and the session store of each scanned Firefox
                             profile, copied like the scanner copies them (nothing is written there)
  manifest.json              what was copied, from where, and why

These are independent copies: the review database keeps working, a snapshot is what you roll back
to. Only the newest KEEP snapshots are kept; older ones are removed by tab-rescue itself.
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
from pathlib import Path

KEEP = 12
RECORDS = ("inventory.json", "routes.json", "applied.json", "handoffs.json", "verification.json",
           "reconciliation.json", "reference-bookmarks.html")
BROWSER = ("places.sqlite", "places.sqlite-wal", "sessionstore.jsonlz4", "sessionstore-backups/recovery.jsonlz4")


def take(out_dir: Path, reason: str, profiles: list[Path] | None = None, store=None) -> Path:
    stamp = _dt.datetime.now().strftime("%Y%m%dT%H%M%S%f")
    dest = out_dir / "snapshots" / f"{stamp}-{reason}"
    dest.mkdir(parents=True)
    copied = []
    for name in RECORDS:
        src = out_dir / name
        if src.exists():
            shutil.copyfile(src, dest / name)
            copied.append(name)
    if store is not None:
        store.backup_to(dest / "state.sqlite")
        copied.append("state.sqlite")
    elif (out_dir / "state.sqlite").exists():
        import sqlite3
        src = sqlite3.connect(out_dir / "state.sqlite")
        try:
            target = sqlite3.connect(dest / "state.sqlite")
            src.backup(target)
            target.close()
        finally:
            src.close()
        copied.append("state.sqlite")
    browsers = []
    for profile in profiles or []:
        profile = Path(profile)
        sub = dest / f"firefox-{profile.name}"
        for rel in BROWSER:
            src = profile / rel
            if src.is_file():
                (sub / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, sub / rel)
                browsers.append(f"{profile.name}/{rel}")
    (dest / "manifest.json").write_text(json.dumps(
        {"reason": reason, "created": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
         "records": copied, "browser": browsers,
         "profiles": [str(p) for p in profiles or []]}, indent=1), encoding="utf-8")
    prune(out_dir)
    return dest


def prune(out_dir: Path, keep: int = KEEP) -> None:
    root = out_dir / "snapshots"
    folders = sorted((p for p in root.iterdir() if p.is_dir() and (p / "manifest.json").exists()), key=lambda p: p.name)
    for old in folders[:-keep] if keep else folders:
        shutil.rmtree(old)


def latest(out_dir: Path) -> dict | None:
    root = out_dir / "snapshots"
    if not root.is_dir():
        return None
    folders = sorted(p for p in root.iterdir() if (p / "manifest.json").exists())
    if not folders:
        return None
    return {**json.loads((folders[-1] / "manifest.json").read_text(encoding="utf-8")), "path": str(folders[-1])}


def firefox_profiles(inv: dict | None) -> list[Path]:
    return [Path(s["path"]) for s in (inv or {}).get("sources", []) if s.get("browser") == "firefox" and s.get("path")]
