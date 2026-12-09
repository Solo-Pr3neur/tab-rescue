"""Linked learning seeds, not curricula: one resource record and non-owning indexes."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

SUBJECT_PARENTS = {
    "Web Fundamentals": "Computer Science",
    "Software Craft": "Computer Science",
    "Software Architecture": "Computer Science",
    "AI Engineering": "Computer Science",
}
START = "<!-- tab-rescue:learning:start -->"
END = "<!-- tab-rescue:learning:end -->"


def record_id(norm: str) -> str:
    return hashlib.sha256(norm.encode()).hexdigest()[:24]


def subjects(entries: list[dict]) -> list[str]:
    fields = {d.get("field") or "Unfiled" for d in entries}
    fields.update(d["bridge_to"] for d in entries if d.get("bridge_to"))
    return sorted(fields | {SUBJECT_PARENTS[f] for f in fields if f in SUBJECT_PARENTS})


def write_record(vault: Path, norm: str, entries: list[dict], link, where) -> Path:
    path = vault / "Knowledge" / "Learning" / f"{record_id(norm)}.md"
    activities = [a for a, r in (("understand", "learn"), ("practise", "practice"))
                  if any(d["route"] == r for d in entries)]
    managed = [START, "## Resource and filing", "",
               f"Subjects: {', '.join(subjects(entries))}",
               f"Activities: {', '.join(activities)}", "",
               "## Resources", ""]
    managed.extend(dict.fromkeys(f"- {link(d.get('title', ''), d['url'])}" for d in entries))
    for d in entries:
        if d.get("mode"):
            managed.append(f"- Filing context: {d.get('field') or 'Unfiled'} · {d['mode']}" +
                           (f" → {d['bridge_to']}" if d.get("bridge_to") else ""))
    for label, route in (("Understand", "learn"), ("Practise", "practice")):
        steps = list(dict.fromkeys(d.get("next_step", "").strip() for d in entries if d["route"] == route))
        managed.extend(["", f"### {label}", ""])
        managed.extend(f"- [ ] {step}" for step in steps if step)
        if not any(steps):
            managed.append("No specific activity supplied." if route in {d["route"] for d in entries}
                           else "No activity proposed yet.")
    notes = list(dict.fromkeys(d["note"] for d in entries if d.get("note")))
    if notes:
        managed.extend(["", "### Filing notes", "", *[f"- {note}" for note in notes]])
    related = sorted({p for d in entries for p in d.get("related_projects", [])})
    if related:
        managed.extend(["", "Also relevant to: " + ", ".join(related)])
    managed.extend(["", "### Source context", ""])
    managed.extend(dict.fromkeys(f"- {where(d)}" for d in entries))
    managed.extend(["", END])
    block = "\n".join(managed)
    if path.exists():
        old = path.read_text(encoding="utf-8")
        if old.count(START) != 1 or old.count(END) != 1 or old.index(END) < old.index(START):
            raise ValueError(f"Learning record has missing or ambiguous managed markers: {path}")
        # Preserve completed exercises while updating only the generated resource section.
        completed = {line[6:] for line in old.splitlines() if line.startswith("- [x] ")}
        block = "\n".join("- [x] " + line[6:] if line.startswith("- [ ] ") and line[6:] in completed
                          else line for line in block.splitlines())
        text = old[:old.index(START)] + block + old[old.index(END) + len(END):]
    else:
        title = " ".join((entries[0].get("title") or entries[0]["url"]).split())
        text = ("---\ntype: learning-seed\nstatus: queued\nresource: " + json.dumps(norm, ensure_ascii=False) +
                "\n---\n\n# " + title + "\n\n" + block +
                "\n\n## Learning question\n\n## Prerequisites and related concepts\n\n"
                "Not assessed yet.\n\n## Results and remaining questions\n\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def link_index(path: Path, title: str, links: list[str]) -> None:
    """Append missing links only; legacy content and checkboxes remain untouched."""
    old = path.read_text(encoding="utf-8") if path.exists() else f"# {title}\n\nLinks to learning records; track activities and results in the record itself.\n"
    missing = list(dict.fromkeys(s for s in links if s.split("|", 1)[0] + "|" not in old))
    if missing:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(old.rstrip() + "\n\n" + "\n".join(missing) + "\n", encoding="utf-8")
