"""`tab-rescue retitle`: give untitled bookmarks the page title Firefox remembers, in the current scan.

Imported bookmark files often carry the address as the title, so the router sees only a bare URL and
files the link as "Unsorted". Firefox's history usually still knows the real page title. This fills it
in place: item ids, the scan id and your review answers stay as they are. Suggestions that were made
without the title are cleared (never applied ones, never anything already filed), so `route` proposes
them again with the title. A snapshot of the records is taken first.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import firefox, reconcile, route as rt, snapshot


def run(out_dir: Path, log=print) -> dict:
    inv_path = out_dir / "inventory.json"
    inv = json.loads(inv_path.read_text(encoding="utf-8"))
    known: dict[tuple[str, str], str] = {}
    for profile in snapshot.firefox_profiles(inv):
        for b in firefox.load_bookmarks(profile):
            if not firefox.untitled(b.title, b.url):
                known.setdefault((str(profile), b.url), b.title)
    changed: list[dict] = []
    for it in inv["items"]:
        if it["kind"] != "bookmark" or it.get("browser") != "firefox" or not firefox.untitled(it.get("title"), it["url"]):
            continue
        title = known.get((str(it.get("profile_path") or ""), it["url"])) or next(
            (t for (_, u), t in known.items() if u == it["url"]), None)
        if title:
            it["title"] = title
            changed.append(it)
    if not changed:
        return {"titled": 0, "links": 0, "rerouted": 0}
    snapshot.take(out_dir, "before-retitle", None, None)
    inv_path.write_text(json.dumps(inv, ensure_ascii=False, indent=1), encoding="utf-8")
    cache_path, applied = out_dir / "routes.json", rt.read_json(out_dir / "applied.json")
    cache = rt.read_json(cache_path)
    provenance = reconcile.sources(inv["items"])
    keys = {rt.key(it) for it in changed}
    stale = [k for k in keys if k in cache and k not in applied
             and cache[k].get("source_fingerprint") != reconcile.fingerprint(provenance[k.split("|", 1)[1]])]
    for k in stale:
        del cache[k]
    rt.write_json(cache_path, cache)
    log(f"titled {len(changed)} bookmark rows ({len(keys)} links) from Firefox history; "
        f"{len(stale)} suggestions made without the title will be proposed again")
    return {"titled": len(changed), "links": len(keys), "rerouted": len(stale)}
