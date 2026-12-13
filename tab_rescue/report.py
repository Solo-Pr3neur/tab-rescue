"""Write inventory.json and the self-contained review.html."""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import shutil
from pathlib import Path

from . import reconcile, learning
from .apply import DECISION_FIELDS, decision_details
from .model import Item, KIND_TAB
from .route import REPO, key, load_config, read_json, suggestions

TEMPLATE = Path(__file__).with_name("review_template.html")
MARKER = "/*__TAB_RESCUE_DATA__*/null"


def scan_id(items: list[Item]) -> str:
    h = hashlib.sha1()
    for it in sorted(items, key=lambda it: it.id):
        context = {k: getattr(it, k) for k in ("id", "title", "folder", "group", "pinned", "profile_path")}
        h.update(json.dumps(context, sort_keys=True, ensure_ascii=False).encode())
    return h.hexdigest()[:10]


def _as_dict(it) -> dict:
    return it.to_dict() if isinstance(it, Item) else it


def compact_suggestion(sg: dict | None) -> dict | None:
    if not sg:
        return None
    d = {"r": sg["route"]}
    for k, short in (("target", "t"), ("field", "f"), ("mode", "m"), ("bridge_to", "b"), ("next_step", "x"),
                     ("why", "y"), ("one_liner", "o"), ("category", "g")):
        if sg.get(k):
            d[short] = sg[k]
    if sg.get("noise"):
        d["z"] = 1
    if sg.get("related_projects"):
        d["related_projects"] = sg["related_projects"]
    if sg.get("model"):
        d["model"] = sg["model"]
    return d


def compact_item(it, sg: dict | None = None, applied: dict | None = None, ex: dict | None = None) -> dict:
    it = _as_dict(it)
    d = {
        "i": it["id"], "u": it["url"], "t": it["title"], "h": it["host"], "n": it["norm_url"],
        "k": "t" if it["kind"] == KIND_TAB else "b", "br": it["browser"], "pr": it["profile"], "w": it["window"],
        "c": it["cluster"], "r": it["rec"], "y": it["reason"],
    }
    if it.get("profile_path"):
        d["pp"] = it["profile_path"]
    for src, dst in (("folder", "f"), ("group", "g")):
        if it.get(src):
            d[dst] = it[src]
    if it.get("dup_group"):
        d["dg"] = it["dup_group"]
        d["dp"] = 1 if it["dup_primary"] else 0
        d["ds"] = it["dup_size"]
    if it.get("temp_reasons"):
        d["tm"] = it["temp_reasons"]
    if it.get("stale_days") is not None:
        d["sd"] = it["stale_days"]
    if it.get("bookmarked"):
        d["bm"] = 1
    if it.get("pinned"):
        d["pin"] = 1
    sg = compact_suggestion(sg)
    if sg:
        d["s"] = sg
    if ex and it["id"] in ex:
        d["ex"] = ex[it["id"]]
    ap = (applied or {}).get(key(it))
    if ap:
        selected = next((v for v in ap.get("learning_decisions", []) if v["id"] == it["id"]),
                        (ap.get("copies") or {}).get(it["id"]) or (ap.get("copies") or {}).get("*"))
        ambiguous = selected is None and len({
            json.dumps(decision_details(v), sort_keys=True) for v in ap.get("learning_decisions", [])
        }) > 1
        if selected:
            ap = {**ap, **selected, **decision_details(selected)}
        d["ap"] = {"r": ap["route"], "t": ap.get("target", ""), "f": ap.get("field", ""),
                   "source_fingerprint": ap.get("source_fingerprint", ""),
                   "decision": {k: ap[k] for k in DECISION_FIELDS if k in ap}}
        if ambiguous:
            d["ap"]["review_required"] = "Several earlier learning choices match this URL; choose for this new copy."
        else:
            d["ap"]["choice"] = compact_suggestion(ap)
    return d


def build_payload(items, clusters: list[dict], summary: dict, method: str, sid: str,
                  routes: dict | None = None, applied: dict | None = None, ctx=None, cfg: dict | None = None,
                  ex: dict | None = None, reconciliation: dict | None = None) -> dict:
    items = [_as_dict(it) for it in items]
    sgs = suggestions(items, routes or {}, cfg, ctx)
    rec = reconciliation or reconcile.build(items, [], routes or {}, applied or {})
    compact = []
    for it, sg in zip(items, sgs):
        if sg is None and key(it) in (applied or {}):
            sg = applied[key(it)]
        d = compact_item(it, sg, applied, ex)
        d["reconciliation"] = rec["links"][it["norm_url"]]
        compact.append(d)
    return {
        "scanId": sid,
        "generated": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "method": method,
        "summary": summary,
        "clusters": clusters,
        "ctx": ctx_payload(ctx),
        "referenceFolders": (cfg if cfg is not None else load_config()).get("reference_folders", {}),
        "learningSubjects": learning.SUBJECT_PARENTS,
        "cmd": apply_command(),
        "reconciliation": rec["summary"],
        "items": compact,
    }


def safe_json_for_html(obj) -> str:
    """JSON that can sit inside <script> without any chance of closing it."""
    s = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return (s.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
             .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def render_html(payload: dict) -> str:
    tpl = TEMPLATE.read_text(encoding="utf-8")
    if MARKER not in tpl:
        raise RuntimeError("template marker missing")
    return tpl.replace(MARKER, safe_json_for_html(payload), 1)


def ctx_payload(ctx) -> dict:
    """What the page needs to offer every destination in its "Move to" menu."""
    if ctx is None:
        return {}
    if isinstance(ctx, dict):
        return ctx
    return {"projects": [{"id": p["id"], "label": p["label"]} for p in ctx.projects],
            "modules": ctx.modules, "fields": ctx.fields, "backlog": ctx.backlog,
            "areas": {n: bool(u) for n, u in getattr(ctx, "areas", {}).items()}}


def apply_command() -> str:
    """The apply command as the person types it, from any folder."""
    launcher = REPO / "bin" / "tab-rescue"
    home = str(Path.home())
    path = str(launcher)
    return ("~" + path[len(home):] if path.startswith(home + "/") else path) + " apply"


def export_files(out_dir: Path | None = None) -> list[Path]:
    """Exported decisions, oldest first: the browser's downloads and, with ``out_dir``, the review server's
    <out>/exports/decisions-*.json (the server saves them there when you apply from the page)."""
    files = list((Path.home() / "Downloads").glob("tab-rescue-decisions*.json"))
    if out_dir is not None:
        files += (Path(out_dir) / "exports").glob("decisions-*.json")
    return sorted(files, key=lambda p: p.stat().st_mtime)


def last_export(sid: str, out_dir: Path | None = None) -> dict:
    """id -> "route|target|field" from the newest exported decisions of this scan.

    The page compares it with the current proposal: an item accepted before the proposal changed
    (a re-route, a merged field) is asked again instead of being exported silently.
    Looks in ~/Downloads and, with ``out_dir``, in the server's export folder; the newest file wins."""
    files = export_files(out_dir)
    for f in reversed(files):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("scanId") != sid:
            continue
        return {d["id"]: proposal_signature(d)
                for d in data.get("decisions", []) if d.get("id") and d.get("why") != "moved by hand"}
    return {}


def proposal_signature(d: dict) -> str:
    extra = [d.get(k) or "" for k in ("mode", "bridge_to", "next_step", "one_liner")]
    extra.append(sorted(set(d.get("related_projects") or [])))
    return (f"{d.get('route', '')}|{d.get('target', '')}|{d.get('field', '')}|"
            + json.dumps(extra, ensure_ascii=False, separators=(",", ":")))


def write_outputs(out_dir: Path, items: list[Item], clusters: list[dict], summary: dict,
                  method: str, sources: list[dict], ctx=None) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    old_path = out_dir / "inventory.json"
    previous = json.loads(old_path.read_text(encoding="utf-8")) if old_path.exists() else {}
    if previous:
        archive = out_dir / "history" / _dt.datetime.now().astimezone().strftime("%Y%m%dT%H%M%S%f%z")
        archive.mkdir(parents=True)
        for name in ("inventory.json", "routes.json", "applied.json", "review.html", "reconciliation.json",
                     "reference-bookmarks.html", "youtube-playlists.md"):
            src = out_dir / name
            if src.exists():
                shutil.copyfile(src, archive / name)
    sid = scan_id(items)
    inv = {
        "scan_id": sid,
        "generated": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "cluster_method": method,
        "sources": sources,
        "summary": summary,
        "clusters": clusters,
        "items": [it.to_dict() for it in items],
        "previous_items": previous.get("items", []),
    }
    inv_path = out_dir / "inventory.json"
    inv_path.write_text(json.dumps(inv, ensure_ascii=False, indent=1), encoding="utf-8")
    return inv_path, rebuild(out_dir, ctx, inv)


def page_payload(out_dir: Path, ctx=None, inv: dict | None = None) -> dict:
    """The review page's data from inventory.json + routes.json + applied.json (+ handoffs) in ``out_dir``."""
    inv = inv or json.loads((out_dir / "inventory.json").read_text(encoding="utf-8"))
    routes, applied = read_json(out_dir / "routes.json"), read_json(out_dir / "applied.json")
    rec = reconcile.build(inv["items"], inv.get("previous_items", []), routes, applied)
    from .route import write_json
    write_json(out_dir / "reconciliation.json", rec)
    cfg = load_config()
    payload = build_payload(inv["items"], inv["clusters"], inv["summary"], inv["cluster_method"], inv["scan_id"],
                            routes, applied, ctx, cfg, last_export(inv["scan_id"], out_dir), rec)
    payload["sourceWarnings"] = [message for source in inv.get("sources", [])
                                 for message in source.get("warnings", [])]
    handoffs = (read_json(out_dir / "handoffs.json").get("github") or {})
    for item in payload["items"]:
        item["sourceWarnings"] = [message for source in inv.get("sources", [])
                                  if source["browser"] == item["br"] and source["profile"] == item["pr"]
                                  and (not item.get("pp") or source.get("path") == item["pp"])
                                  for message in source.get("warnings", [])]
        if item["n"] in handoffs:
            item["hs"] = handoffs[item["n"]].get("status", "")
    payload["shelves"] = sorted(set((cfg.get("reference_folders") or {}).values()))
    from . import cleanup
    verification = read_json(out_dir / "verification.json")
    by_id = {it["id"]: (ok, why) for it, ok, why in cleanup.evaluate(
        inv["items"], applied, verification, {"github": handoffs}, inv.get("sources", []),
        inv.get("previous_items", []), cfg)}
    for item in payload["items"]:
        ok, why = by_id[item["i"]]
        item["cl"] = [1 if ok else 0, why]
    return payload


def rebuild(out_dir: Path, ctx=None, inv: dict | None = None) -> Path:
    """(Re)write review.html (the offline copy; `tab-rescue review` serves a live one)."""
    html_path = out_dir / "review.html"
    html_path.write_text(render_html(page_payload(out_dir, ctx, inv)), encoding="utf-8")
    return html_path
