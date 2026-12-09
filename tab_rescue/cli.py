"""Command line interface: ``python3 -m tab_rescue scan ...``."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import warnings
from pathlib import Path

from . import analyze as an
from . import chromium, firefox, embed as embed_mod
from .cluster import cluster_items, item_text
from .discover import discover, classify_chromium
from .model import Item
from . import report
from .report import write_outputs


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tab_rescue", description="Read-only inventory of browser tabs and bookmarks.")
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("scan", help="scan browsers and write inventory.json + review.html")
    s.add_argument("--firefox", metavar="PROFILE_DIR", nargs="+", action="extend", default=[],
                   help="Firefox profile directory (repeatable)")
    s.add_argument("--chromium", metavar="PROFILE_DIR", nargs="+", action="extend", default=[],
                   help="Chromium/Chrome/Brave profile directory (repeatable)")
    s.add_argument("--auto", action="store_true", help="discover profiles in the usual locations")
    s.add_argument("--embed", action=argparse.BooleanOptionalAction, default=None,
                   help="cluster with Ollama nomic-embed-text embeddings (default: auto-detect)")
    s.add_argument("--out", default="out", help="output directory (default: out/)")
    s.add_argument("--stale-days", type=int, default=an.STALE_DAYS_DEFAULT,
                   help="tabs not opened for more than N days are 'stale' (default 90)")
    s.add_argument("--ollama", default=embed_mod.DEFAULT_BASE, help=argparse.SUPPRESS)

    r = sub.add_parser("route", help="propose a destination for every item (projects, Venture OS, vault, reference, drop)")
    r.add_argument("--out", default="out", help="folder of a previous scan (default: out/)")
    r.add_argument("--model", help="yt-extract model alias (Claude or local only)")
    r.add_argument("--limit", type=int, help="route at most N new items (try it on a few first)")
    r.add_argument("--dry-run", action="store_true", help="count what would be routed, no model call")
    r.add_argument("--redo", metavar="REGEX", help="route again the items whose host or URL matches (e.g. 'vercel|supabase')")

    ex = sub.add_parser("route-export", help="export one sanitized routing batch for the assistant; no model call")
    ex.add_argument("--out", default="out", help="folder of a previous scan (default: out/)")
    ex.add_argument("--limit", type=int, help="maximum batch size (default: configured batch)")
    ex.add_argument("--redo", metavar="REGEX", help="select only matching hosts/URLs, including already proposed items")
    ex.add_argument("--feedback", metavar="FILE", help="review feedback export; reconsider only its untouched candidates")
    ex.add_argument("--keys", metavar="FILE", help="JSON list of exact routing keys to select within --feedback candidates")
    ex.add_argument("--new", action="store_true", help="export a new batch even if an earlier request is still unanswered")
    im = sub.add_parser("route-import", help="validate assistant proposals and rebuild review; does not apply decisions")
    im.add_argument("response", help="JSON response to a route-export request")
    im.add_argument("--out", default="out", help="folder of a previous scan (default: out/)")
    im.add_argument("--model-label", required=True, help="declared identity of the assistant that authored the response")

    a = sub.add_parser("apply", help="write exported decisions to their destinations (the review page's Finish does this for you)")
    a.add_argument("decisions", help="decisions file (out/exports/decisions-*.json or a downloaded export)")
    a.add_argument("--out", default="out", help="folder of a previous scan (default: out/)")
    a.add_argument("--dry-run", action="store_true", help="show what would be written, write nothing")
    pg = sub.add_parser("page", help="rebuild review.html from the last scan, routes and applied state (no model call)")
    pg.add_argument("--out", default="out", help="folder of a previous scan (default: out/)")
    rc = sub.add_parser("reconcile", help="account for new, prior and changed-context links; no browser scan or model call")
    rc.add_argument("--out", default="out", help="folder of a previous scan (default: out/)")
    rv = sub.add_parser("review", help="open the review page with automatic saving (local server on 127.0.0.1)")
    rv.add_argument("--out", default="out", help="folder of a previous scan (default: out/)")
    rv.add_argument("--port", type=int, default=8765, help="first port to try (default 8765)")
    rv.add_argument("--no-open", action="store_true", help="do not open a browser window")
    vf = sub.add_parser("verify", help="check that applied links are really at their destinations (files, Firefox, star-sort)")
    vf.add_argument("--out", default="out", help="folder of a previous scan (default: out/)")
    vf.add_argument("--cleanup", action="store_true", help="also list cleanup checks per tab group / bookmark folder")
    vf.add_argument("--missing", action="store_true", help="ask what to do with each group of missing placements")
    vf.add_argument("--rewrite-missing", action="store_true", help="write every missing placement again")
    vf.add_argument("--mark-handled", action="store_true",
                    help="record every missing placement as dealt with (done and removed from its inbox)")
    tt = sub.add_parser("retitle", help="fill untitled bookmarks from Firefox history in the current scan; "
                        "keeps review answers, clears suggestions made without a title")
    tt.add_argument("--out", default="out", help="folder of a previous scan (default: out/)")
    nx = sub.add_parser("next", aliases=["status"], help="where the run stands and the one next action")
    nx.add_argument("--out", default="out", help="folder of a previous scan (default: out/)")
    nx.add_argument("--json", action="store_true", help="machine-readable output")
    return p


def _context(required: bool):
    """yt-extract's destinations, or None when it isn't available and not required."""
    from . import route as rt
    cfg = rt.load_config()
    try:
        yt = rt.yt_extract(cfg)
        return cfg, yt, rt.context(yt)
    except SystemExit:
        if required:
            raise
        return cfg, None, None


def _out(arg: str) -> Path:
    """A relative --out is relative to the tab-rescue folder, so the commands work from anywhere."""
    from .route import REPO
    p = Path(arg).expanduser()
    return p if p.is_absolute() or (Path.cwd() / p / "inventory.json").exists() else REPO / p


def _inventory(out_dir: Path) -> dict:
    p = out_dir / "inventory.json"
    if not p.exists():
        raise SystemExit(f"{p} not found: run `python3 -m tab_rescue scan --auto --out {out_dir}` first")
    return json.loads(p.read_text(encoding="utf-8"))


def run_route(args: argparse.Namespace, out=sys.stdout) -> int:
    from . import route as rt
    out_dir = _out(args.out)
    inv = _inventory(out_dir)
    cfg, yt, ctx = _context(required=True)
    cache_path = out_dir / "routes.json"
    cached = rt.read_json(cache_path)
    if args.redo:
        cached = {k: v for k, v in cached.items()
                  if not any(rt.key(it) == k and (re.search(args.redo, it["host"]) or re.search(args.redo, it["url"]))
                             for it in inv["items"])}
    pending = rt.todo(inv["items"], cached, cfg)
    if args.dry_run:
        noise = sum(1 for it in inv["items"] if rt.noise_reason(it))
        print(f"{len(pending)} items to route ({noise} noise items are proposed as drop without a model call); "
              f"{len(ctx.projects)} projects, {len(ctx.fields)} fields", file=out)
        return 0
    be = rt.backend(yt, cfg, args.model)
    log = lambda m: print(m, file=out, flush=True)  # noqa: E731
    routed, failed = rt.route_items(inv["items"], ctx, be, cache_path, batch=int(cfg["batch"]),
                                    private=cfg["private_hosts"], limit=args.limit,
                                    stack=cfg["stack"], redo=args.redo, log=log, cfg=cfg)
    html = report.rebuild(out_dir, ctx, inv)
    counts: dict[str, int] = {}
    cache = rt.read_json(cache_path)
    for sg in rt.suggestions(inv["items"], cache, cfg, ctx):
        lab = "not routed" if not sg else sg["route"] + (f" {sg['target']}" if sg.get("target") else "")
        counts[lab] = counts.get(lab, 0) + 1
    print("proposed destinations:", file=out)
    for lab, n in sorted(counts.items(), key=lambda x: -x[1])[:25]:
        print(f"  {n:4d}  {lab}", file=out)
    print(f"routed {routed}, failed {failed}\nwrote {html}\n"
          f"Next: `{report.REPO / 'bin' / 'tab-rescue'} review` opens the review page with automatic saving.", file=out)
    return 0 if not failed else 1


def run_handoff(args: argparse.Namespace, out=sys.stdout) -> int:
    from . import handoff
    out_dir = _out(args.out)
    inv = _inventory(out_dir)
    cfg, _, ctx = _context(required=True)
    try:
        if args.command == "route-export":
            from . import status as st
            waiting = [] if (args.new or args.feedback or args.redo) else \
                st.outstanding_requests(out_dir, inv, json.loads((out_dir / "routes.json").read_text(encoding="utf-8"))
                                        if (out_dir / "routes.json").exists() else {})
            if waiting:
                print(f"Request still waiting for its response: {waiting[0]}\n"
                      f"Import the response with route-import, or pass --new to export another batch.", file=out)
                return 0
            path = handoff.export_batch(inv, ctx, cfg, out_dir, limit=args.limit, redo=args.redo,
                                        feedback=Path(args.feedback).expanduser() if args.feedback else None,
                                        keys=Path(args.keys).expanduser() if args.keys else None)
            if path is None:
                print("No eligible items to export.", file=out)
            else:
                print(f"wrote {path}\nGive the assistant only this .request.json, not the private .manifest.json.\n"
                      "Save its JSON response, then route-import RESPONSE --model-label MODEL. "
                      "No model was invoked and no proposals changed.", file=out)
        else:
            response = json.loads(Path(args.response).expanduser().read_text(encoding="utf-8"))
            n = handoff.import_batch(response, inv, ctx, cfg, out_dir, model=args.model_label)
            html = report.rebuild(out_dir, ctx, inv)
            from . import route as rt
            remaining = [it for it in rt.todo(inv["items"], rt.read_json(out_dir / "routes.json"), cfg)
                         if rt.key(it) not in rt.read_json(out_dir / "applied.json")]
            print(f"imported {n} proposals attributed to {args.model_label}\nwrote {html}\n"
                  "No destinations or browser data were changed.", file=out)
            manifest = rt.read_json(out_dir / "agent-routing" / f"{response.get('request_id')}.manifest.json")
            if manifest.get("feedback_file"):
                try:
                    nxt = handoff.export_batch(inv, ctx, cfg, out_dir, feedback=Path(manifest["feedback_file"]))
                except ValueError as exc:   # e.g. some links were applied since: the rule stops here
                    print(f"The review rule's next batch was not exported: {exc}", file=out)
                    return 0
                print(f"next batch of the same review rule: {nxt}" if nxt else
                      "Every untouched link has been re-suggested with the review rule. Reload the review page.", file=out)
            else:
                print(f"{len(remaining)} routing keys still without a suggestion"
                      + (": run route-export for the next batch." if remaining else ". Routing is complete."), file=out)
    except (OSError, ValueError, re.error) as exc:
        print(f"Routing handoff failed: {exc}", file=sys.stderr)
        return 2
    return 0


def run_apply(args: argparse.Namespace, out=sys.stdout) -> int:
    from . import pipeline, route as rt
    out_dir = _out(args.out)
    inv = _inventory(out_dir)
    src = Path(args.decisions).expanduser()
    if not src.exists():
        print(f"{src} not found.", file=sys.stderr)
        return 2
    log = lambda m: print(m, file=out, flush=True)  # noqa: E731
    print(f"applying decisions from {src}" + (" (dry run)" if args.dry_run else ""), file=out)
    try:
        result = pipeline.apply(out_dir, inv, json.loads(src.read_text(encoding="utf-8")), dry=args.dry_run, log=log)
    except pipeline.Rejected as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.dry_run:
        return 0
    counts = result["counts"]
    print(f"recorded {sum(counts.values())} decisions/context updates"
          + ("" if counts else " (everything in this file was already applied)"), file=out)
    print(f"snapshot before apply: {result['snapshot']}", file=out)
    print("verification: " + ", ".join(f"{n} {s}" for s, n in sorted(result.get("verification", {}).items())), file=out)
    report.rebuild(out_dir, _context(required=False)[2], inv)
    return run_next(argparse.Namespace(out=args.out, json=False), out)


def run_verify(args: argparse.Namespace, out=sys.stdout) -> int:
    from . import pipeline, route as rt
    out_dir = _out(args.out)
    inv = _inventory(out_dir)
    v = pipeline.verify_now(out_dir, inv, lambda m: print(m, file=out))
    missing = sorted(k for k, p in v["placements"].items() if p["status"] == "missing" and p["route"] != "reference")
    if missing and (args.rewrite_missing or args.mark_handled or args.missing):
        from . import verify
        groups: dict[str, list[str]] = {}
        for k in missing:
            p = v["placements"][k]
            groups.setdefault(p.get("file") or f"{p['route']} {p['target']}", []).append(k)
        for where, keys in groups.items():
            choice = "r" if args.rewrite_missing else "h" if args.mark_handled else ""
            while choice not in ("r", "h", "s"):
                print(f"\n{len(keys)} links are missing from {where}:", file=out)
                for k in keys[:8]:
                    print(f"    {v['placements'][k]['url']}", file=out)
                if len(keys) > 8:
                    print(f"    … {len(keys) - 8} more", file=out)
                choice = input("Done and removed on purpose (h), write them back (r), or skip (s)? ").strip().lower()[:1]
            if choice == "h":
                print(f"  marked {verify.mark_handled(out_dir, keys)} as handled", file=out)
            elif choice == "r":
                r = pipeline.rewrite_missing(out_dir, inv, keys, lambda m: print(m, file=out))
                print(f"  wrote {r['rewritten']} back", file=out)
        v = pipeline.verify_now(out_dir, inv, lambda m: None)
    print("placements: " + ", ".join(f"{n} {s}" for s, n in sorted(v["summary"].items())), file=out)
    for k, p in v["placements"].items():
        if p["status"] == "missing":
            print(f"  missing  {p['route']} {p['target']}: {p['url']}  ({p['evidence']})", file=out)
    ref = v["reference"]
    print(f"reference: {ref['present']}/{ref['expected']} placements in Firefox ({ref['mode']})"
          + (f"; {len(ref['duplicates'])} duplicate copies" if ref["duplicates"] else ""), file=out)
    if ref.get("file"):
        print(f"  import only the missing ones: {ref['file']}", file=out)
    print(f"wrote {out_dir / 'verification.json'}", file=out)
    if args.cleanup:
        from . import starsort
        cfg = rt.load_config()
        for line in ap_close_plan(inv, rt.read_json(out_dir / "applied.json"), v, starsort.load(out_dir), cfg):
            print(line, file=out)
    return 0


def ap_close_plan(inv, applied, verification, handoffs, cfg):
    from . import cleanup
    return cleanup.plan(inv["items"], applied, inv.get("sources", []), inv.get("previous_items", []),
                        verification, handoffs, cfg)


def run_next(args: argparse.Namespace, out=sys.stdout) -> int:
    from . import status as st, store as store_mod, route as rt
    out_dir = _out(args.out)
    inv = rt.read_json(out_dir / "inventory.json")
    review = None
    if inv and (out_dir / store_mod.FILE).exists():
        s = store_mod.Store(out_dir)
        review = s.get(inv["scan_id"])
        s.close()
    summary = st.summary(out_dir, rt.load_config(), inv, review)
    if getattr(args, "json", False):
        print(json.dumps(summary, ensure_ascii=False, indent=1), file=out)
    else:
        print("\n".join(st.render(summary)), file=out)
    return 0


def collect(firefox_dirs: list[Path], chromium_dirs: list[tuple[str, Path]]) -> tuple[list[Item], list[dict]]:
    items: list[Item] = []
    sources: list[dict] = []
    for browser, d in [*(("firefox", d) for d in firefox_dirs), *chromium_dirs]:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            if browser == "firefox":
                tabs, bms = firefox.load_tabs(d), firefox.load_bookmarks(d)
            else:
                if not chromium.newest_session_files(d):
                    warnings.warn(f"Chromium sessions missing in {d}", stacklevel=2)
                tabs, bms = chromium.load_tabs(d, browser), chromium.load_bookmarks(d, browser)
        items += tabs + bms
        for it in tabs + bms:
            it.profile_path = str(d.resolve())
        messages = list(dict.fromkeys(str(w.message) for w in caught))
        sources.append({"browser": browser, "profile": d.name, "path": str(d.resolve()),
                        "tabs": len(tabs), "bookmarks": len(bms),
                        "read_status": "needs-review" if messages else "read", "warnings": messages})
        for message in messages:
            print(f"warning: {message}", file=sys.stderr)
    return items, sources


def run_scan(args: argparse.Namespace, out=sys.stdout) -> int:
    ff = [Path(p).expanduser() for p in args.firefox]
    ch = [(classify_chromium(Path(p)), Path(p).expanduser()) for p in args.chromium]
    if args.auto:
        aff, ach = discover()
        ff += [p for p in aff if p not in ff]
        ch += [(b, p) for b, p in ach if p not in [q for _, q in ch]]
    if not ff and not ch:
        print("No profiles given or found. Use --auto, --firefox DIR or --chromium DIR.", file=sys.stderr)
        return 2

    items, sources = collect(ff, ch)
    an.analyze(items, stale_days=args.stale_days)

    out_dir = _out(args.out)
    method_note = ""
    vectors = None
    want_embed = args.embed
    if want_embed is None:
        want_embed = embed_mod.model_available(args.ollama)
    elif want_embed and not embed_mod.model_available(args.ollama):
        print("warning: --embed requested but Ollama/nomic-embed-text is not available; using TF-IDF", file=sys.stderr)
        want_embed = False
    t0 = time.time()
    if want_embed and items:
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            vectors = embed_mod.embed_texts([item_text(it) for it in items], out_dir / "embed-cache.json", args.ollama)
        except Exception as exc:  # network/model trouble must never lose the scan
            print(f"warning: embedding failed ({type(exc).__name__}); using TF-IDF", file=sys.stderr)
            vectors = None
    t_embed = time.time() - t0
    t0 = time.time()
    clusters, method = cluster_items(items, vectors)
    t_cluster = time.time() - t0
    unsorted_id = next((c["id"] for c in clusters if c.get("unsorted")), None)
    an.mark_unsorted_for_review(items, unsorted_id)
    summary = an.summarize(items)
    summary["clusters"] = sum(1 for c in clusters if not c.get("unsorted"))
    summary["unsorted_items"] = next((c["size"] for c in clusters if c.get("unsorted")), 0)

    ctx = _context(required=False)[2]
    if (out_dir / "inventory.json").exists():
        from . import snapshot
        snap = snapshot.take(out_dir, "before-scan", [Path(s["path"]) for s in sources if s["browser"] == "firefox"])
        print(f"snapshot (records + read-only browser copies): {snap}", file=out)
    inv_path, html_path = write_outputs(out_dir, items, clusters, summary, method, sources, ctx)

    print(f"sources:", file=out)
    for s in sources:
        print(f"  {s['browser']:9s} {s['profile']:28s} tabs={s['tabs']:5d} bookmarks={s['bookmarks']:5d}", file=out)
    print(f"items: {len(items)} ({summary['tabs']} open tabs, {summary['bookmarks']} bookmarks)", file=out)
    print(f"duplicates: {summary['tab_duplicate_groups']} tab groups ({summary['tab_duplicate_extras']} extra tabs), "
          f"{summary['bookmark_duplicate_groups']} bookmark groups", file=out)
    print(f"temporary tabs: {summary['temporary']}   stale tabs: {summary['stale']}   "
          f"tabs also bookmarked: {summary['already_bookmarked']}", file=out)
    print(f"clusters: {summary['clusters']} (+{summary['unsorted_items']} unsorted items), method={method}, "
          f"embed={t_embed:.1f}s cluster={t_cluster:.1f}s", file=out)
    print(f"recommendations: close={summary['rec_close']} keep={summary['rec_keep']} review={summary['rec_review']}", file=out)
    print(f"wrote {inv_path}\nwrote {html_path}", file=out)
    print(f"Next: {report.REPO / 'bin' / 'tab-rescue'} next   (shows the one next step)", file=out)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "scan":
        return run_scan(args)
    if args.command == "route":
        return run_route(args)
    if args.command in ("route-export", "route-import"):
        return run_handoff(args)
    if args.command == "apply":
        return run_apply(args)
    if args.command == "review":
        from . import server
        out_dir = _out(args.out)
        _inventory(out_dir)
        return server.serve(out_dir, args.port, not args.no_open)
    if args.command == "verify":
        return run_verify(args)
    if args.command in ("next", "status"):
        return run_next(args)
    if args.command == "page":
        out_dir = _out(args.out)
        print(f"wrote {report.rebuild(out_dir, _context(required=False)[2], _inventory(out_dir))}")
        return 0
    if args.command == "retitle":
        from . import retitle
        out_dir = _out(args.out)
        r = retitle.run(out_dir)
        if not r["titled"]:
            print("No untitled bookmark has a title in Firefox history; nothing changed.")
            return 0
        report.rebuild(out_dir, _context(required=False)[2], _inventory(out_dir))
        print(f"Next: {report.REPO / 'bin' / 'tab-rescue'} route   (proposes the {r['rerouted']} retitled links again), "
              "then reload the review page.")
        return 0
    if args.command == "reconcile":
        out_dir = _out(args.out)
        inv = _inventory(out_dir)
        html = report.rebuild(out_dir, _context(required=False)[2], inv)
        from .route import read_json
        rec = read_json(out_dir / "reconciliation.json")
        print("Unique links: " + ", ".join(f"{n} {status}" for status, n in rec["summary"].items()))
        print(f"Source warnings: {sum(len(s.get('warnings', [])) for s in inv['sources'])}")
        print(f"wrote {out_dir / 'reconciliation.json'}\nwrote {html}")
        print("Prior decisions are ledger records, not verification that destination files still contain the link.")
        return 0
    return 2
