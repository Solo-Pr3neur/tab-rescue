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


def fingerprint(entries: list[dict]) -> str:
    return hashlib.sha256(json.dumps(entries, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def same_sources(current: list[dict], previous: list[dict]) -> bool:
    include_paths = all(entry.get("profile_path") for entry in previous)
    def comparable(entries):
        return {json.dumps({k: v for k, v in entry.items() if include_paths or k != "profile_path"}, sort_keys=True)
                for entry in entries}
    return comparable(current) == comparable(previous)


def build(items: list[dict], previous: list[dict], routes: dict, applied: dict) -> dict:
    current, old = sources(items), sources(previous)
    links = {}
    for norm, entries in current.items():
        decisions = {k: v for k, v in applied.items() if k.partition("|")[2] == norm}
        proposals = {k: v for k, v in routes.items() if k.partition("|")[2] == norm}
        recorded = [v["source_fingerprint"] for v in [*decisions.values(), *proposals.values()]
                    if v.get("source_fingerprint")]
        changed = (norm in old and not same_sources(entries, old[norm])) or any(fingerprint(entries) != f for f in recorded)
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
