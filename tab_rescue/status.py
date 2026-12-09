"""Where the run stands, and the one next action: shared by `tab-rescue next` and the review page.

Each step reads its own evidence (files on disk, star-sort, Firefox via verification.json); none of
them is inferred from an earlier step. Counts always name their unit:

  source rows   one tab or bookmark occurrence             links   unique normalised URLs
  routing keys  kind + normalised URL (one model answer)   placements   one decision's destination

"Review complete" (nothing left to decide) and "run complete" (everything applied, verified,
imported and handed off) are different, and both are reported.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path

from . import cleanup, starsort as hf
from .route import REPO, read_json, todo, key

LAUNCHER = "bin/tab-rescue"


def cmd(args: str) -> str:
    launcher = REPO / LAUNCHER
    home = str(Path.home())
    path = str(launcher)
    return ("~" + path[len(home):] if path.startswith(home + "/") else path) + " " + args


def _n(n: int, unit: str) -> str:
    return f"{n:,} {unit}" + ("" if n == 1 or unit.endswith("s") else "s")


def _mtime(p: Path) -> float:
    return p.stat().st_mtime if p.exists() else 0.0


def outstanding_requests(out_dir: Path, inv: dict, cache: dict) -> list[Path]:
    """Assistant routing requests exported for this scan whose response was never imported."""
    folder = out_dir / "agent-routing"
    if not folder.is_dir():
        return []
    imported = {v.get("request_id") for v in cache.values() if v.get("request_id")}
    out = []
    for manifest_path in sorted(folder.glob("*.manifest.json"), key=_mtime):
        m = read_json(manifest_path)
        rid = m.get("request_id")
        if m.get("scan_id") != inv.get("scan_id") or rid in imported or (folder / f"{rid}.previous-routes.json").exists():
            continue
        if not m.get("feedback_digest") and any(it.get("key") in cache for it in m.get("items", [])):
            continue        # superseded: those items were routed some other way
        out.append(folder / f"{rid}.request.json")
    return out


def summary(out_dir: Path, cfg: dict, inv: dict | None = None, review: dict | None = None) -> dict:
    """Every step of the run with its state (done / now / todo), detail, and action."""
    inv = inv if inv is not None else read_json(out_dir / "inventory.json")
    steps: list[dict] = []

    def add(sid, label, done, detail, action=None, blocking=True):
        steps.append({"id": sid, "label": label, "done": bool(done), "detail": detail,
                      "action": action, "blocking": blocking})

    if not inv:
        add("scan", "Scan", False, "No scan yet.", {"cmd": cmd("scan --auto")})
        return _finish(steps)
    items = inv["items"]
    tabs = sum(it["kind"] == "tab" for it in items)
    add("scan", "Scan", True, f"{_n(len(items), 'source row')} ({_n(tabs, 'tab')}, {_n(len(items) - tabs, 'bookmark')}), "
        f"scan {inv['scan_id']} on {inv.get('generated', '')[:16].replace('T', ' ')}", blocking=False)

    rec = read_json(out_dir / "reconciliation.json").get("summary", {})
    if rec:
        add("reconcile", "Reconcile", True, "Links (unique URLs): " + ", ".join(
            f"{n:,} {s.replace('-', ' ')}" for s, n in rec.items() if n), blocking=False)

    cache = read_json(out_dir / "routes.json")
    applied = read_json(out_dir / "applied.json")
    eligible = [it for it in todo(items, cache, cfg) if key(it) not in applied]
    waiting = outstanding_requests(out_dir, inv, cache)
    if waiting:
        add("route", "Route", False, f"{_n(len(eligible), 'routing key')} without a suggestion; "
            f"request {waiting[0].stem.split('.')[0]} is waiting for its response.",
            {"cmd": cmd(f"route-import {waiting[0].with_name(waiting[0].name.replace('.request.', '.response.'))} "
                        "--model-label MODEL"), "file": str(waiting[0])})
    else:
        add("route", "Route", not eligible, f"{_n(len(eligible), 'routing key')} still without a suggestion"
            if eligible else "Every eligible link has a suggestion.",
            {"cmd": cmd("route-export")} if eligible else None)

    review = review or {}
    stats = (review.get("meta") or {}).get("stats") or {}
    if not stats:
        add("review", "Review", False, "Not started on this scan.", {"cmd": cmd("review"), "ui": "review"})
    else:
        left = int(stats.get("open", 0))
        add("review", "Review", left == 0, f"{_n(left, 'source row')} left to decide"
            if left else f"Review complete: {stats.get('decided', 0):,} of {stats.get('total', 0):,} source rows decided.",
            {"ui": "review", "cmd": cmd("review")} if left else None)
    ready = int(stats.get("ready", 0)) if stats else 0
    add("apply", "Apply", stats and not ready, f"{_n(ready, 'decision')} accepted, not applied yet" if ready
        else "Nothing accepted is waiting." if stats else "Waiting for review.",
        {"ui": "apply"} if ready else None)

    verification = read_json(out_dir / "verification.json")
    current = {f"{it['kind']}|{it['norm_url']}" for it in items}
    placements = verification.get("placements", {})     # every applied link, not only this scan's
    stale = not verification or _mtime(out_dir / "applied.json") > _mtime(out_dir / "verification.json")
    missing = [v for v in placements.values() if v["status"] == "missing"]
    unchecked = sorted(current & set(applied) - set(placements))
    files = [v for v in missing if v["route"] != "reference"]
    if stale:
        add("verify", "Verify destinations", False, "Not checked since the last apply." if verification
            else "Destinations have never been checked.", {"cmd": cmd("verify"), "ui": "verify"})
    else:
        ok = sum(v["status"] in ("verified", "handled", "not-required", "kept") for v in placements.values())
        add("verify", "Verify destinations", not files and not unchecked,
            f"{ok:,} of {len(placements):,} placements verified or not needed"
            + (f"; {len(files)} missing from their files" if files else "")
            + (f"; {len(unchecked)} unchecked" if unchecked else ""),
            {"ui": "verify", "cmd": cmd("verify --missing"),
             "missing": [{"key": k, **v} for k, v in placements.items()
                         if v["status"] == "missing" and v["route"] != "reference"][:2000]}
            if files or unchecked else None)

    plan = verification.get("reference") or {}
    mode = plan.get("mode")
    if not plan or stale:
        add("bookmarks", "Import bookmarks", False, "Checked together with destinations.", None)
    elif mode == "in-sync":
        add("bookmarks", "Import bookmarks", True, f"All {plan['expected']:,} Reference placements are in Firefox"
            + (f" ({len(plan['duplicates'])} duplicate copies there; harmless)" if plan.get("duplicates") else "") + ".")
    else:
        add("bookmarks", "Import bookmarks", False, _reference_detail(plan),
            {"ui": "bookmarks", "mode": mode, "file": plan.get("file") or plan.get("full_file"),
             "missing": plan.get("missing", [])[:50]})

    handoffs = hf.load(out_dir)
    pending = hf.pending(handoffs)
    staged = sum(h["status"] in (hf.STAGED, hf.STARRED) for h in handoffs["github"].values())
    add("github", "GitHub to star-sort", not pending,
        f"{_n(len(pending), 'link')} exported but not in star-sort's intake" if pending
        else f"{_n(staged, 'link')} in star-sort" if staged else "No GitHub handoffs.",
        {"ui": "github", "cmd": f"python3 {hf.star_sort_root(cfg)}/star_sort.py --intake "
         f"{next(iter(pending.values()))['file']}"} if pending else None)

    c = cleanup.counts(items, applied, verification, handoffs, inv.get("sources"), inv.get("previous_items"), cfg)
    add("cleanup", "Cleanup", False, f"{c['eligible']:,} of {_n(c['total'], 'source row')} can be removed from the browser",
        {"ui": "cleanup", "blocked": c["blocked"]}, blocking=False)
    out = _finish(steps)
    out["cleanup"] = c
    out["scan_id"] = inv["scan_id"]
    return out


def _reference_detail(plan: dict) -> str:
    mode, missing = plan.get("mode"), len(plan.get("missing", []))
    if mode == "unreadable":
        return "Firefox bookmarks could not be read; set firefox_profile in tab-rescue.toml."
    if mode == "replace":
        return f"None of the {plan['expected']:,} Reference placements are in Firefox yet: import the full file."
    if mode == "by-hand":
        return f"{missing} of {plan['expected']:,} Reference placements missing: add or move them by hand."
    return (f"{missing:,} of {plan['expected']:,} Reference placements missing: import reference-missing.html "
            "(only those), then move its folders into your existing shelves.")


def _finish(steps: list[dict]) -> dict:
    blocking = [s for s in steps if s["blocking"]]
    nxt = next((s for s in blocking if not s["done"]), None)
    for s in steps:
        s["state"] = "done" if s["done"] else "now" if s is nxt else "todo"
    review = next((s for s in steps if s["id"] == "review"), None)
    return {"checked": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "steps": steps, "next": nxt,
            "review_complete": bool(review and review["done"]),
            "run_complete": nxt is None}


def render(s: dict) -> list[str]:
    mark = {"done": "✓", "now": "→", "todo": "·"}
    out = []
    for st in s["steps"]:
        out.append(f" {mark[st['state']]} {st['label']:<20} {st['detail']}")
    out.append("")
    out.append(f"Review complete: {'yes' if s['review_complete'] else 'no'}    "
               f"Run complete: {'yes' if s['run_complete'] else 'no'}")
    nxt = s["next"]
    if nxt:
        act = nxt.get("action") or {}
        out.append(f"Next: {nxt['label']}. " + (f"Run: {act['cmd']}" if act.get("cmd") else nxt["detail"]))
        if act.get("ui") and act.get("cmd") != cmd("review"):
            out.append(f"      (or in the review page: {cmd('review')})")
    else:
        out.append("Nothing left to do for this run. Cleanup is yours: the page lists what is safe to remove.")
    return out
