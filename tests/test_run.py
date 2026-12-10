"""The finishing half of a run: verification, cleanup gate, durable review state, server, handoffs, status."""

import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tab_rescue import (apply as ap, cleanup, starsort as handoffs, route as rt, server, snapshot, status, store as store_mod,
                        verify)
from tab_rescue.model import KIND_BOOKMARK
from .test_route import ctx, decision, fake_yt, mk


def cfg(**kw):
    return {**rt.DEFAULTS, "reference_folders": {"Tools": "Tools & Resources"}, "stack": {}, **kw}


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.c, self.yt, self.out = ctx(self.root), fake_yt(self.root), self.root / "out"
        ds = [decision("https://a.example/x (1)", "integrate", target="webapp", norm="https://a.example/x (1)"),
              decision("https://b.example/", "learn", field="Psychology", norm="https://b.example"),
              decision("https://c.example/", "drop", norm="https://c.example"),
              decision("https://d.example/", "reference", target="Tools", kind="bookmark", norm="https://d.example")]
        ap.apply(ds, self.c, self.yt, self.out, log=lambda m: None)

    def tearDown(self):
        self.tmp.cleanup()

    def run_verify(self, bookmarks):
        return verify.run(self.out, self.c, self.yt, cfg(), {}, bookmarks=bookmarks)

    def test_destinations_are_read_not_assumed(self):
        v = self.run_verify([{"url": "https://d.example/", "folder": "Bookmarks Menu / tab-rescue reference / Tools & Resources",
                              "title": "D"}])
        status = {k.split("|")[1]: p["status"] for k, p in v["placements"].items()}
        self.assertEqual(status, {"https://a.example/x (1)": "verified", "https://b.example": "verified",
                                  "https://c.example": "not-required", "https://d.example": "verified"})
        self.assertEqual(v["reference"]["mode"], "in-sync")
        inbox = self.root / "webapp" / "INBOX.md"          # the person finishes the task and deletes it
        inbox.write_text("\n".join(l for l in inbox.read_text().splitlines() if "a.example" not in l))
        v = self.run_verify(None)
        key = "tab|https://a.example/x (1)"
        self.assertEqual(v["placements"][key]["status"], "missing")
        self.assertEqual(v["reference"]["mode"], "unreadable")
        self.assertEqual(v["placements"]["bookmark|https://d.example"]["status"], "unverifiable")
        self.assertEqual(verify.mark_handled(self.out, [key]), 1)
        self.assertEqual(self.run_verify(None)["placements"][key]["status"], "handled")

    def test_missing_links_can_be_written_back(self):
        inbox = self.root / "webapp" / "INBOX.md"
        inbox.write_text("# Tab inbox\n\nNewest first.\n")
        self.run_verify(None)
        inv = {"items": [], "sources": []}
        with patch.object(rt, "load_config", return_value=cfg()), patch.object(rt, "yt_extract", return_value=self.yt), \
                patch.object(rt, "context", return_value=self.c):
            from tab_rescue import pipeline
            r = pipeline.rewrite_missing(self.out, inv, ["tab|https://a.example/x (1)"], log=lambda m: None)
        self.assertEqual(r["rewritten"], 1)
        self.assertIn("a.example/x%20(1%29", inbox.read_text())
        self.assertEqual(r["verification"]["verified"], 2)

    def test_inbox_links_count_only_in_the_tabs_section_or_the_old_file(self):
        key = "tab|https://a.example/x (1)"
        inbox = self.root / "webapp" / "INBOX.md"
        entry = next(l for l in inbox.read_text().splitlines() if "a.example" in l)
        inbox.write_text("# Inbox\n\n## Tabs\n\nNewest first.\n\n## YouTube\n\n" + entry + "\n")
        self.assertEqual(self.run_verify(None)["placements"][key]["status"], "missing")
        (self.root / "webapp" / "TAB-INBOX.md").write_text("# Tab inbox\n\n" + entry + "\n")   # not migrated yet
        self.assertEqual(self.run_verify(None)["placements"][key]["status"], "verified")

    def test_a_missing_copy_placement_can_be_marked_handled(self):
        applied = rt.read_json(self.out / "applied.json")
        applied["tab|https://e.example"] = {"route": "drop", "target": "", "url": "https://e.example/",
                                            "copies": {"b2": {"route": "backlog", "target": "Later",
                                                              "url": "https://e.example/", "title": "E"}}}
        rt.write_json(self.out / "applied.json", applied)
        key = "tab|https://e.example#b2"
        self.assertEqual(self.run_verify(None)["placements"][key]["status"], "missing")
        self.assertEqual(verify.mark_handled(self.out, [key]), 1)
        self.assertEqual(self.run_verify(None)["placements"][key]["status"], "handled")
        logs = []
        with patch.object(rt, "load_config", return_value=cfg()), patch.object(rt, "yt_extract", return_value=self.yt), \
                patch.object(rt, "context", return_value=self.c):
            from tab_rescue import pipeline
            rt.write_json(self.out / verify.ACK_FILE, {})
            self.run_verify(None)
            r = pipeline.rewrite_missing(self.out, {"items": [], "sources": []}, [key], log=logs.append)
        self.assertEqual(r["rewritten"], 0)
        self.assertTrue(any("copy placement" in m for m in logs))

    def test_reference_import_mode_depends_on_what_firefox_has(self):
        applied = {f"bookmark|https://r{i}.example": {"route": "reference", "target": "Tools", "url": f"https://r{i}.example/"}
                   for i in range(20)}
        plan = verify.reference_plan(applied, cfg(), [{"url": "https://other.example/", "folder": "Menu", "title": ""}])
        self.assertEqual(plan["mode"], "replace")
        have = [{"url": f"https://r{i}.example/", "folder": "Menu / tab-rescue reference / Tools & Resources", "title": ""}
                for i in range(18)]
        plan = verify.reference_plan(applied, cfg(), have + have[:1])
        self.assertEqual((plan["mode"], len(plan["missing"])), ("by-hand", 2))
        self.assertEqual(plan["duplicates"][0]["copies"], 2)
        plan = verify.reference_plan(applied, cfg(), have[:2])
        self.assertEqual(plan["mode"], "delta")
        self.assertTrue(verify.shelf_matches("A / Books / Wishlist", "Books / Wishlist"))
        self.assertFalse(verify.shelf_matches("A / Books / Wishlist", "Books"))

    def test_learning_links_from_before_learning_records_count(self):
        vault = Path(self.c.vault)
        (vault / "Knowledge" / "Reading").mkdir(parents=True, exist_ok=True)
        (vault / "Knowledge" / "Reading" / "Systems Thinking.md").write_text("- [old](https://old.example/)\n")
        d = {"route": "learn", "field": "Systems Thinking", "url": "https://old.example/"}
        p = verify.check("tab|https://old.example", d, self.c, self.yt, "INBOX.md", None, cfg())
        self.assertEqual(p["status"], "verified")


class CopyDecisionTests(unittest.TestCase):
    """Two copies of one URL with different choices must both count as filed (no endless 'Finish: write N')."""

    def test_each_copy_keeps_its_own_applied_choice(self):
        from tab_rescue import report
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            c, yt, out = ctx(tmp), fake_yt(tmp), tmp / "out"
            two = [{"kind": "bookmark", "folder": "A"}, {"kind": "bookmark", "folder": "B"}]
            keep = decision("https://w.example/", "reference", target="Tools", kind="bookmark", norm="https://w.example",
                            id="b1", sources=two)
            drop = dict(keep, id="b2", route="drop", target="")
            ap.apply([keep, drop], c, yt, out, log=lambda m: None)
            state = rt.read_json(out / "applied.json")["bookmark|https://w.example"]
            self.assertEqual(state["route"], "reference")                        # the link keeps its home
            self.assertEqual(state["copies"]["b2"]["route"], "drop")
            self.assertEqual(ap.apply([keep, drop], c, yt, out, log=lambda m: None), {})   # nothing comes back
            items = [{**mk("https://w.example/", "W", kind=KIND_BOOKMARK, folder=f), "id": i} for f, i in (("A", "b1"), ("B", "b2"))]
            applied = rt.read_json(out / "applied.json")
            routes = [report.compact_item(it, None, applied)["ap"]["decision"]["route"] for it in items]
            self.assertEqual(routes, ["reference", "drop"])
            # a later copy filed elsewhere becomes the primary; unrecorded older copies keep the old home
            ap.apply([dict(keep, id="b3", route="backlog", target="Later")], c, yt, out, log=lambda m: None)
            state = rt.read_json(out / "applied.json")["bookmark|https://w.example"]
            self.assertEqual((state["route"], state["copies"]["*"]["route"]), ("backlog", "reference"))
            self.assertIn("w.example", (out / "reference-bookmarks.html").read_text())

    def test_dropping_a_single_source_link_drops_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            c, yt, out = ctx(tmp), fake_yt(tmp), tmp / "out"
            one = [{"kind": "bookmark", "folder": "A"}]
            keep = decision("https://s.example/", "reference", target="Tools", kind="bookmark", norm="https://s.example",
                            id="b1", sources=one)
            ap.apply([keep], c, yt, out, log=lambda m: None)
            ap.apply([dict(keep, route="drop", target="")], c, yt, out, log=lambda m: None)
            self.assertEqual(rt.read_json(out / "applied.json")["bookmark|https://s.example"]["route"], "drop")

    def test_identical_copies_are_written_once(self):
        """Three bookmark copies of one link with one shared decision: one entry at the destination."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            c, yt, out = ctx(tmp), fake_yt(tmp), tmp / "out"
            three = [{"kind": "bookmark", "folder": "dump"}] * 3
            for route, kw in (("reference", {"target": "Tools"}), ("backlog", {"target": "Later"})):
                url = f"https://{route}.example/"
                base = decision(url, route, kind="bookmark", norm=url.rstrip("/"), id=f"{route}1", sources=three, **kw)
                ap.apply([dict(base, id=f"{route}{n}") for n in (1, 2, 3)], c, yt, out, log=lambda m: None)
            self.assertEqual((out / "reference-bookmarks.html").read_text().count("https://reference.example"), 1)
            written = "".join(f.read_text() for f in tmp.rglob("*.md"))
            self.assertEqual(written.count("https://backlog.example"), 1)



class RetitleTests(unittest.TestCase):
    def test_history_title_replaces_an_address_only_title(self):
        from tab_rescue import firefox
        self.assertEqual(firefox.best_title("https://opensea.io/", "OpenSea", "https://opensea.io/"), "OpenSea")
        self.assertEqual(firefox.best_title("", "OpenSea", "https://opensea.io/"), "OpenSea")
        self.assertEqual(firefox.best_title("My name", "OpenSea", "https://opensea.io/"), "My name")
        self.assertEqual(firefox.best_title("https://x.io", "https://x.io/", "https://x.io/"), "https://x.io")

    def test_retitle_keeps_ids_and_clears_only_unapplied_suggestions(self):
        from tab_rescue import firefox, retitle
        from tab_rescue.model import Item
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            a = {**mk("https://opensea.io/", "https://opensea.io/", kind=KIND_BOOKMARK, folder="dump"), "id": "a1",
                 "browser": "firefox", "profile_path": "/p"}
            b = {**mk("https://filed.example/", "https://filed.example/", kind=KIND_BOOKMARK, folder="dump"), "id": "b1",
                 "browser": "firefox", "profile_path": "/p"}
            inv = {"scan_id": "s", "items": [a, b], "sources": [{"browser": "firefox", "path": "/p"}]}
            rt.write_json(out / "inventory.json", inv)
            rt.write_json(out / "routes.json", {rt.key(a): {"route": "reference", "target": "Unsorted", "source_fingerprint": "old"},
                                                rt.key(b): {"route": "reference", "target": "Tools", "source_fingerprint": "old"}})
            rt.write_json(out / "applied.json", {rt.key(b): {"route": "reference", "target": "Tools"}})
            remembered = [Item(kind=KIND_BOOKMARK, browser="firefox", profile="p", url=u, title=t)
                          for u, t in (("https://opensea.io/", "OpenSea"), ("https://filed.example/", "Filed"))]
            with patch.object(firefox, "load_bookmarks", return_value=remembered):
                r = retitle.run(out, log=lambda m: None)
            self.assertEqual((r["titled"], r["rerouted"]), (2, 1))
            items = rt.read_json(out / "inventory.json")["items"]
            self.assertEqual([(i["id"], i["title"]) for i in items], [("a1", "OpenSea"), ("b1", "Filed")])
            cache = rt.read_json(out / "routes.json")
            self.assertNotIn(rt.key(a), cache)                 # proposed again, now with the title
            self.assertIn(rt.key(b), cache)                    # already filed: untouched
            self.assertTrue(list((out / "snapshots").iterdir()))


class CleanupGateTests(unittest.TestCase):
    def test_sources_need_evidence_and_keep_their_protections(self):
        tab = mk("https://a.example/", "A", group="G")
        ref = mk("https://r.example/", "R", kind=KIND_BOOKMARK, folder="Menu / dump")
        shelf = mk("https://s.example/", "S", kind=KIND_BOOKMARK, folder="Menu / Tools & Resources")
        repo = mk("https://github.com/o/r", "Repo", kind=KIND_BOOKMARK, folder="Menu / dump")
        work = mk("https://dash.example/", "Dash", group="stack")
        items = [tab, ref, shelf, repo, work]
        applied = {rt.key(tab): {"route": "integrate", "target": "webapp"},
                   rt.key(ref): {"route": "reference", "target": "Tools"},
                   rt.key(shelf): {"route": "reference", "target": "Tools"},
                   rt.key(repo): {"route": "drop"},
                   rt.key(work): {"route": "drop"}}
        placements = {rt.key(tab): {"route": "integrate", "target": "webapp", "status": "verified"},
                      rt.key(ref): {"route": "reference", "target": "Tools & Resources", "status": "verified"},
                      rt.key(shelf): {"route": "reference", "target": "Tools & Resources", "status": "verified"}}
        hand = {"github": {repo["norm_url"]: {"status": "exported"}}}
        c = cfg(keep_open={"groups": ["Stack"], "hosts": []})
        got = {it["url"]: why for it, ok, why in cleanup.evaluate(items, applied, {"placements": placements}, hand, [], [], c)}
        self.assertEqual(got, {"https://a.example/": "destination verified", "https://r.example/": "destination verified",
                               "https://s.example/": "this bookmark is the destination",
                               "https://github.com/o/r": "GitHub handoff not in star-sort yet",
                               "https://dash.example/": "stays open"})
        placements[rt.key(tab)]["target"] = "other"           # verified for an older choice: not good enough
        ok = dict((it["url"], ok) for it, ok, _ in cleanup.evaluate(items, applied, {"placements": placements}, hand, [], [], c))
        self.assertFalse(ok["https://a.example/"])

    def test_kept_open_workspace_is_proposed_as_keep(self):
        work = mk("https://dash.example/", "Dash", group="stack")
        c = cfg(keep_open={"groups": ["stack"], "hosts": []})
        self.assertEqual(rt.suggestion(work, {}, c)["route"], "keep")
        self.assertEqual(rt.todo([work], {}, c), [])

    def test_preferences_lead_every_routing_prompt(self):
        it = {**mk("https://a.example/", "A"), "sources": []}
        c = rt.Context(projects=[], modules={}, vault=Path("/v"))
        prompt = rt.user_prompt([it], c, [], preferences=["Music history belongs in Music Theory"])
        self.assertTrue(prompt.startswith("## The reader's confirmed filing preferences"))
        self.assertIn("- Music history belongs in Music Theory", prompt)
        self.assertNotIn("preferences", rt.user_prompt([it], c, []))


class StoreTests(unittest.TestCase):
    def test_saves_are_durable_conflict_safe_retryable_and_undoable(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = store_mod.Store(Path(tmp))
            r1 = s.put("scan", 0, {"a": {"acc": 1}}, [], {})
            self.assertEqual(r1["revision"], 1)
            self.assertEqual(s.put("scan", 0, {"a": {"acc": 1}}, [], {})["revision"], 1)   # retried save: harmless
            with self.assertRaises(store_mod.Conflict):
                s.put("scan", 0, {"other": {}}, [], {})                                   # stale page
            s.put("scan", 1, {"a": {"acc": 1}, "b": {"acc": 1}}, ["q"], {"setup": {"spot": "ok"}}, checkpoint=True)
            s.close()
            s = store_mod.Store(Path(tmp))                                                # survives a restart
            self.assertEqual(s.get("scan")["skipped"], ["q"])
            back = s.undo("scan")
            self.assertEqual((back["state"], back["skipped"], back["undo"]), ({"a": {"acc": 1}}, [], 0))
            self.assertIsNone(s.undo("scan"))
            self.assertEqual(s.get("other")["revision"], 0)
            s.close()

    def test_browser_progress_backup_migrates_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = store_mod.Store(Path(tmp))
            progress = {"format": "tab-rescue-progress", "scanId": "scan", "state": {"a": {"acc": 1}, "b": {"acc": 1}},
                        "sources": {"a": "fp", "b": "old"}, "skipped": ["k"]}
            self.assertEqual(store_mod.import_progress(s, "scan", progress, {"a": "fp", "b": "new"}), 1)
            self.assertEqual(store_mod.import_progress(s, "scan", progress, {"a": "fp"}), 0)
            self.assertEqual(s.get("scan")["state"], {"a": {"acc": 1}})
            s.close()


class HandoffAndSnapshotTests(unittest.TestCase):
    def test_handoff_status_comes_from_star_sort(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            star = tmp / "star"
            (star / "data").mkdir(parents=True)
            c = {"star_sort": str(star)}
            packet = {"exported": "now", "repositories": [{"name": "o/r", "sources": [{"id": "x", "url": "https://github.com/o/r/issues/1"}]}]}
            handoffs.record(tmp, packet, tmp / "p.json", {"x": "https://github.com/o/r/issues/1"})
            self.assertEqual(len(handoffs.pending(handoffs.refresh(tmp, c))), 1)
            (star / "data" / "intake.json").write_text(json.dumps({"repositories": [
                {"name": "o/r", "sources": [{"id": "x", "url": "https://github.com/o/r/issues/1"}]}]}))
            data = handoffs.refresh(tmp, c)
            self.assertEqual(data["github"]["https://github.com/o/r/issues/1"]["status"], "staged")
            (star / "data" / "stars.jsonl").write_text(json.dumps({"name": "O/R"}) + "\n")
            self.assertEqual(handoffs.refresh(tmp, c)["github"]["https://github.com/o/r/issues/1"]["status"], "starred")
            self.assertEqual(handoffs.pending(handoffs.load(tmp)), {})
            # star-sort curates the repo out of its intake: the handoff stays arrived, never back to exported
            (star / "data" / "intake.json").write_text(json.dumps({"repositories": []}))
            (star / "data" / "stars.jsonl").write_text("")
            self.assertEqual(handoffs.refresh(tmp, c)["github"]["https://github.com/o/r/issues/1"]["status"], "starred")
            self.assertEqual(handoffs.pending(handoffs.load(tmp)), {})

    def test_snapshots_copy_records_and_browser_files_and_prune(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            out, profile = tmp / "out", tmp / "profile"
            out.mkdir(); (profile / "sessionstore-backups").mkdir(parents=True)
            (out / "applied.json").write_text("{}")
            (profile / "places.sqlite").write_bytes(b"db")
            (profile / "sessionstore-backups" / "recovery.jsonlz4").write_bytes(b"s")
            s = store_mod.Store(out)
            s.put("scan", 0, {"a": {}}, [], {})
            snap = snapshot.take(out, "test", [profile], s)
            for rel in ("applied.json", "state.sqlite", "firefox-profile/places.sqlite",
                        "firefox-profile/sessionstore-backups/recovery.jsonlz4"):
                self.assertTrue((snap / rel).exists(), rel)
            for _ in range(snapshot.KEEP + 2):
                snapshot.take(out, "again", None, s)
            self.assertEqual(len(list((out / "snapshots").iterdir())), snapshot.KEEP)
            self.assertEqual(snapshot.latest(out)["reason"], "again")
            s.close()


def inventory(tmp: Path) -> dict:
    items = [mk("https://a.example/", "A", group="G"), mk("https://b.example/", "B", kind=KIND_BOOKMARK, folder="Menu")]
    inv = {"scan_id": "scan1", "generated": "2026-11-18T10:00:00", "items": items, "sources": [], "previous_items": [],
           "clusters": [], "summary": {}, "cluster_method": "none"}
    (tmp / "inventory.json").write_text(json.dumps(inv))
    return inv


class StatusTests(unittest.TestCase):
    def test_next_action_follows_the_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            inv = inventory(tmp)
            s = status.summary(tmp, cfg(), inv, None)
            self.assertEqual(s["next"]["id"], "route")
            routes = {rt.key(it): {"route": "drop"} for it in inv["items"]}
            (tmp / "routes.json").write_text(json.dumps(routes))
            self.assertEqual(status.summary(tmp, cfg(), inv, None)["next"]["id"], "review")
            review = {"meta": {"stats": {"open": 0, "ready": 2, "decided": 2, "total": 2}}}
            s = status.summary(tmp, cfg(), inv, review)
            self.assertTrue(s["review_complete"])
            self.assertEqual(s["next"]["id"], "apply")
            (tmp / "applied.json").write_text(json.dumps({rt.key(it): {"route": "drop", "url": it["url"]} for it in inv["items"]}))
            review["meta"]["stats"]["ready"] = 0
            self.assertEqual(status.summary(tmp, cfg(), inv, review)["next"]["id"], "verify")
            (tmp / "verification.json").write_text(json.dumps({
                "placements": {rt.key(it): {"route": "drop", "target": "", "status": "not-required"} for it in inv["items"]},
                "reference": {"mode": "in-sync", "expected": 0, "present": 0, "missing": [], "duplicates": []}}))
            s = status.summary(tmp, cfg(), inv, review)
            self.assertTrue(s["run_complete"])
            self.assertEqual(s["cleanup"]["eligible"], 2)
            self.assertIn("Run complete: yes", "\n".join(status.render(s)))


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)
        inventory(self.out)
        self.app = server.App(self.out, log=lambda m: None)
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.app))
        self.app.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.app.store.close()
        self.tmp.cleanup()

    def call(self, method, path, body=None, token=True, host=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.app.port}{path}", method=method,
                                     data=None if body is None else json.dumps(body).encode())
        if token:
            req.add_header("X-Tab-Rescue-Token", self.app.token)
        if host:
            req.add_header("Host", host)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read()

    def test_api_needs_token_and_loopback_host(self):
        self.assertEqual(self.call("GET", "/api/state", token=False)[0], 403)
        self.assertEqual(self.call("GET", "/api/state", host="evil.example")[0], 403)
        self.assertEqual(self.call("GET", "/api/state")[0], 200)

    def test_page_and_state_round_trip(self):
        with patch("tab_rescue.cli._context", return_value=(None, None, None)):
            code, html = self.call("GET", "/", token=False)
        self.assertEqual(code, 200)
        self.assertIn(self.app.token.encode(), html)
        code, body = self.call("PUT", "/api/state", {"scanId": "scan1", "base": 0, "state": {"x": {"acc": 1}},
                                                      "skipped": [], "meta": {"stats": {"open": 1}}, "checkpoint": True})
        self.assertEqual((code, json.loads(body)["revision"]), (200, 1))
        code, body = self.call("PUT", "/api/state", {"scanId": "scan1", "base": 0, "state": {"y": {}}, "skipped": [], "meta": {}})
        self.assertEqual(code, 409)
        code, body = self.call("PUT", "/api/state", {"scanId": "old-scan", "base": 1, "state": {}, "skipped": [], "meta": {}})
        self.assertEqual((code, json.loads(body)["reload"]), (409, True))
        code, body = self.call("PUT", "/api/state", {"scanId": "scan1", "base": 1, "state": {"x": {"acc": 1}, "y": {}},
                                                      "skipped": [], "meta": {}, "checkpoint": True})
        self.assertEqual(json.loads(self.call("POST", "/api/undo", {})[1])["state"], {"x": {"acc": 1}})
        with patch.object(rt, "load_config", return_value=cfg()):
            st = json.loads(self.call("GET", "/api/status")[1])
        self.assertIn(st["next"]["id"], ("route", "review"))

    def test_feedback_is_saved_on_disk(self):
        with patch("tab_rescue.cli._context", return_value=(cfg(), None, None)):
            code, body = self.call("POST", "/api/feedback", {"feedback": {"format": "tab-rescue-feedback"}})
        self.assertEqual(code, 409)                     # not a valid rule export: saved, but no request made
        self.assertTrue(Path(json.loads(body)["file"]).exists())


if __name__ == "__main__":
    unittest.main()
