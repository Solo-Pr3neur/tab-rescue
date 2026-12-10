"""One INBOX.md per project folder, one `## <Source>` section per tool that writes to it.

    # Inbox

    One section per source, newest first in each. ...

    ## Tabs          written by tab-rescue
    ## YouTube       written by yt-extract

A section runs from its `## ` heading to the next `## ` heading outside a code fence. Every write
touches only its own section: the preamble and other sections stay byte for byte. Writes hold an
flock on the folder (no lock file) and replace the file atomically, so two tools writing at the
same moment lose nothing.

Shared code, kept as identical copies: the canonical one is tab-rescue's tab_rescue/inbox_md.py,
the copy is yt-extract's yt_extract/inbox_md.py. Change both, and keep tests/test_inbox_md.py
identical too. Standard library only.
"""
from __future__ import annotations

import fcntl
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

FILENAME = "INBOX.md"
HEADER = ("# Inbox\n\nOne section per source, newest first in each. Written by tab-rescue and yt-extract; "
          "tick or delete an entry when it is done.\n")


@contextmanager
def _locked(folder: Path):
    fd = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)   # closing releases the lock


def _write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        if path.exists():
            os.chmod(tmp, path.stat().st_mode & 0o7777)
        else:
            os.chmod(tmp, 0o666 & ~_umask())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _umask() -> int:
    mask = os.umask(0)
    os.umask(mask)
    return mask


def _headings(lines: list[str]) -> list[tuple[int, str]]:
    """(line index, section name) of every `## ` heading outside a code fence."""
    out, fence = [], ""
    for i, line in enumerate(lines):
        s = line.lstrip()
        if fence:
            if s.startswith(fence):
                fence = ""
            continue
        if s.startswith("```") or s.startswith("~~~"):
            fence = s[:3]
        elif line.startswith("## "):
            out.append((i, line[3:].strip()))
    return out


def _span(lines: list[str], section: str) -> tuple[int, int] | None:
    """[heading, end) of the section, or None."""
    hs = _headings(lines)
    for n, (i, name) in enumerate(hs):
        if name == section:
            return i, hs[n + 1][0] if n + 1 < len(hs) else len(lines)
    return None


def _read_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else HEADER.splitlines()


def _join(lines: list[str]) -> str:
    return "\n".join(lines).rstrip("\n") + "\n"


def add_entries(path: Path, section: str, lines: list[str], *, intro: str, order: str = "top") -> None:
    """Put lines into `## section` of path, creating the file or the section if missing.

    order="top": newest first, right under the section's intro paragraph.
    order="bottom": after the section's last line (for older entries, e.g. a migration)."""
    if order not in ("top", "bottom"):
        raise ValueError(f"order must be top or bottom, not {order!r}")
    if not lines:
        return
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _locked(path.parent):
        doc = _read_lines(path)
        span = _span(doc, section)
        if span is None:
            while doc and not doc[-1].strip():
                doc.pop()
            doc += ["", f"## {section}", "", intro, "", *lines]
        else:
            start, end = span
            body_end = end
            while body_end > start + 1 and not doc[body_end - 1].strip():
                body_end -= 1
            if order == "bottom":
                at = body_end
            else:
                at = start + 1
                while at < body_end and not doc[at].strip():
                    at += 1
                if at < body_end and not doc[at].lstrip().startswith(("- ", "* ", "+ ")):
                    while at < body_end and doc[at].strip():   # skip the intro paragraph
                        at += 1
                    while at < body_end and not doc[at].strip():
                        at += 1
            new = list(lines)
            has_entries = any(l.lstrip().startswith(("- ", "* ", "+ ")) for l in doc[start + 1:body_end])
            if at == body_end and not has_entries:   # only a heading or intro so far
                new = ["", *new]
            doc[at:at] = new
            nxt = end + len(new)
            if nxt < len(doc) and doc[nxt - 1].strip():   # keep a blank line before the next heading
                doc.insert(nxt, "")
        _write(path, _join(doc))


def section_text(path: Path, section: str) -> str:
    """The section's body without its heading and surrounding blank lines ("" if missing)."""
    path = Path(path)
    if not path.exists():
        return ""
    doc = path.read_text(encoding="utf-8").splitlines()
    span = _span(doc, section)
    if span is None:
        return ""
    body = doc[span[0] + 1:span[1]]
    while body and not body[0].strip():
        body.pop(0)
    while body and not body[-1].strip():
        body.pop()
    return "\n".join(body) + "\n" if body else ""


def remove_entry(path: Path, section: str, needle: str, marker: str = "") -> bool:
    """Remove the first checklist entry (and its indented lines) in the section containing needle and marker."""
    path = Path(path)
    if not path.exists():
        return False
    with _locked(path.parent):
        doc = path.read_text(encoding="utf-8").splitlines()
        span = _span(doc, section)
        if span is None:
            return False
        i, end = span[0] + 1, span[1]
        while i < end:
            if doc[i].startswith("- ["):
                j = i + 1
                while j < end and doc[j].startswith("  "):
                    j += 1
                block = "\n".join(doc[i:j])
                if needle in block and marker in block:
                    del doc[i:j]
                    _write(path, _join(doc))
                    return True
                i = j
            else:
                i += 1
    return False


def ensure_excluded(repo: Path, name: str = FILENAME) -> None:
    """Keep name out of the repo's git (client repos) via .git/info/exclude; no-op outside a git repo."""
    ex = Path(repo) / ".git" / "info" / "exclude"
    if not ex.parent.is_dir():
        if (Path(repo) / ".git").is_dir():
            ex.parent.mkdir()
        else:
            return
    old = ex.read_text(encoding="utf-8") if ex.exists() else ""
    if name not in old.split("\n"):
        ex.write_text(old.rstrip("\n") + ("\n" if old else "") + f"{name}\n", encoding="utf-8")
