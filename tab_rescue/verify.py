"""Check that every applied decision actually arrived at its destination.

The applied ledger (applied.json) records what tab-rescue *wrote*; it is not proof that the link is
still there, or that a bookmark file was imported. This module reads the destinations themselves:

  project / Venture OS / backlog inboxes  the exact link is in the inbox file
  learn / practice                        the learning record exists and contains the link
  idea intake                             the idea is in yt-extract's queue or already sent
  video                                   the URL is in yt-extract's area queue (else: unverifiable,
                                          the queue is consumed when yt-extract processes it)
  reference                               Firefox has a bookmark with the exact URL in a folder
                                          that ends with the expected shelf ("… / Tools & Resources")
  drop / keep                             nothing to check

Results go to <out>/verification.json, one record per decision key, plus a Reference sync plan
(missing placements, duplicate copies) that decides how the bookmark file should be imported.
Nothing here writes to a destination or a browser profile.
"""

from __future__ import annotations

import datetime as _dt
from collections import Counter
from pathlib import Path

from . import firefox, inbox_md, learning
from .route import read_json, write_json, reference_target, stack_links

ROOT_FOLDER = "tab-rescue reference"   # the top folder reference-bookmarks.html creates on import
HAND_LIMIT = 15                        # this few missing bookmarks: add them by hand, no import file

VERIFIED, MISSING, NOT_REQUIRED, KEPT, UNVERIFIABLE = "verified", "missing", "not-required", "kept", "unverifiable"
HANDLED = "handled"     # missing from its file, and the person said they dealt with it (done, then removed)
ARRIVED = (VERIFIED, HANDLED)
ACK_FILE = "handled.json"
LEGACY_INBOX = "TAB-INBOX.md"   # before the INBOX.md migration: still read, never written


def md_url(url: str) -> str:
    """The URL as apply writes it into a Markdown link."""
    return url.replace(" ", "%20").replace(")", "%29")


def _contains(path: Path, url: str, inbox: str = inbox_md.FILENAME) -> bool:
    try:
        text = (inbox_md.section_text(path, "Tabs") if path.name == inbox and path.name != LEGACY_INBOX
                else path.read_text(encoding="utf-8"))
    except OSError:
        return False
    return md_url(url) in text or url in text


def _inboxes(folder: Path, inbox: str) -> list[Path]:
    """The inbox file, plus the pre-migration TAB-INBOX.md while it still exists."""
    legacy = folder / LEGACY_INBOX
    return [folder / inbox] + ([legacy] if legacy.exists() and inbox != LEGACY_INBOX else [])


def _is_repo(p: Path) -> bool:
    return (p / ".git").exists() and p.resolve() != Path.home().resolve()


def destination_files(d: dict, ctx, yt, inbox: str = inbox_md.FILENAME) -> list[Path]:
    """Where apply writes a decision (the same rules as apply.apply). Empty for routes without a file."""
    route, target = d.get("route"), d.get("target") or ""
    safe = yt.render.safe
    vault = Path(ctx.vault)
    if route == "integrate":
        project = next((p for p in ctx.projects if p["id"] == target), None)
        if project is None:
            return []
        return _inboxes(project["path"], inbox) if _is_repo(project["path"]) else [vault / "Next" / f"{safe('Dev - ' + target)}.md"]
    if route == "backlog":
        return [vault / "Next" / f"{safe('Dev - Backlog')}.md"]
    if route == "venture-os":
        sub = yt.route.MODULES.get(target, ("", None))[1]
        vos = Path(ctx.rcfg.get("venture_os", "~/Dev/projects/venture-os")).expanduser()
        folder = Path(ctx.rcfg.get("forge", "~/Dev/projects/forge")).expanduser() if target == "m2" else vos / (sub or "")
        return _inboxes(folder, inbox) if folder.is_dir() else [vault / "Next" / f"{safe('Business - ' + target)}.md"]
    if route in ("learn", "practice"):
        # The learning record, then the reading lists / practice list of runs before learning records.
        fields = {d.get("field") or "Unfiled"} | {v.get("field") or "Unfiled" for v in d.get("learning_decisions", [])}
        return [vault / "Knowledge" / "Learning" / f"{learning.record_id(d['norm'])}.md",
                *[vault / "Knowledge" / "Reading" / f"{safe(f)}.md" for f in sorted(fields)],
                vault / "Next" / f"{safe('Dev - Practice')}.md"]
    if route == "intake":
        return [Path(yt.ideas.QUEUE), Path(yt.ideas.SENT)]
    if route == "video" and getattr(yt, "root", None):
        return [Path(yt.root) / "state" / "queue" / f"{target or 'dump'}.txt"]
    return []


def shelf_matches(folder: str, shelf: str) -> bool:
    """A Firefox folder path holds a shelf when it ends with the shelf's path."""
    want = [p.strip() for p in shelf.split("/") if p.strip()] or ["Reference"]
    have = [p.strip() for p in folder.split(" / ")]
    return have[-len(want):] == want


def firefox_profile(cfg: dict, inv: dict | None) -> Path | None:
    """The profile whose bookmarks are checked: tab-rescue.toml firefox_profile, else the scanned one."""
    if cfg.get("firefox_profile"):
        return Path(cfg["firefox_profile"]).expanduser()
    profiles = [s for s in (inv or {}).get("sources", []) if s.get("browser") == "firefox" and s.get("path")]
    if not profiles:
        return None
    return Path(max(profiles, key=lambda s: s.get("bookmarks", 0))["path"])


def read_firefox(profile: Path | None) -> list[dict] | None:
    """Live bookmarks (url, folder, title) from a copy of places.sqlite; None when unreadable."""
    if profile is None or not (profile / "places.sqlite").is_file():
        return None
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        items = firefox.load_bookmarks(profile)
    return [{"url": it.url, "folder": it.folder, "title": it.title} for it in items]


def expected_reference(applied: dict, cfg: dict) -> list[dict]:
    """Every (shelf, url) the generated reference-bookmarks.html contains, deduplicated like the file."""
    folders = cfg.get("reference_folders")
    seen, out = set(), []
    entries = [v for v in applied.values() if v.get("route") == "reference"] + stack_links(cfg)
    entries += [c for v in applied.values() for c in (v.get("copies") or {}).values()
                if c.get("route") == "reference" and (v.get("route"), v.get("target")) != ("reference", c.get("target"))]
    for e in entries:
        shelf = reference_target(e.get("target") or "Reference", folders)
        if (shelf, e["url"]) in seen:
            continue
        seen.add((shelf, e["url"]))
        out.append({"shelf": shelf, "url": e["url"], "title": e.get("title", "")})
    return out


def reference_plan(applied: dict, cfg: dict, bookmarks: list[dict] | None) -> dict:
    """How the Reference shelves compare with the browser, and how to import them.

    mode: "unreadable" (no Firefox profile), "replace" (nothing of ours there yet: import the full file),
    "in-sync", "by-hand" (a few placements missing: add or move them), "delta" (many missing: import
    reference-missing.html, which only contains those)."""
    expected = expected_reference(applied, cfg)
    if bookmarks is None:
        return {"mode": "unreadable", "expected": len(expected), "present": 0, "missing": expected,
                "duplicates": [], "firefox_bookmarks": 0}
    by_url: dict[str, list[str]] = {}
    for b in bookmarks:
        by_url.setdefault(b["url"], []).append(b["folder"])
    present, missing = [], []
    for e in expected:
        (present if any(shelf_matches(f, e["shelf"]) for f in by_url.get(e["url"], [])) else missing).append(e)
    copies = Counter((b["folder"], b["url"]) for b in bookmarks)
    dups = [{"folder": f, "url": u, "copies": n} for (f, u), n in copies.items() if n > 1]
    ours = any(ROOT_FOLDER in b["folder"].split(" / ") for b in bookmarks)
    if not missing:
        mode = "in-sync"
    elif not present and not ours:
        mode = "replace"
    elif len(missing) <= HAND_LIMIT:
        mode = "by-hand"
    else:
        mode = "delta"
    return {"mode": mode, "expected": len(expected), "present": len(present), "missing": missing,
            "duplicates": sorted(dups, key=lambda d: (-d["copies"], d["folder"])),
            "firefox_bookmarks": len(bookmarks)}


def _evidence(path: Path) -> str:
    home = str(Path.home())
    s = str(path)
    return "~" + s[len(home):] if s.startswith(home + "/") else s


def check(key: str, d: dict, ctx, yt, inbox: str, bookmarks: list[dict] | None, cfg: dict,
          handled: dict | None = None) -> dict:
    route = d.get("route")
    rec = {"route": route, "target": d.get("target", ""), "url": d.get("url", ""), "title": d.get("title", ""),
           "date": d.get("date", ""), "status": UNVERIFIABLE, "evidence": ""}
    if route == "drop":
        return {**rec, "status": NOT_REQUIRED, "evidence": "explicit drop: nothing is saved"}
    if route == "keep":
        return {**rec, "status": KEPT, "evidence": "stays open in the browser"}
    if route == "reference":
        shelf = reference_target(d.get("target") or "Reference", cfg.get("reference_folders"))
        rec["target"] = shelf
        if bookmarks is None:
            return {**rec, "evidence": "Firefox profile not readable"}
        hit = next((b["folder"] for b in bookmarks if b["url"] == d["url"] and shelf_matches(b["folder"], shelf)), None)
        return {**rec, "status": VERIFIED if hit else MISSING,
                "evidence": f"Firefox: {hit}" if hit else f"no bookmark in a “{shelf}” folder"}
    d = {**d, "norm": d.get("norm") or key.partition("|")[2]}
    files = destination_files(d, ctx, yt, inbox)
    if not files:
        return {**rec, "evidence": "no destination file to check"}
    if route == "intake":
        q = yt.ideas
        k = q._key(d["url"], d.get("title", ""))
        found = any(e.get("key") == k or e.get("url") == d["url"] for p in (q.QUEUE, q.SENT) for e in q._read(p))
        if found:
            return {**rec, "status": VERIFIED, "evidence": "idea queue"}
        files = [Path("the idea queue")]
    else:
        hit = next((p for p in files if _contains(p, d["url"], inbox)), None)
        if hit:
            return {**rec, "status": VERIFIED, "evidence": _evidence(hit)}
    if route == "video":
        return {**rec, "evidence": "not in yt-extract's queue (it may have been processed already)"}
    ack = (handled or {}).get(key)
    if ack and ack.get("route") == route and ack.get("target", "") == rec["target"]:
        return {**rec, "status": HANDLED, "evidence": f"you marked it handled on {ack.get('date', '')}"}
    return {**rec, "status": MISSING, "evidence": f"not found in {_evidence(files[0])}", "file": _evidence(files[0])}


def run(out_dir: Path, ctx, yt, cfg: dict, inv: dict | None = None, bookmarks: list[dict] | None | str = "read") -> dict:
    """Verify every applied decision; write verification.json (and reference-missing.html when useful)."""
    from .apply import reference_html
    applied = read_json(out_dir / "applied.json")
    if bookmarks == "read":
        bookmarks = read_firefox(firefox_profile(cfg, inv))
    inbox = cfg.get("inbox_file", inbox_md.FILENAME)
    handled = read_json(out_dir / ACK_FILE)
    placements = {k: check(k, d, ctx, yt, inbox, bookmarks, cfg, handled) for k, d in applied.items()}
    for k, d in applied.items():          # a copy filed somewhere other than the link's primary home
        for cid, c in (d.get("copies") or {}).items():
            if c.get("route") not in ("drop", "keep") and (c.get("route"), c.get("target")) != (d.get("route"), d.get("target")):
                placements[f"{k}#{cid}"] = check(f"{k}#{cid}", {**c, "norm": k.partition("|")[2]}, ctx, yt, inbox, bookmarks,
                                                   cfg, handled)
    plan = reference_plan(applied, cfg, bookmarks)
    delta = out_dir / "reference-missing.html"
    if plan["mode"] == "delta":
        delta.write_text(reference_html([{"url": m["url"], "title": m["title"], "target": m["shelf"]}
                                         for m in plan["missing"]]), encoding="utf-8")
        plan["file"] = str(delta)
    elif delta.exists():
        delta.unlink()
    plan["full_file"] = str(out_dir / "reference-bookmarks.html")
    result = {"checked": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
              "firefox_profile": str(firefox_profile(cfg, inv) or ""),
              "placements": placements, "reference": plan,
              "summary": dict(Counter(p["status"] for p in placements.values()))}
    write_json(out_dir / "verification.json", result)
    return result


def mark_handled(out_dir: Path, keys: list[str]) -> int:
    """Record that these missing placements were dealt with (e.g. a done task removed from an inbox)."""
    v = read_json(out_dir / "verification.json").get("placements", {})
    acks = read_json(out_dir / ACK_FILE)
    n = 0
    for k in keys:
        p = v.get(k)
        if p and p["status"] == MISSING:
            acks[k] = {"route": p["route"], "target": p.get("target", ""), "url": p["url"],
                       "date": _dt.date.today().isoformat()}
            n += 1
    write_json(out_dir / ACK_FILE, acks)
    return n
