"""Reconcile link identity while retaining every source's context."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict


def sources(items: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for it in items:
        entry = {k: it.get(k, "") for k in
                 ("kind", "browser", "profile", "profile_path", "url", "title", "folder", "group", "window")}
        if entry not in grouped[it["norm_url"]]:
            grouped[it["norm_url"]].append(entry)
    return {norm: sorted(entries, key=lambda e: json.dumps(e, sort_keys=True))
            for norm, entries in grouped.items()}


# A tab's page title and its window change without the person doing anything (a page retitles itself, a tab
# is dragged to another window), so they are kept as context but are not part of a tab's identity.
VOLATILE_TAB_FIELDS = ("title", "window")


def identity(entry: dict) -> dict:
    """The part of a source entry that decides whether its context changed."""
    if entry.get("kind") == "tab":
        return {k: v for k, v in entry.items() if k not in VOLATILE_TAB_FIELDS}
    return entry


def _digest(entries: list[dict]) -> str:
    return hashlib.sha256(json.dumps(entries, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def fingerprint(entries: list[dict]) -> str:
    unique = {json.dumps(identity(e), sort_keys=True, ensure_ascii=False) for e in entries}
    return _digest([json.loads(u) for u in sorted(unique)])


def content_fingerprint(entries: list[dict]) -> str:
    """Every field, tab titles and windows included. For packets a model has read (the title was part of
    its prompt), and the form records had before tab titles and windows were left out."""
    return _digest(entries)


def matches(entries: list[dict], recorded: str | None) -> bool:
    """True when a recorded fingerprint (identity or older full-content form) still describes these entries."""
    return recorded in (fingerprint(entries), content_fingerprint(entries))


def same_sources(current: list[dict], previous: list[dict]) -> bool:
    include_paths = all(entry.get("profile_path") for entry in previous)
    def comparable(entries):
        return {json.dumps({k: v for k, v in identity(entry).items() if include_paths or k != "profile_path"},
                           sort_keys=True)
                for entry in entries}
    return comparable(current) == comparable(previous)


def _by_norm(records: dict) -> dict[str, dict]:
    """Group "kind|norm_url" keyed records by norm_url, so each link looks up only its own (was O(links × records))."""
    grouped: dict[str, dict] = defaultdict(dict)
    for k, v in records.items():
        grouped[k.partition("|")[2]][k] = v
    return grouped


def build(items: list[dict], previous: list[dict], routes: dict, applied: dict) -> dict:
    current, old = sources(items), sources(previous)
    applied_by_norm, routes_by_norm = _by_norm(applied), _by_norm(routes)
    links = {}
    for norm, entries in current.items():
        decisions = applied_by_norm.get(norm, {})
        proposals = routes_by_norm.get(norm, {})
        recorded = [v["source_fingerprint"] for v in [*decisions.values(), *proposals.values()]
                    if v.get("source_fingerprint")]
        changed = (norm in old and not same_sources(entries, old[norm])) or any(not matches(entries, f) for f in recorded)
        status = ("changed-context" if changed else "previously-handled" if decisions else
                  "previously-proposed" if proposals else "seen-untriaged" if norm in old else "new")
        links[norm] = {"status": status, "sources": entries, "source_fingerprint": fingerprint(entries),
                       "context_comparable": norm in old or bool(recorded), "previous_decisions": decisions,
                       "previous_proposals": proposals, "destination_verified": False}
    return {"links": links,
            "absent_since_previous_scan": sorted(old.keys() - current.keys()),
            "previously_handled_not_present": {k: v for k, v in applied.items() if k.partition("|")[2] not in current},
            "summary": {status: sum(v["status"] == status for v in links.values()) for status in
                        ("new", "seen-untriaged", "previously-proposed", "previously-handled", "changed-context")}}
