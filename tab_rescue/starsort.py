"""GitHub repositories handed to star-sort (module starsort; state file handoffs.json): durable, across scans and browsers.

A handoff is tracked per normalised URL in <out>/handoffs.json, so it survives a new scan, a page
reload or another browser. Its status is read from star-sort itself, never assumed:

  exported  tab-rescue wrote the intake packet (out/exports/star-sort-*.json)
  staged    star-sort's data/intake.json holds the repository and this exact source link
  starred   the repository is in star-sort's data/stars.jsonl as well

"staged" is the arrival point: star-sort then owns the link (it keeps every exact source URL), so a
staged link no longer blocks cleanup. "exported" still does.
"""

from __future__ import annotations

import datetime as _dt
import json
import subprocess
import sys
from pathlib import Path

from .route import read_json, write_json

FILE = "handoffs.json"
EXPORTED, STAGED, STARRED = "exported", "staged", "starred"


def star_sort_root(cfg: dict) -> Path:
    return Path(cfg.get("star_sort") or "~/Dev/projects/star-sort").expanduser()


def load(out_dir: Path) -> dict:
    data = read_json(out_dir / FILE)
    return data if isinstance(data.get("github"), dict) else {"github": {}}


def _now() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def record(out_dir: Path, packet: dict, file: Path, norms: dict[str, str]) -> dict:
    """Remember an exported packet. norms: source item id -> normalised URL."""
    data = load(out_dir)
    for repo in packet.get("repositories", []):
        for source in repo.get("sources", []):
            norm = norms.get(source.get("id"), "")
            if not norm:
                continue
            entry = data["github"].get(norm, {})
            data["github"][norm] = {**entry, "repo": repo["name"], "url": source["url"],
                                    "ids": sorted(set(entry.get("ids", [])) | {source["id"]}),
                                    "file": str(file), "exported": packet.get("exported") or _now(),
                                    "status": entry.get("status", EXPORTED)}
    write_json(out_dir / FILE, data)
    return data


def refresh(out_dir: Path, cfg: dict) -> dict:
    """Re-read star-sort and update every handoff's status (never moves a status backwards silently)."""
    data = load(out_dir)
    root = star_sort_root(cfg)
    intake = read_json(root / "data" / "intake.json")
    staged: dict[str, set[str]] = {}
    for repo in intake.get("repositories", []) if isinstance(intake, dict) else []:
        staged[repo.get("name", "").lower()] = {s.get("url", "") for s in repo.get("sources", [])}
    starred = set()
    stars = root / "data" / "stars.jsonl"
    if stars.exists():
        for line in stars.read_text(encoding="utf-8").splitlines():
            try:
                starred.add(json.loads(line).get("name", "").lower())
            except ValueError:
                continue
    for norm, h in data["github"].items():
        name = h.get("repo", "").lower()
        if name in staged and h.get("url") in staged[name]:
            h["status"] = STARRED if name in starred else STAGED
            h.setdefault("staged_at", _now())
        elif name in starred:
            h["status"] = STARRED
        elif h.get("status") not in (STAGED, STARRED):
            h["status"] = EXPORTED   # once arrived, star-sort owns the link: curating it away is not a step back
    data["checked"] = _now()
    write_json(out_dir / FILE, data)
    return data


def adopt_star_sort(out_dir: Path, cfg: dict) -> int:
    """Track links that reached star-sort before handoffs.json existed (earlier browser-only exports)."""
    from .normalize import normalize_url
    data = load(out_dir)
    intake = read_json(star_sort_root(cfg) / "data" / "intake.json")
    n = 0
    for repo in intake.get("repositories", []) if isinstance(intake, dict) else []:
        for source in repo.get("sources", []):
            url = source.get("url")
            if not url:
                continue
            norm = normalize_url(url)
            if norm in data["github"]:
                continue
            data["github"][norm] = {"repo": repo.get("name", ""), "url": url, "ids": [source.get("id", "")],
                                    "file": "star-sort data/intake.json", "exported": source.get("exported", ""),
                                    "status": STAGED}
            n += 1
    if n:
        write_json(out_dir / FILE, data)
    return n


def pending(data: dict) -> dict[str, dict]:
    """Handoffs that have not arrived in star-sort yet (they block cleanup of their source)."""
    return {norm: h for norm, h in data.get("github", {}).items() if h.get("status") == EXPORTED}


def send(out_dir: Path, cfg: dict, packet: dict, norms: dict[str, str]) -> dict:
    """Write the packet under out/exports, stage it with star-sort's own --intake, refresh statuses.

    star-sort validates and merges the packet (idempotent); it never stars or curates anything."""
    exports = out_dir / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%dT%H%M%S%f")
    file = exports / f"star-sort-{stamp}.json"
    file.write_text(json.dumps(packet, indent=1, ensure_ascii=False), encoding="utf-8")
    record(out_dir, packet, file, norms)
    root = star_sort_root(cfg)
    if not (root / "star_sort.py").exists():
        return {"ok": False, "file": str(file), "message": f"star-sort not found at {root}; the packet is saved"}
    proc = _intake(cfg, str(file))
    data = refresh(out_dir, cfg)
    ok = proc.returncode == 0
    return {"ok": ok, "file": str(file), "message": (proc.stdout or proc.stderr).strip()[-2000:],
            "pending": len(pending(data))}


def _intake(cfg: dict, file: str) -> subprocess.CompletedProcess:
    root = star_sort_root(cfg)
    return subprocess.run([sys.executable, str(root / "star_sort.py"), "--intake", file], cwd=root,
                          capture_output=True, text=True, timeout=120)


def rebuild_packet(out_dir: Path, inv: dict, norms: list[str]) -> dict | None:
    """A fresh star-sort packet for pending links whose packet file is gone, from the scan and the ledger."""
    from . import reconcile
    from .route import key
    data, applied = load(out_dir), read_json(out_dir / "applied.json")
    provenance = reconcile.sources(inv.get("items", []))
    repos: dict[str, dict] = {}
    for it in inv.get("items", []):
        h = data["github"].get(it["norm_url"])
        if it["norm_url"] not in norms or not h or not h.get("repo"):
            continue
        entries = provenance[it["norm_url"]]
        repo = repos.setdefault(h["repo"].lower(), {"name": h["repo"], "url": f"https://github.com/{h['repo']}", "sources": []})
        d = applied.get(key(it), {})
        repo["sources"].append({"id": it["id"], "kind": it["kind"], "url": it["url"], "title": it.get("title", ""),
                                "folder": it.get("folder", ""), "group": it.get("group", ""),
                                "decision": {k: d.get(k, "") for k in ("route", "target", "field", "note")},
                                "sources": entries, "source_fingerprint": reconcile.fingerprint(entries)})
    if not repos:
        return None
    return {"format": "tab-rescue-star-sort", "version": 1, "scanId": inv["scan_id"], "exported": _now(),
            "repositories": list(repos.values())}


def retry(out_dir: Path, cfg: dict, inv: dict | None = None) -> dict:
    """Stage every exported-but-not-staged link again with star-sort (idempotent on its side)."""
    if not (star_sort_root(cfg) / "star_sort.py").exists():
        return {"ok": False, "message": f"star-sort not found at {star_sort_root(cfg)}"}
    waiting = pending(refresh(out_dir, cfg))
    files = sorted({h["file"] for h in waiting.values() if Path(h.get("file", "")).is_file()})
    orphans = [n for n, h in waiting.items() if not Path(h.get("file", "")).is_file()]
    if orphans and inv:
        packet = rebuild_packet(out_dir, inv, orphans)
        if packet:
            exports = out_dir / "exports"
            exports.mkdir(parents=True, exist_ok=True)
            f = exports / f"star-sort-{_dt.datetime.now().strftime('%Y%m%dT%H%M%S%f')}.json"
            f.write_text(json.dumps(packet, indent=1, ensure_ascii=False), encoding="utf-8")
            record(out_dir, packet, f, {it["id"]: it["norm_url"] for it in inv["items"]})
            files.append(str(f))
    if not files:
        n = len(waiting)
        return {"ok": n == 0, "message": "Nothing is waiting." if not n else
                f"{n} links are pending but are no longer in this scan; nothing to send."}
    messages = [(_intake(cfg, f).stdout or "").strip() for f in files]
    left = pending(refresh(out_dir, cfg))
    return {"ok": not left, "message": " ".join(m for m in messages if m) + (f" {len(left)} still pending." if left else "")}
