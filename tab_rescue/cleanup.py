"""Which browser sources (tabs, bookmarks) may be removed: derived from evidence, never stored.

Three separate records feed it, each about a different thing:

  decisions    applied.json        what the person chose for a link (kind + normalised URL)
  placements   verification.json   whether that choice is actually present at its destination
  sources      inventory.json      each tab/bookmark occurrence, with its own protections
  handoffs     handoffs.json       GitHub links still on their way to star-sort

A source is eligible only when its decision is current for this source's context and its placement
is verified (or the decision is an explicit drop), and nothing protects the source itself (pinned,
kept-open workspace, unreadable browser data, pending handoff). The answer is recomputed every time.
tab-rescue never removes anything from a browser; this only says what is safe for you to remove.
"""

from __future__ import annotations

from collections import defaultdict

from . import reconcile
from .route import is_self, kept_open, reference_target

ROOT_FOLDERS = {"Bookmarks Toolbar", "Bookmarks Menu", "Other Bookmarks", "Mobile Bookmarks", "Bookmarks Bar",
                "Other bookmarks", "Mobile bookmarks", "(top level)"}


def _warned(it: dict, sources: list[dict]) -> bool:
    return any(s.get("warnings") and s["browser"] == it.get("browser") and s["profile"] == it.get("profile")
               and (not it.get("profile_path") or s.get("path") == it["profile_path"]) for s in sources)


def source_status(it: dict, applied: dict, contexts: dict, placements: dict, pending: dict,
                  sources: list[dict], cfg: dict | None = None) -> tuple[bool, str]:
    """(eligible, reason) for one tab or bookmark."""
    from .verify import shelf_matches
    k = f"{it['kind']}|{it['norm_url']}"
    if it["kind"] == "tab" and (it.get("pinned") or is_self(it) or kept_open(it, cfg)):
        return False, "stays open"
    if _warned(it, sources):
        return False, "browser data read with warnings"
    primary = applied.get(k)
    if not primary:
        return False, "no applied decision"
    copies = primary.get("copies") or {}
    cid = it.get("id") if it.get("id") in copies else "*" if "*" in copies else None
    decision = {**primary, **(copies.get(cid) or {})}
    pkey = k if (decision.get("route"), decision.get("target")) == (primary.get("route"), primary.get("target")) \
        else f"{k}#{cid}"
    if decision.get("route") == "keep":
        return False, "stays open"
    target = decision.get("target", "")
    if decision.get("route") == "reference":
        target = reference_target(target or "Reference", (cfg or {}).get("reference_folders"))
        if it["kind"] == "bookmark" and shelf_matches(it.get("folder", ""), target):
            return False, "this bookmark is the destination"
    context = contexts.get(it["norm_url"], {})
    if context.get("status") == "changed-context" and decision.get("source_fingerprint") != context.get("source_fingerprint"):
        return False, "moved since the decision"
    if it["norm_url"] in pending:
        return False, "GitHub handoff not in star-sort yet"
    if decision.get("route") == "drop":
        return True, "explicit drop"
    placement = placements.get(pkey)
    if not placement or placement.get("route") != decision.get("route") or placement.get("target", "") != target:
        return False, "destination not verified yet"
    if placement["status"] not in ("verified", "handled"):
        return False, "destination missing" if placement["status"] == "missing" else "destination cannot be checked"
    return True, "destination verified"


def evaluate(items: list[dict], applied: dict, verification: dict | None = None, handoffs: dict | None = None,
             sources: list[dict] | None = None, previous_items: list[dict] | None = None,
             cfg: dict | None = None) -> list[tuple[dict, bool, str]]:
    from .starsort import pending as pending_handoffs
    contexts = reconcile.build(items, previous_items or [], {}, applied)["links"]
    placements = (verification or {}).get("placements", {})
    pending = pending_handoffs(handoffs or {})
    return [(it, *source_status(it, applied, contexts, placements, pending, sources or [], cfg)) for it in items]


def plan(items: list[dict], applied: dict, sources: list[dict] | None = None, previous_items: list[dict] | None = None,
         verification: dict | None = None, handoffs: dict | None = None, cfg: dict | None = None) -> list[str]:
    """Human-readable cleanup checks per tab group and bookmark folder. Never an instruction to delete."""
    rows = evaluate(items, applied, verification, handoffs, sources, previous_items, cfg)
    tabs: dict[str, list] = defaultdict(list)
    bms: dict[str, list] = defaultdict(list)
    for it, ok, why in rows:
        (tabs[it.get("group") or "(no group)"] if it["kind"] == "tab" else bms[it.get("folder") or "(top level)"]).append((ok, why))
    out = ["Cleanup checks (derived from verified destinations; tab-rescue never removes anything):"]
    if not verification:
        out.append("No verification yet: run `tab-rescue verify`. Until then only explicit drops count as ready.")
    if any(s.get("warnings") for s in sources or []):
        out.append("Browser data read with warnings blocks cleanup for that profile. Resolve it and scan again.")

    def blockers(rs):
        counts: dict[str, int] = defaultdict(int)
        for ok, why in rs:
            if not ok:
                counts[why] += 1
        return ", ".join(f"{n} {why}" for why, n in sorted(counts.items(), key=lambda x: -x[1]))

    out.append("Open tabs by group:")
    for g in sorted(tabs, key=lambda g: -len(tabs[g])):
        n, s = len(tabs[g]), sum(ok for ok, _ in tabs[g])
        out.append(f"  {'ready  ' if s == n else 'blocked'}  {g}: {s}/{n} tabs" + ("" if s == n else f" ({blockers(tabs[g])})"))
    ready = [f for f in bms if all(ok for ok, _ in bms[f])]
    out.append(f"Bookmark folders whose bookmarks are all verified or dropped: {len(ready)} of {len(bms)}")
    for f in sorted(ready):
        note = ""
        if f in ROOT_FOLDERS:
            note = "  (built-in folder: remove only its loose bookmarks)"
        elif any(g.startswith(f + " / ") and g not in ready for g in bms):
            note = "  (its own bookmarks only: a subfolder is still blocked)"
        out.append(f"  ready    {f}: {len(bms[f])} bookmarks{note}")
    return out


def counts(items, applied, verification=None, handoffs=None, sources=None, previous_items=None, cfg=None) -> dict:
    rows = evaluate(items, applied, verification, handoffs, sources, previous_items, cfg)
    why: dict[str, int] = defaultdict(int)
    for _, ok, reason in rows:
        if not ok:
            why[reason] += 1
    return {"eligible": sum(ok for _, ok, _ in rows), "total": len(rows), "blocked": dict(why)}
