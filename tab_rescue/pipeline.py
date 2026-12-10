"""The write steps, shared by the CLI and the review server: check decisions, apply, verify.

Every real apply is preceded by an automatic snapshot and followed by verification, and the exact
decisions are kept in <out>/exports/decisions-<time>.json (the record of what was applied, also
usable with `tab-rescue apply FILE`).
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path

from . import reconcile, snapshot


class Rejected(ValueError):
    """The decisions do not fit the current scan; nothing was written."""


def check_decisions(inv: dict, data) -> list[dict]:
    if not isinstance(data, dict) or not isinstance(data.get("decisions"), list):
        raise Rejected("Not a decisions export. Routing feedback cannot be applied; use Export accepted in the review page.")
    if data.get("scanId") != inv["scan_id"]:
        raise Rejected("Decisions belong to a different scan. Export decisions from the current review page.")
    provenance = reconcile.sources(inv["items"])
    current = {it["id"]: it for it in inv["items"]}
    checked = []
    for d in data["decisions"]:
        it = current.get(d.get("id"))
        if not it or d.get("norm") != it["norm_url"] or d.get("url") != it["url"] or d.get("kind") != it["kind"]:
            raise Rejected("A decision does not match the current inventory. Export it again from the current page.")
        entries = provenance[it["norm_url"]]
        if d.get("source_fingerprint") and d["source_fingerprint"] != reconcile.fingerprint(entries):
            raise Rejected("Source context changed since these decisions were exported. Review and export again.")
        checked.append({**d, "sources": entries, "source_fingerprint": reconcile.fingerprint(entries)})
    return checked


def save_export(out_dir: Path, data: dict) -> Path:
    exports = out_dir / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    path = exports / f"decisions-{_dt.datetime.now().strftime('%Y%m%dT%H%M%S%f')}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def apply(out_dir: Path, inv: dict, data: dict, *, dry: bool, log, store=None, verify_after: bool = True) -> dict:
    """Apply decisions (or show what would happen). Returns counts, files and the verification summary."""
    from . import apply as ap, route as rt, verify, starsort
    decisions = check_decisions(inv, data)
    cfg = rt.load_config()
    yt = rt.yt_extract(cfg)
    ctx = rt.context(yt)
    result: dict = {"dry": dry, "decisions": len(decisions)}
    kw = dict(inbox=cfg["inbox_file"], stack=rt.stack_links(cfg), reference_folders=cfg.get("reference_folders"))
    try:   # validate first: no export record or snapshot for decisions that cannot be applied
        ap.apply(decisions, ctx, yt, out_dir, dry=True, log=lambda m: None, **kw)
    except ValueError as exc:
        raise Rejected(str(exc)) from exc
    if not dry:
        result["export"] = str(save_export(out_dir, data))
        result["snapshot"] = str(snapshot.take(out_dir, "before-apply", snapshot.firefox_profiles(inv), store))
    counts = ap.apply(decisions, ctx, yt, out_dir, dry=dry, log=log, **kw)
    result["counts"] = counts
    if dry:
        return result
    if verify_after:
        starsort.refresh(out_dir, cfg)
        v = verify.run(out_dir, ctx, yt, cfg, inv)
        result["verification"] = v["summary"]
        result["reference"] = {k: v["reference"].get(k) for k in ("mode", "expected", "present")}
    return result


def verify_now(out_dir: Path, inv: dict, log=print) -> dict:
    from . import route as rt, verify, starsort
    cfg = rt.load_config()
    yt = rt.yt_extract(cfg)
    ctx = rt.context(yt)
    if not (out_dir / "handoffs.json").exists():
        n = starsort.adopt_star_sort(out_dir, cfg)
        if n:
            log(f"  tracking {n} GitHub links already staged in star-sort")
    starsort.refresh(out_dir, cfg)
    return verify.run(out_dir, ctx, yt, cfg, inv)


def rewrite_missing(out_dir: Path, inv: dict, keys: list[str], log=print, store=None) -> dict:
    """Write verified-missing placements to their destinations again, then verify."""
    from . import apply as ap, route as rt, verify
    cfg = rt.load_config()
    yt = rt.yt_extract(cfg)
    ctx = rt.context(yt)
    placements = rt.read_json(out_dir / "verification.json").get("placements", {})
    applied = rt.read_json(out_dir / "applied.json")
    missing = [k for k in keys if placements.get(k, {}).get("status") == verify.MISSING]
    copies = [k for k in missing if k not in applied]
    if copies:   # a copy filed away from the link's primary home: apply would make it the primary
        log(f"  skipped {len(copies)} copy placement(s): re-file them on the review page, or mark them handled")
    keys = [k for k in missing if k in applied]
    if not keys:
        return {"rewritten": 0}
    snap = snapshot.take(out_dir, "before-rewrite", None, store)
    decisions = []
    for k in keys:
        a = applied[k]
        kind, _, norm = k.partition("|")
        decisions.append({**{f: a.get(f, "") for f in ap.DECISION_FIELDS}, "related_projects": a.get("related_projects", []),
                          "id": (a.get("learning_decisions") or [{}])[0].get("id") or k, "kind": kind, "norm": norm, "url": a["url"], "title": a.get("title", ""),
                          "sources": a.get("sources", []), "source_fingerprint": a.get("source_fingerprint", "")})
    counts = ap.apply(decisions, ctx, yt, out_dir, inbox=cfg["inbox_file"], log=log, stack=rt.stack_links(cfg),
                      reference_folders=cfg.get("reference_folders"), rewrite=set(keys))
    v = verify.run(out_dir, ctx, yt, cfg, inv)
    return {"rewritten": sum(counts.values()), "snapshot": str(snap), "verification": v["summary"]}
