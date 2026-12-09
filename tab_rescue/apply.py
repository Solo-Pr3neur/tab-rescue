"""Carry out the accepted routes from the review page: write each item to its destination.

This is the only part of tab-rescue that writes outside its output folder, and it never touches a
browser profile. Every write is append/prepend-only into an inbox or list file:

  integrate  <repo>/TAB-INBOX.md (client repos: kept out of git via .git/info/exclude)
             vault Next/Dev - <id>.md when the project has no repo
  backlog    vault Next/Dev - Backlog.md (same line format as yt-extract, so names are shared)
  practice   one Knowledge/Learning record; subject and practice indexes link to it
  venture-os <venture-os module>/TAB-INBOX.md (m2 = forge)
  intake     yt-extract state/ideas-queue.jsonl  ->  `yt-extract ideas --send`
  learn      the same learning record; Knowledge/Reading/<field>.md indexes it
  reference  <out>/reference-bookmarks.html (rebuilt from every applied reference item, plus one
             console link per stack service in "Stack")
  video      yt-extract state/queue/<area>.txt: processed on the area's next `yt-extract poll`
             (its timer), like a video in the area playlist; listed in <out>/youtube-playlists.md
  keep       nothing (pinned tabs stay open)

A note typed on the review page goes with the item into every destination.

Applied items are recorded in <out>/applied.json by kind + normalised URL, so applying the same
decisions twice writes nothing new. The record is not proof of arrival: verify.py checks the
destinations, and only a verified (or explicitly dropped) link makes its source removable.
"""

from __future__ import annotations

import datetime as _dt
import html
import json
from collections import defaultdict
from pathlib import Path

from .route import Context, read_json, write_json, is_self, reference_target
from . import reconcile, learning

TAG = "Written by tab-rescue."
DECISION_FIELDS = ("route", "target", "field", "mode", "bridge_to", "next_step", "one_liner", "note",
                   "related_projects")


def decision_details(d: dict) -> dict:
    return {k: (sorted(set(d.get(k) or [])) if k == "related_projects" else
                " ".join(str(d.get(k) or "").split()) if k == "note" else d.get(k) or "")
            for k in DECISION_FIELDS}


def same_decision(previous: dict, current: dict) -> bool:
    old, new = decision_details(previous), decision_details(current)
    fields = {"route", "target", "field", "note", "related_projects"} | (set(previous) & set(DECISION_FIELDS))
    return all(old[k] == new[k] for k in fields)


def closable(it: dict, applied: dict) -> bool:
    if it.get("pinned") or is_self(it):
        return False
    decision = applied.get(f"{it['kind']}|{it['norm_url']}")
    return decision is not None and decision.get("route") not in ("keep", None)


def _md_link(title: str, url: str) -> str:
    t = (title or url).replace("[", "(").replace("]", ")").strip() or url
    return f"[{t}]({url.replace(' ', '%20').replace(')', '%29')})"


def _prepend(path: Path, header: str, lines: list[str], intro: str = "Newest first.") -> None:
    """Insert lines under the file's intro paragraph (newest first), creating the file if needed."""
    if not lines:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_text(encoding="utf-8") if path.exists() else f"# {header}\n\n{intro} {TAG}\n"
    head, _, rest = old.partition("\n\n")
    first, _, tail = rest.partition("\n")
    path.write_text(f"{head}\n\n{first}\n\n" + "\n".join(lines) + "\n" + tail, encoding="utf-8")


def _exclude(repo: Path, name: str) -> None:
    ex = repo / ".git/info/exclude"
    if ex.parent.is_dir():
        old = ex.read_text() if ex.exists() else ""
        if name not in old.split("\n"):
            ex.write_text(old.rstrip("\n") + ("\n" if old else "") + f"{name}\n")


def _is_repo(p: Path) -> bool:
    return (p / ".git").exists() and p.resolve() != Path.home().resolve()


def _where(d: dict) -> str:
    bits = [d.get("kind", "tab")]
    if d.get("group"):
        bits.append(f"group “{d['group']}”")
    if d.get("folder"):
        bits.append(f"folder “{d['folder']}”")
    for source in d.get("sources", []):
        where = " / ".join(str(source[k]) for k in ("kind", "browser", "profile", "group", "folder") if source.get(k))
        if where and where not in bits:
            bits.append(where)
    return " · ".join(bits)


def _field_file(vault: Path, name: str, safe) -> Path:
    """Knowledge/<field>.md in yt-extract's format, created for a breadth field."""
    p = vault / "Knowledge" / f"{safe(name)}.md"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"---\ntype: field\n---\n\n# {name}\n\nConcepts in this field, oldest first. "
                     "A depth session works down this list; a breadth session follows a concept's *Connects to* "
                     "links into another field. Written by yt-extract.\n\n", encoding="utf-8")
    return p


def _link_reading(field_note: Path, name: str, safe) -> None:
    link = f"[[Reading/{safe(name)}|reading queue]]"
    txt = field_note.read_text(encoding="utf-8")
    if link in txt:
        return
    line = f"Tabs to read: {link}\n"
    at = txt.find("\n- ")
    txt = txt[:at + 1] + line + "\n" + txt[at + 1:] if at >= 0 else txt.rstrip("\n") + "\n\n" + line
    field_note.write_text(txt, encoding="utf-8")


def reference_html(entries: list[dict], folders: dict[str, str] | None = None) -> str:
    """Netscape bookmarks with optional broad-folder consolidation; recorded decisions stay intact."""
    tree: dict = {}
    seen: dict[tuple[str, str], dict] = {}
    for e in entries:
        target = reference_target(e.get("target") or "Reference", folders)
        key = (target, e["url"])
        if key in seen:
            existing = seen[key]
            if e.get("note") and e["note"] not in existing["notes"]:
                existing["notes"].append(e["note"])
            existing["related_projects"] = sorted(set(existing["related_projects"]) | set(e.get("related_projects") or []))
            if not existing.get("title"):
                existing["title"] = e.get("title", "")
            continue
        entry = {**e, "notes": [e["note"]] if e.get("note") else [],
                 "related_projects": sorted(set(e.get("related_projects") or []))}
        seen[key] = entry
        node = tree
        for part in [x.strip() for x in target.split("/") if x.strip()] or ["Reference"]:
            node = node.setdefault(part, {})
        node.setdefault("", []).append(entry)
    esc = lambda s: html.escape(s or "", quote=True)  # noqa: E731
    out = ["<!DOCTYPE NETSCAPE-Bookmark-file-1>",
           '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
           "<TITLE>Bookmarks</TITLE>", "<H1>Bookmarks</H1>", "<DL><p>"]

    def walk(name: str, node: dict, ind: str):
        out.append(f"{ind}<DT><H3>{esc(name)}</H3>")
        out.append(f"{ind}<DL><p>")
        for sub in sorted(k for k in node if k):
            walk(sub, node[sub], ind + "    ")
        for e in sorted(node.get("", []), key=lambda e: (e.get("title") or "").lower()):
            out.append(f'{ind}    <DT><A HREF="{esc(e["url"])}">{esc(e.get("title") or e["url"])}</A>')
            for note in e["notes"]:
                out.append(f"{ind}    <DD>{esc(note)}")
            if e.get("related_projects"):
                out.append(f"{ind}    <DD>Also relevant to: {esc(', '.join(e['related_projects']))}")
        out.append(f"{ind}</DL><p>")

    walk("tab-rescue reference", tree, "    ")
    out.append("</DL><p>")
    return "\n".join(out) + "\n"


def videos_md(entries: list[dict], areas: dict[str, str]) -> str:
    """The videos to add to each yt-extract area playlist (adding needs a YouTube login, so it is by hand)."""
    by: dict[str, list[dict]] = defaultdict(list)
    for e in entries:
        by[e.get("target") or "dump"].append(e)
    out = ["# Videos for yt-extract", "",
           "Queued in yt-extract's state/queue/<area>.txt: the area's next scheduled `yt-extract poll` processes them "
           "like videos in its playlist. Run it now with `yt-extract poll <area>`. Written by tab-rescue.", ""]
    for area in sorted(by):
        pl = areas.get(area, "")
        out.append(f"## {area}" + (f" · [playlist]({pl})" if pl else ""))
        out.append("")
        for e in by[area]:
            out.append(f"- [ ] {_md_link(e.get('title', ''), e['url'])}" + (f" · {e['note']}" if e.get("note") else ""))
        out.append("")
    return "\n".join(out)


def apply(decisions: list[dict], ctx: Context, yt, out_dir: Path, *, inbox: str = "TAB-INBOX.md",
          dry: bool = False, log=print, stack: list[dict] | None = None,
          reference_folders: dict[str, str] | None = None, rewrite: set[str] | None = None) -> dict[str, int]:
    """Write every decision that isn't applied yet. Returns counts per destination label.

    rewrite: keys whose identical, already applied decision is written again (a verified-missing link)."""
    safe = yt.render.safe
    state_path = out_dir / "applied.json"
    state = read_json(state_path)
    projs = {p["id"]: p for p in ctx.projects}
    vault = ctx.vault
    today = _dt.date.today().isoformat()
    repos: dict[Path, tuple[bool, list[str]]] = {}
    boards: dict[str, list[str]] = defaultdict(list)
    learning_urls: set[str] = set()
    ideas: list[dict] = []
    counts: dict[str, int] = defaultdict(int)
    new_state = dict(state)
    learning_choices: dict[str, dict[str, dict]] = {}
    for d in decisions:
        if d["route"] not in ("learn", "practice"):
            continue
        k = f"{d['kind']}|{d['norm']}"
        if k not in learning_choices:
            learning_choices[k] = {v["id"]: v for v in state.get(k, {}).get("learning_decisions", [])}
        learning_choices[k][d.get("id") or k] = {**d, "id": d.get("id") or k}

    for d in decisions:
        k = f"{d['kind']}|{d['norm']}"
        route, target = d["route"], d.get("target", "")
        prev = new_state.get(k)
        copy_id = d.get("id") or k
        # Each copy of a URL (two bookmarks, a tab and a bookmark) keeps its own applied choice in
        # "copies"; the key's top-level decision is the link's primary home.
        matching = next((v for v in (prev or {}).get("learning_decisions", []) if v["id"] == copy_id),
                        ((prev or {}).get("copies") or {}).get(copy_id) or ((prev or {}).get("copies") or {}).get("*") or prev)
        if matching and same_decision(matching, d) and k not in (rewrite or set()):
            known = matching.get("source_fingerprint", (prev or {}).get("source_fingerprint"))
            if d.get("source_fingerprint") and d["source_fingerprint"] != known:
                new_state[k] = {**prev, "sources": d.get("sources", []),
                                "source_fingerprint": d["source_fingerprint"], "context_updated": today,
                                "previous_decisions": [*prev.get("previous_decisions", []),
                                    {f: v for f, v in prev.items() if f != "previous_decisions"}]}
                if copy_id in (prev.get("copies") or {}):
                    new_state[k]["copies"] = {**prev["copies"], copy_id: {**prev["copies"][copy_id],
                                                                           "source_fingerprint": d["source_fingerprint"]}}
                if prev.get("learning_decisions"):
                    new_state[k]["learning_decisions"] = [
                        {**v, "sources": d.get("sources", []), "source_fingerprint": d["source_fingerprint"]}
                        if v["id"] == (d.get("id") or k) else v for v in prev["learning_decisions"]]
                counts["context updated (no duplicate task)"] += 1
            continue
        link = _md_link(d.get("title", ""), d["url"])
        note = " ".join(str(d.get("note") or "").split())
        step = d.get("next_step") or ""
        if note:     # the reader's own words come first; the model's next step stays as a hint
            step = f"{note}" + (f" (suggested: {step})" if step else "")
        related = sorted(set(d.get("related_projects") or []))
        unknown = set(related) - ctx.project_ids
        if unknown:
            raise ValueError(f"Unknown related projects: {', '.join(sorted(unknown))}")
        if related:
            step += ("; " if step else "") + "Also relevant to: " + ", ".join(related)
        why = f"\n  - Why: {d['why']}" if d.get("why") and d.get("why") != "moved by hand" else ""
        src = f"\n  - From: {_where(d)}, {today}"
        if route == "integrate" and target in projs:
            p = projs[target]
            if _is_repo(p["path"]):
                repos.setdefault(p["path"], (p["sensitive"], []))[1].append(
                    f"- [ ] **{link}**" + (f": {step}" if step else "") + why + src)
                label = f"{target} repo"
            else:
                boards[f"Dev - {target}"].append(f"- [ ] {link}" + (f": {step}" if step else "") + src)
                label = f"vault Next/Dev - {target}"
        elif route == "backlog":
            boards["Dev - Backlog"].append(f"- [ ] **{target or 'Unsorted'}**: {link}" + (f": {step}" if step else "") + src)
            label = f"backlog: {target}"
        elif route == "practice":
            fld = d.get("field") or "Unfiled"
            learning_urls.add(d["norm"])
            label = f"learning · {fld} · practise"
        elif route == "venture-os" and target in ctx.modules:
            sub = yt.route.MODULES[target][1]
            vos = Path(ctx.rcfg.get("venture_os", "~/Dev/projects/venture-os")).expanduser()
            folder = Path(ctx.rcfg.get("forge", "~/Dev/projects/forge")).expanduser() if target == "m2" else vos / (sub or "")
            line = f"- [ ] **{link}**" + (f": {step}" if step else "") + why + src
            if folder.is_dir():
                repos.setdefault(folder, (False, []))[1].append(line)
            else:
                boards[f"Business - {target}"].append(line)
            label = f"venture-os {target.upper()}"
        elif route == "intake":
            sent = {entry["key"] for entry in yt.ideas._read(yt.ideas.SENT)}
            if yt.ideas._key(d["url"], d.get("title", "")) in sent and (prev or note or related):
                raise ValueError(f"Idea already sent; update its destination manually before recording an amendment: {d['url']}")
            ideas.append(d)
            label = "idea intake"
        elif route == "learn":
            fld = d.get("field") or "Unfiled"
            learning_urls.add(d["norm"])
            label = f"learning · {fld} · understand"
        elif route == "reference":
            label = f"reference · {reference_target(target or 'Reference', reference_folders)}"
        elif route == "video":
            target = target or "dump"
            label = f"youtube · {target}"
        elif route == "keep":
            target = ""
            label = "kept open (pinned)"
        else:
            if route != "drop":
                raise ValueError(f"Invalid decision destination: {route} {target}")
            target, label = "", "dropped"
        counts[label] += 1
        copies = {**(prev or {}).get("copies", {}),
                  copy_id: {**decision_details(d), "route": route, "target": target, "url": d["url"],
                            "title": d.get("title", ""), "date": today,
                            "source_fingerprint": d.get("source_fingerprint", "")}}
        if prev and route == "drop" and prev.get("route") not in ("drop", "keep", None):
            # Dropping a duplicate copy does not take the link out of its home.
            new_state[k] = {**prev, "copies": copies}
            continue
        if prev and prev.get("route") and "*" not in copies and len(d.get("sources") or []) > 1 \
                and (prev.get("route"), prev.get("target", "")) != (route, target):
            # Another copy of this link moves the primary home: copies without their own record keep the old one.
            copies["*"] = {**decision_details(prev), "route": prev["route"], "target": prev.get("target", ""),
                           "url": prev.get("url", d["url"]), "title": prev.get("title", ""), "date": prev.get("date", ""),
                           "source_fingerprint": prev.get("source_fingerprint", "")}
        new_state[k] = {**decision_details(d), "route": route, "target": target, "date": today,
                        "url": d["url"], "title": d.get("title", ""), "copies": copies,
                        "sources": d.get("sources", []), "source_fingerprint": d.get("source_fingerprint", "")}
        if route in ("learn", "practice"):
            new_state[k]["learning_decisions"] = list(learning_choices[k].values())
        if prev:
            new_state[k]["previous_decisions"] = [*prev.get("previous_decisions", []),
                                                 {f: v for f, v in prev.items() if f != "previous_decisions"}]

    if dry:
        for label, n in sorted(counts.items(), key=lambda x: -x[1]):
            log(f"  would apply {n:4d}  {label}")
        return dict(counts)

    out_dir.mkdir(parents=True, exist_ok=True)
    for path, (sensitive, lines) in repos.items():
        if sensitive:
            _exclude(path, inbox)
        _prepend(path / inbox, "Tab inbox", lines,
                 "Newest first. Tabs and bookmarks routed here from the browser; tick or delete when done.")
        log(f"  wrote {len(lines):3d} → {path / inbox}")
    for name, lines in boards.items():
        p = vault / "Next" / f"{safe(name)}.md"
        _prepend(p, name, lines)
        log(f"  wrote {len(lines):3d} → {p}")
    indexes: dict[str, list[str]] = defaultdict(list)
    practice_links = []
    for norm in sorted(learning_urls):
        entries = [entry for k, v in new_state.items()
                   if k.split("|", 1)[-1] == norm and v.get("route") in ("learn", "practice")
                   for entry in v.get("learning_decisions", [v])]
        path = learning.write_record(vault, norm, entries, _md_link, _where)
        title = " ".join((entries[0].get("title") or entries[0]["url"]).split()).replace("|", "-").replace("]", ")").replace("[", "(")
        record_link = f"- [[Knowledge/Learning/{path.stem}|{title}]]"
        for fld in learning.subjects(entries):
            indexes[fld].append(record_link)
        if any(d["route"] == "practice" for d in entries):
            practice_links.append(record_link)
        log(f"  wrote learning record → {path}")
    for fld, links in indexes.items():
        note = _field_file(vault, fld, safe)
        learning.link_index(vault / "Knowledge" / "Reading" / f"{safe(fld)}.md",
                            f"{fld}: learning index", links)
        _link_reading(note, fld, safe)
    learning.link_index(vault / "Next" / f"{safe('Dev - Practice')}.md",
                        "Practice: linked learning activities", practice_links)
    if ideas:
        log(f"  queued/updated {_queue_ideas(ideas, yt)} idea(s) → {yt.ideas.QUEUE}  (send with: yt-extract ideas --send)")
    refs = [v for v in new_state.values() if v.get("route") == "reference"]
    refs += [c for v in new_state.values() for c in (v.get("copies") or {}).values()
             if c.get("route") == "reference" and (v.get("route"), v.get("target")) != ("reference", c.get("target"))]
    if refs:
        p = out_dir / "reference-bookmarks.html"
        p.write_text(reference_html(refs + list(stack or []), reference_folders), encoding="utf-8")
        log(f"  wrote {len(refs):3d} → {p}  (import it in the browser's bookmark manager)")
    vids = [v for v in new_state.values() if v.get("route") == "video"]
    if vids:
        n = queue_videos(vids, yt)
        if n:
            log(f"  queued {n:3d} → {Path(yt.root) / 'state/queue'}  (yt-extract poll <area> processes them)")
        p = out_dir / "youtube-playlists.md"
        p.write_text(videos_md(vids, getattr(ctx, "areas", {})), encoding="utf-8")
        log(f"  wrote {len(vids):3d} → {p}  (what was queued for yt-extract, per area)")
    write_json(state_path, new_state)
    return dict(counts)


def queue_videos(entries: list[dict], yt) -> int:
    """Append videos to yt-extract's per-area queue (state/queue/<area>.txt). Idempotent per URL."""
    root = getattr(yt, "root", None)
    if not root:
        return 0
    qdir = Path(root) / "state" / "queue"
    n = 0
    by: dict[str, list[dict]] = defaultdict(list)
    for e in entries:
        by[e.get("target") or "dump"].append(e)
    for area, es in by.items():
        p = qdir / f"{area}.txt"
        old = p.read_text(encoding="utf-8") if p.exists() else ""
        have = {ln.split("\t", 1)[0] for ln in old.splitlines()}
        new = [f"{e['url']}\t{' '.join((e.get('title') or '').split())}" for e in es if e["url"] not in have]
        if new:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(old + "".join(x + "\n" for x in new), encoding="utf-8")
            n += len(new)
    return n


def _queue_ideas(decisions: list[dict], yt) -> int:
    q = yt.ideas
    queued = q._read(q.QUEUE)
    indexes = {entry["key"]: i for i, entry in enumerate(queued)}
    sent = {entry["key"] for entry in q._read(q.SENT)}
    n = 0
    for d in decisions:
        k = q._key(d["url"], d.get("title", ""))
        if k in sent:
            continue
        detail = " ".join(x for x in (d.get("note", ""), d.get("why", ""), d.get("next_step", ""))
                          if x and x != "moved by hand")
        if d.get("related_projects"):
            detail += " Also relevant to: " + ", ".join(sorted(set(d["related_projects"])))
        entry = {"key": k, "title": d.get("title", ""), "one_liner": d.get("one_liner", ""),
                 "detail": detail, "quote": d.get("title", ""), "video": d.get("title", ""),
                 "url": d["url"], "origin": "browser tab", "sources": d.get("sources", [])}
        if k in indexes:
            queued[indexes[k]] = {**queued[indexes[k]], **entry}
        else:
            indexes[k] = len(queued)
            queued.append(entry)
        n += 1
    if n:
        q.QUEUE.parent.mkdir(parents=True, exist_ok=True)
        tmp = q.QUEUE.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in queued), encoding="utf-8")
        tmp.replace(q.QUEUE)
    return n


def close_plan(items: list[dict], applied: dict, sources: list[dict] | None = None,
               previous_items: list[dict] | None = None, verification: dict | None = None,
               handoffs: dict | None = None, cfg: dict | None = None) -> list[str]:
    """Cleanup checks per tab group / bookmark folder, derived from verified destinations (cleanup.py)."""
    from . import cleanup
    return cleanup.plan(items, applied, sources, previous_items, verification, handoffs, cfg)
