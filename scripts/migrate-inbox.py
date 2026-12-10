#!/usr/bin/env python3
"""One-off: merge each folder's TAB-INBOX.md / YOUTUBE-INBOX.md into INBOX.md (## Tabs / ## YouTube).

    python3 scripts/migrate-inbox.py --dry-run              # paths, line counts, git state; no content
    python3 scripts/migrate-inbox.py                        # migrate every folder found
    python3 scripts/migrate-inbox.py --folder ~/Dev/clients/x   # one folder only

Roots: $HOME/Dev/projects and $HOME/Dev/clients unless given; folders up to 4 levels deep.
Per folder, each step is safe to stop after (a rerun picks up where it stopped):

  1. backup   old files, INBOX.md and the repo's .git/info/exclude -> <backup>/<stamp>/<folder>/ + manifest.json
  2. exclude  a repo whose exclude lists an old name also excludes INBOX.md (old lines stay)
  3. merge    each old file's entries go to the end of its section (they are older than anything there);
              the old "# Tab inbox" / "# YouTube inbox" header and its "Newest first" line are dropped.
              Skipped when every line is already in the section (a rerun after a stop).
  4. delete   only after every non-blank old line is found in the section; otherwise the folder stops.

Nothing is printed from the files themselves. Delete this script once every machine is migrated.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tab_rescue import inbox_md  # noqa: E402
from tab_rescue.apply import INBOX_INTRO as TABS_INTRO  # noqa: E402

YOUTUBE_INTRO = "Newest first. Videos routed here by yt-extract; tick or delete when done."  # = yt-extract's route.py
OLD = {"TAB-INBOX.md": ("Tabs", TABS_INTRO), "YOUTUBE-INBOX.md": ("YouTube", YOUTUBE_INTRO)}
OLD_HEADER = re.compile(r"^# (Tab|YouTube) inbox\s*$")
SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}
DEPTH = 4


def find(roots: list[Path]) -> list[Path]:
    out = set()
    for root in roots:
        root = root.expanduser()
        if not root.is_dir():
            continue
        for d, dirs, files in os.walk(root):
            depth = len(Path(d).relative_to(root).parts)
            dirs[:] = [x for x in dirs if x not in SKIP and not x.startswith(".")] if depth < DEPTH - 1 else []
            if OLD.keys() & set(files):
                out.add(Path(d))
    return sorted(out)


def git(folder: Path, *args: str) -> str | None:
    r = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def repo_of(folder: Path) -> Path | None:
    top = git(folder, "rev-parse", "--show-toplevel")
    return Path(top) if top else None


def git_state(folder: Path, name: str) -> str:
    if repo_of(folder) is None:
        return "no-git"
    if git(folder, "ls-files", "--error-unmatch", name) is not None:
        return "tracked"
    return "excluded" if git(folder, "check-ignore", "-q", name) is not None else "untracked"


def body(text: str) -> list[str]:
    """The old file's lines without its own header and intro (only when it has the known shape)."""
    lines = text.splitlines()
    if lines and OLD_HEADER.match(lines[0]):
        lines = lines[1:]
        while lines and not lines[0].strip():
            lines.pop(0)
        if lines and lines[0].startswith("Newest first"):
            while lines and lines[0].strip():
                lines.pop(0)
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def has_sections(lines: list[str]) -> bool:
    return bool(inbox_md._headings(lines))


def nonblank(lines) -> Counter:
    return Counter(l for l in lines if l.strip())


def arrived(old: list[str], inbox: Path, section: str) -> bool:
    return not (nonblank(old) - nonblank(inbox_md.section_text(inbox, section).splitlines()))


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def backup(folder: Path, repo: Path | None, dest_root: Path) -> Path:
    rel = folder.resolve().relative_to(Path.home().resolve()) if folder.resolve().is_relative_to(Path.home().resolve()) \
        else Path(*folder.resolve().parts[1:])
    dest = dest_root / rel
    dest.mkdir(parents=True, exist_ok=True)
    files = {}
    for name in [*OLD, inbox_md.FILENAME]:
        src = folder / name
        if src.exists():
            shutil.copy2(src, dest / name)
            files[name] = {"from": str(src), "sha256": sha(src)}
    if repo and (repo / ".git/info/exclude").exists():
        shutil.copy2(repo / ".git/info/exclude", dest / "git-info-exclude")
        files["git-info-exclude"] = {"from": str(repo / ".git/info/exclude"), "sha256": sha(repo / ".git/info/exclude")}
    for name, f in files.items():
        if sha(dest / name) != f["sha256"]:
            raise OSError(f"backup copy of {name} does not match")
    (dest / "manifest.json").write_text(json.dumps({"folder": str(folder), "files": files}, indent=1))
    return dest


def dry_run(folder: Path) -> list[str]:
    repo = repo_of(folder)
    inbox = folder / inbox_md.FILENAME
    out = [f"{folder}  (repo: {repo or 'none'}; INBOX.md: {'exists' if inbox.exists() else 'new'})"]
    for name, (section, _) in OLD.items():
        p = folder / name
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8")
        b = body(text)
        notes = []
        if has_sections(b):
            notes.append("HAS ## HEADINGS: hand merge")
        if inbox.exists() and arrived(b, inbox, section):
            notes.append("already merged")
        out.append(f"  {name:<17} -> ## {section:<8} {len(text.splitlines()):4d} lines  {sum(1 for l in b if l.startswith('- ')):4d} entries"
                   f"  {git_state(folder, name)}" + (f"  [{'; '.join(notes)}]" if notes else ""))
    if repo:
        ex = repo / ".git/info/exclude"
        listed = ex.read_text().split("\n") if ex.exists() else []
        if set(OLD) & set(listed):
            out.append(f"  exclude: {'has INBOX.md' if inbox_md.FILENAME in listed else 'will add INBOX.md'}")
    return out


def migrate(folder: Path, dest_root: Path, log) -> tuple[bool, list[str]]:
    """Returns (ok, old files deleted that git tracked)."""
    repo = repo_of(folder)
    inbox = folder / inbox_md.FILENAME
    olds = {name: folder / name for name in OLD if (folder / name).exists()}
    bodies = {name: body(p.read_text(encoding="utf-8")) for name, p in olds.items()}
    bad = [n for n, b in bodies.items() if has_sections(b)]
    if bad:
        log(f"  STOP {folder}: {', '.join(bad)} has its own ## headings; merge by hand")
        return False, []
    tracked = [str(p) for n, p in olds.items() if git_state(folder, n) == "tracked"]
    dest = backup(folder, repo, dest_root)                                                   # 1
    log(f"  backup   {dest}")
    if repo and (repo / ".git/info/exclude").exists():                                       # 2
        if set(OLD) & set((repo / ".git/info/exclude").read_text().split("\n")):
            inbox_md.ensure_excluded(repo)
            log(f"  exclude  {repo / '.git/info/exclude'} lists INBOX.md")
    for name, p in olds.items():
        section, intro = OLD[name]
        b = bodies[name]
        if not arrived(b, inbox, section):                                                  # 3
            inbox_md.add_entries(inbox, section, b, intro=intro, order="bottom")
            log(f"  merged   {name} -> {inbox} ## {section} ({len(b)} lines)")
        else:
            log(f"  merged   {name}: already in ## {section}")
        if not arrived(b, inbox, section):                                                  # 4
            log(f"  STOP {folder}: {name} lines missing from ## {section}; old file kept")
            return False, []
        p.unlink()
        log(f"  deleted  {p}")
    return True, tracked


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("roots", nargs="*", type=Path)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--folder", type=Path, action="append", help="migrate only this folder (repeatable)")
    ap.add_argument("--backup", type=Path, default=Path.home() / "Dev/tmp/inbox-merge/backup")
    args = ap.parse_args()
    roots = args.roots or [Path.home() / "Dev/projects", Path.home() / "Dev/clients"]
    folders = [f.expanduser().resolve() for f in args.folder] if args.folder else find(roots)
    files = sum(1 for f in folders for n in OLD if (f / n).exists())
    print(f"{len(folders)} folders, {files} old inbox files" + (" (dry run: nothing is written)" if args.dry_run else ""))
    if args.dry_run:
        for f in folders:
            print("\n".join(dry_run(f)))
        return 0
    dest_root = args.backup.expanduser() / dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    failed, commit = [], {}
    for f in folders:
        print(f"{f}")
        ok, tracked = migrate(f, dest_root, print)
        if not ok:
            failed.append(f)
        for t in tracked:
            commit.setdefault(str(repo_of(f)), []).append(t)
    print(f"\nbackup: {dest_root}")
    for repo, paths in commit.items():
        print(f"commit in {repo}: deleted {len(paths)} tracked old inbox file(s); add INBOX.md if it should be tracked")
    if failed:
        print("stopped (nothing deleted there): " + ", ".join(map(str, failed)))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
