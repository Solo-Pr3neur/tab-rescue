import json
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tab_rescue import analyze as an
from tab_rescue import apply as ap
from tab_rescue import report
from tab_rescue import route as rt
from tab_rescue import reconcile
from tab_rescue import handoff, inbox_md, learning
from .fixtures import make_item
from tab_rescue.model import KIND_BOOKMARK


def ctx(tmp: Path) -> rt.Context:
    repo = tmp / "webapp"
    (repo / ".git/info").mkdir(parents=True, exist_ok=True)
    client = tmp / "client"
    (client / ".git/info").mkdir(parents=True, exist_ok=True)
    return rt.Context(
        projects=[{"id": "webapp", "label": "Example web app", "needs": ["hosting"], "path": repo, "sensitive": False},
                  {"id": "client", "label": "Client ERP", "needs": [], "path": client, "sensitive": True},
                  {"id": "infra", "label": "Home infra", "needs": [], "path": Path.home(), "sensitive": False}],
        modules={"m1": "Business modeling", "m2": "Building", "m3": "Marketing", "m4": "Operating"},
        vault=tmp / "vault", fields=["Psychology", "Systems Thinking"], backlog=[],
        rcfg={"venture_os": str(tmp / "vos"), "forge": str(tmp / "forge")})


def fake_yt(tmp: Path) -> SimpleNamespace:
    q, s = tmp / "ideas-queue.jsonl", tmp / "ideas-sent.jsonl"
    read = lambda p: [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []  # noqa: E731
    return SimpleNamespace(
        render=SimpleNamespace(safe=lambda n: re.sub(r"[\\/:]", "-", n)),
        route=SimpleNamespace(MODULES={"m1": ("Business modeling", "component-1"), "m2": ("Building", None),
                                       "m3": ("Marketing", "component-3"), "m4": ("Operating", "component-4")}),
        ideas=SimpleNamespace(QUEUE=q, SENT=s, _read=read, _key=lambda u, t: f"{u}|{t}"))


class FakeBackend:
    alias, kind = "fake", "claude"

    def __init__(self, answer):
        self.answer, self.prompts = answer, []

    def run(self, system, user, schema):
        self.prompts.append(user)
        lines = [json.loads(ln) for ln in user.split("## Items\n", 1)[1].splitlines()]
        return SimpleNamespace(data={"routes": [dict(self.answer(x), i=x["i"]) for x in lines]}, error="", seconds=0.1)


def inventory():
    items = [
        make_item("https://hosting.example/docs", "Hosting docs", group="webapp"),
        make_item("https://hosting.example/docs?utm_source=x", "Hosting docs"),             # duplicate tab -> noise
        make_item("https://duckduckgo.com/?q=x", "x - Search"),
        make_item("https://mail.example.com/inbox/1", "Invoice 42 for a client"),            # private host
        make_item("https://blog.example/attention", "How attention works", kind=KIND_BOOKMARK, folder="Toolbar / read"),
        make_item("https://bank.example/login", "My bank"),                                  # temp (login) -> noise
    ]
    an.analyze(items)
    return [it.to_dict() for it in items]


class CleanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.c = ctx(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_unknown_project_becomes_backlog(self):
        r = rt.clean({"route": "integrate", "target": "nope", "next_step": "x"}, self.c)
        self.assertEqual((r["route"], r["target"]), ("backlog", "nope"))
        self.assertEqual(rt.clean({"route": "integrate", "target": "WebApp"}, self.c)["target"], "webapp")

    def test_learn_modes(self):
        self.assertEqual(rt.clean({"route": "learn", "field": "psychology", "mode": "breadth"}, self.c)["mode"], "depth")
        r = rt.clean({"route": "learn", "field": "Psychology", "mode": "bridge", "bridge_to": "systems thinking"}, self.c)
        self.assertEqual((r["mode"], r["bridge_to"]), ("bridge", "Systems Thinking"))
        r = rt.clean({"route": "learn", "field": "music theory", "mode": "depth"}, self.c)
        self.assertEqual((r["field"], r["mode"]), ("Music Theory", "breadth"))

    def test_bad_values_are_coerced(self):
        self.assertEqual(rt.clean({"route": "teleport"}, self.c)["route"], "drop")
        self.assertEqual(rt.clean({"route": "venture-os", "target": "M9"}, self.c)["target"], "m1")
        r = rt.clean({"route": "reference", "target": "", "next_step": "x", "field": "F"}, self.c)
        self.assertEqual((r["target"], r["next_step"], r["field"]), ("Reference", "", ""))

    def test_secondary_projects_are_validated_without_extra_destinations(self):
        r = rt.clean({"route": "integrate", "target": "webapp",
                      "related_projects": ["client", "client", "webapp", "missing"]}, self.c)
        self.assertEqual(r["related_projects"], ["client"])


class RouteItemsTests(unittest.TestCase):
    def test_duplicate_contexts_are_routed_together_and_private_titles_stay_private(self):
        a = mk("https://mail.example.com/a", "Private original", kind=KIND_BOOKMARK, folder="Dump")
        b = mk("https://mail.example.com/a", "Private second", kind=KIND_BOOKMARK, folder="webapp")
        pending = rt.todo([a, b], {})
        self.assertEqual(len(pending), 1)
        self.assertEqual(len(pending[0]["sources"]), 2)
        description = rt.describe(0, pending[0], [r"^mail\."])
        self.assertNotIn("Private", description)
        self.assertIn("webapp", description)

    def test_routes_only_non_noise_and_caches(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            items = inventory()
            noise = [it["title"] for it in items if rt.noise_reason(it)]
            self.assertIn("x - Search", noise)
            self.assertIn("My bank", noise)
            self.assertEqual(sum(1 for it in items if it["title"] == "Hosting docs" and rt.noise_reason(it)), 1)
            be = FakeBackend(lambda x: {"route": "integrate", "target": "webapp", "next_step": "use it"})
            cache = tmp / "routes.json"
            routed, failed = rt.route_items(items, ctx(tmp), be, cache, batch=2, log=lambda m: None)
            self.assertEqual((routed, failed), (3, 0))
            self.assertEqual(len(be.prompts), 2)
            sent = "\n".join(be.prompts)
            self.assertNotIn("Invoice 42", sent)                 # private title withheld
            self.assertIn("(private)", sent)
            self.assertNotIn("utm_source", sent)                 # never query strings
            self.assertIn('"group": "webapp"', sent)
            self.assertEqual(rt.used({"a": {"route": "learn", "field": "Music Theory", "target": ""},
                                      "b": {"route": "reference", "target": "Accounts"}}),
                             {"fields": ["Music Theory"], "backlog": [], "reference": ["Accounts"]})
            self.assertEqual(rt.route_items(items, ctx(tmp), be, cache, log=lambda m: None), (0, 0))
            self.assertEqual(len(be.prompts), 2)                 # second run is served from the cache

    def test_failed_batch_is_reported_not_cached(self):
        class Broken(FakeBackend):
            def run(self, system, user, schema):
                return SimpleNamespace(data=None, error="boom", seconds=0)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            routed, failed = rt.route_items(inventory(), ctx(tmp), Broken(None), tmp / "r.json", log=lambda m: None)
            self.assertEqual((routed, failed), (0, 3))
            self.assertFalse((tmp / "r.json").exists())


def decision(url, route, title="T", kind="tab", **kw):
    return {"id": "x", "kind": kind, "url": url, "norm": url, "title": title, "group": "", "folder": "",
            "route": route, "target": "", "field": "", "mode": "", "bridge_to": "", "next_step": "", "why": "",
            "one_liner": "", **kw}


class ApplyTests(unittest.TestCase):
    def test_confirming_changed_context_updates_ledger_without_duplicate_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            c, yt, out = ctx(tmp), fake_yt(tmp), tmp / "out"
            original = decision("https://a.example/", "integrate", target="webapp",
                                source_fingerprint="old", sources=[{"folder": "Dump"}])
            ap.apply([original], c, yt, out, log=lambda m: None)
            path = tmp / "webapp/INBOX.md"
            before = path.read_bytes()
            updated = {**original, "sources": [{"folder": "webapp"}], "source_fingerprint": "new"}
            self.assertEqual(ap.apply([updated], c, yt, out, log=lambda m: None),
                             {"context updated (no duplicate task)": 1})
            self.assertEqual(path.read_bytes(), before)
            state = rt.read_json(out / "applied.json")["tab|https://a.example/"]
            self.assertEqual(state["source_fingerprint"], "new")
            self.assertEqual(state["previous_decisions"][0]["sources"], original["sources"])
            self.assertEqual(ap.apply([updated], c, yt, out, log=lambda m: None), {})

    def test_each_content_edit_is_detected_independently(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            c, yt, out = ctx(tmp), fake_yt(tmp), tmp / "out"
            d = decision("https://a.example/", "learn", field="Psychology", mode="depth")
            ap.apply([d], c, yt, out, log=lambda m: None)
            for change in ({"note": "New note"}, {"related_projects": ["webapp"]},
                           {"mode": "bridge", "bridge_to": "Systems Thinking"}, {"note": ""}):
                d = {**d, **change}
                self.assertEqual(sum(ap.apply([d], c, yt, out, log=lambda m: None).values()), 1)
                self.assertEqual(ap.apply([d], c, yt, out, log=lambda m: None), {})

    def test_unsent_idea_note_is_updated_but_sent_idea_amendment_is_explicit_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            c, yt, out = ctx(tmp), fake_yt(tmp), tmp / "out"
            d = decision("https://a.example/", "intake", note="First")
            ap.apply([d], c, yt, out, log=lambda m: None)
            edited = {**d, "note": "Second"}
            ap.apply([edited], c, yt, out, log=lambda m: None)
            records = yt.ideas._read(yt.ideas.QUEUE)
            self.assertEqual(len(records), 1)
            self.assertIn("Second", records[0]["detail"])
            self.assertNotIn("First", records[0]["detail"])
            yt.ideas.SENT.write_text(json.dumps(records[0]) + "\n")
            before = (out / "applied.json").read_bytes()
            with self.assertRaisesRegex(ValueError, "Idea already sent"):
                ap.apply([{**edited, "note": "Third"}], c, yt, out, log=lambda m: None)
            self.assertEqual((out / "applied.json").read_bytes(), before)

    def test_field_note_and_relevance_edits_reapply_and_preserve_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            c, yt, out = ctx(tmp), fake_yt(tmp), tmp / "out"
            original = decision("https://a.example/", "learn", field="Psychology", note="First",
                                sources=[{"folder": "Dump / November"}])
            ap.apply([original], c, yt, out, log=lambda m: None)
            edited = {**original, "field": "Systems Thinking", "note": "Second",
                      "related_projects": ["webapp", "client"]}
            self.assertEqual(sum(ap.apply([edited], c, yt, out, log=lambda m: None).values()), 1)
            text = (c.vault / "Knowledge/Learning" / f"{learning.record_id(edited['norm'])}.md").read_text()
            self.assertIn("Second", text)
            self.assertIn("Also relevant to: client, webapp", text)
            saved = rt.read_json(out / "applied.json")["tab|https://a.example/"]
            self.assertEqual(saved["sources"], original["sources"])
            self.assertEqual(saved["previous_decisions"][0]["field"], "Psychology")
            self.assertEqual(ap.apply([edited], c, yt, out, log=lambda m: None), {})
            self.assertFalse((tmp / "webapp/INBOX.md").exists())

    def test_duplicate_decisions_in_one_export_are_written_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            d = decision("https://a.example/", "integrate", target="webapp")
            counts = ap.apply([d, d], ctx(tmp), fake_yt(tmp), tmp / "out", log=lambda m: None)
            self.assertEqual(sum(counts.values()), 1)
            self.assertEqual((tmp / "webapp/INBOX.md").read_text().count("https://a.example/"), 1)

    def test_kept_pinned_and_merely_bookmarked_tabs_block_group_closure(self):
        kept = mk("https://example.org/kept", "Kept", group="G")
        pinned = mk("https://example.org/pinned", "Pinned", group="G", pinned=True)
        tab = mk("https://example.org/bookmarked", "Tab", group="G")
        bookmark = mk(tab["url"], "Bookmark", kind=KIND_BOOKMARK)
        state = {rt.key(kept): {"route": "keep"}, rt.key(pinned): {"route": "learn"}}
        self.assertNotIn("CLOSE", "\n".join(ap.close_plan([kept, pinned, tab, bookmark], state)))

    def test_changed_context_and_source_warnings_block_closure(self):
        old = mk("https://example.org/a", "A", group="Before")
        changed = dict(old, group="After")
        state = {rt.key(old): {"route": "integrate", "target": "webapp"}}
        self.assertNotIn("CLOSE", "\n".join(ap.close_plan([changed], state, previous_items=[old])))
        warnings = [{"browser": old["browser"], "profile": old["profile"], "warnings": ["partial read"]}]
        self.assertNotIn("CLOSE", "\n".join(ap.close_plan([old], state, warnings)))

    def test_writes_each_destination_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            c, yt, out = ctx(tmp), fake_yt(tmp), tmp / "out"
            (tmp / "vos" / "component-3").mkdir(parents=True)
            decs = [
                decision("https://a.example/", "integrate", "Hosting docs", target="webapp", next_step="add it", why="w"),
                decision("https://b.example/", "integrate", "Client CRM", target="client"),
                decision("https://c.example/", "integrate", "Router", target="infra"),
                decision("https://d.example/", "learn", "Attention", field="Psychology", mode="depth", next_step="read"),
                decision("https://e.example/", "learn", "Scales", field="Music Theory", mode="breadth"),
                decision("https://f.example/", "reference", "Bank", target="Accounts"),
                decision("https://g.example/", "intake", "Shop idea", one_liner="For x, y so that z"),
                decision("https://h.example/", "venture-os", "Funnels", target="m3"),
                decision("https://i.example/", "backlog", "Lib", target="Cli Tool"),
                decision("https://j.example/", "drop", "Gone"),
            ]
            youtube = "## YouTube\n\nNewest first. Written by yt-extract.\n\n- [ ] **A video item** (https://youtu.be/x)\n"
            (tmp / "webapp" / "INBOX.md").write_text("# Inbox\n\nOne section per source.\n\n" + youtube)
            counts = ap.apply(decs, c, yt, out, log=lambda m: None)
            self.assertEqual(sum(counts.values()), 10)
            inbox = (tmp / "webapp" / "INBOX.md").read_text()
            self.assertIn("[Hosting docs](https://a.example/)", inbox_md.section_text(tmp / "webapp" / "INBOX.md", "Tabs"))
            self.assertTrue(inbox.startswith("# Inbox\n\nOne section per source.\n\n" + youtube))   # other section untouched
            self.assertIn("Funnels", inbox_md.section_text(tmp / "vos/component-3/INBOX.md", "Tabs"))
            self.assertIn("add it", inbox)
            self.assertIn("INBOX.md", (tmp / "client/.git/info/exclude").read_text())   # client repo: kept out of git
            self.assertFalse((tmp / "webapp/.git/info/exclude").exists())
            self.assertIn("Router", (c.vault / "Next/Dev - infra.md").read_text())          # home dir is not a repo
            record = c.vault / "Knowledge/Learning" / f"{learning.record_id('https://d.example/')}.md"
            self.assertIn("### Understand\n\n- [ ] read", record.read_text())
            self.assertIn(f"[[Knowledge/Learning/{record.stem}|Attention]]",
                          (c.vault / "Knowledge/Reading/Psychology.md").read_text())
            self.assertIn("type: field", (c.vault / "Knowledge/Music Theory.md").read_text())  # breadth opens a field
            self.assertIn("[[Reading/Music Theory|reading queue]]", (c.vault / "Knowledge/Music Theory.md").read_text())
            self.assertRegex((c.vault / "Next/Dev - Backlog.md").read_text(), r"(?m)^- \[ \] \*\*Cli Tool\*\*: ")
            self.assertIn("Funnels", (tmp / "vos/component-3/INBOX.md").read_text())
            q = [json.loads(x) for x in yt.ideas.QUEUE.read_text().splitlines()]
            self.assertEqual((q[0]["origin"], q[0]["one_liner"]), ("browser tab", "For x, y so that z"))
            self.assertIn('HREF="https://f.example/"', (out / "reference-bookmarks.html").read_text())

            before = (tmp / "webapp" / "INBOX.md").read_text()
            self.assertEqual(ap.apply(decs, c, yt, out, log=lambda m: None), {})              # idempotent
            self.assertEqual((tmp / "webapp" / "INBOX.md").read_text(), before)
            self.assertEqual(len(yt.ideas.QUEUE.read_text().splitlines()), 1)

            moved = [dict(decs[0], route="learn", target="", field="Psychology")]
            self.assertEqual(sum(ap.apply(moved, c, yt, out, log=lambda m: None).values()), 1)  # a move re-applies

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            counts = ap.apply([decision("https://a.example/", "integrate", target="webapp")], ctx(tmp), fake_yt(tmp),
                              tmp / "out", dry=True, log=lambda m: None)
            self.assertEqual(counts, {"webapp repo": 1})
            self.assertFalse((tmp / "webapp/INBOX.md").exists())
            self.assertFalse((tmp / "out").exists())

    def test_close_plan(self):
        items = inventory()
        applied = {f"{it['kind']}|{it['norm_url']}": {"route": "drop"} for it in items if it["kind"] == "tab"}
        plan = "\n".join(ap.close_plan(items, applied))
        self.assertIn("ready    webapp: 1/1 tabs", plan)      # explicit drops need no destination
        self.assertIn("Bookmark folders whose bookmarks are all verified or dropped", plan)
        for word in ("DELETE", "EMPTY", "CLOSE"):
            self.assertNotIn(word, plan)


class PayloadTests(unittest.TestCase):
    def test_payload_carries_routes_and_applied(self):
        items = inventory()
        routes = {rt.key(items[0]): {"route": "integrate", "target": "webapp", "next_step": "go"}}
        applied = {rt.key(items[0]): {"route": "integrate", "target": "webapp"}}
        p = report.build_payload(items, [], {}, "tfidf", "sid", routes, applied, {"projects": [{"id": "webapp", "label": "x"}]})
        first = p["items"][0]
        self.assertEqual(first["s"], {"r": "integrate", "t": "webapp", "x": "go"})
        self.assertEqual(first["ap"]["t"], "webapp")
        self.assertEqual(first["ap"]["choice"], {"r": "integrate", "t": "webapp"})
        self.assertEqual(p["items"][2]["s"]["r"], "drop")       # search page: noise
        self.assertEqual(p["items"][2]["s"]["z"], 1)
        self.assertNotIn("s", p["items"][4])                    # bookmark not routed yet
        self.assertEqual(p["ctx"]["projects"][0]["id"], "webapp")

    def test_unknown_copy_with_conflicting_learning_history_requires_review(self):
        it = inventory()[0]
        variants = [{"id": "other-one", "route": "learn", "field": "History"},
                    {"id": "other-two", "route": "learn", "field": "Music Theory"}]
        record = {"route": "learn", "field": "Music Theory", "learning_decisions": variants}
        result = report.compact_item(it, applied={rt.key(it): record})
        self.assertIn("review_required", result["ap"])
        self.assertNotIn("choice", result["ap"])
        variants[0]["id"] = it["id"]
        result = report.compact_item(it, applied={rt.key(it): record})
        self.assertNotIn("review_required", result["ap"])
        self.assertEqual(result["ap"]["choice"]["f"], "History")


class StackAndPinnedTests(unittest.TestCase):
    def test_pinned_tab_stays_open_without_model(self):
        items = inventory()
        it = dict(items[0], pinned=True)
        self.assertEqual(rt.suggestion(it, {})["route"], "keep")
        self.assertNotIn(rt.key(it), {rt.key(x) for x in rt.todo([it], {})})

    def test_noise_category(self):
        self.assertEqual(rt.noise_category("duplicate tab (2 open copies); already bookmarked (safe to close)"), "Duplicate tabs")
        self.assertEqual(rt.noise_category("search results page"), "Search results")

    def test_stack_console_is_filed_under_stack(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            items = inventory()
            items[0] = dict(items[0], host="dash.hosting.example", url="https://dash.hosting.example/projects/1")
            be = FakeBackend(lambda x: {"route": "reference", "target": "Hosting"})
            rt.route_items(items, ctx(tmp), be, tmp / "r.json", stack={"Hoster": r"hosting\.example$"}, log=lambda m: None)
            self.assertIn('"stack": "Hoster"', be.prompts[0])
            self.assertEqual(rt.read_json(tmp / "r.json")[rt.key(items[0])]["target"], "Stack / Hoster")

    def test_reference_html_nests_folders(self):
        out = ap.reference_html([{"url": "https://a.example/", "title": "A", "target": "Stack / Vercel"},
                                 {"url": "https://b.example/", "title": "B", "target": "Tools"}])
        self.assertLess(out.index("<H3>Stack</H3>"), out.index("<H3>Vercel</H3>"))
        self.assertIn("<H3>Tools</H3>", out)


def mk(*a, **k) -> dict:
    items = [make_item(*a, **k)]
    an.analyze(items)
    return items[0].to_dict()


class ReaderRulesTests(unittest.TestCase):
    """Rules on top of the model's answer: stack consoles, YouTube, merged fields, the page itself."""

    STACK = {"Hoster": {"host": r"(^|\.)hosting\.example$", "console": "https://dash.hosting.example/"},
             "Code": {"host": r"^code\.example$", "console": "https://code.example/", "path": r"^/?$|^/settings(/|$)"}}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ctx = ctx(Path(self.tmp.name))
        self.ctx.areas = {"dev": "https://youtube.example/pl1", "knowledge": "", "dump": ""}

    def tearDown(self):
        self.tmp.cleanup()

    def sg(self, items, cache, cfg=None):
        return rt.suggestions(items, cache, cfg or {"stack": self.STACK}, self.ctx)

    def test_docs_are_not_stack_pages(self):
        self.assertEqual(rt.stack_service("hosting.example", self.STACK, "/docs/start"), "")
        self.assertEqual(rt.stack_service("dash.hosting.example", self.STACK, "/project/1/logs"), "Hoster")
        self.assertEqual(rt.stack_service("code.example", self.STACK, "/someone/repo"), "")
        self.assertEqual(rt.stack_service("code.example", self.STACK, "/settings/tokens"), "Code")

    def test_stack_consoles_fold_into_one_link(self):
        a = mk("https://dash.hosting.example/project/1", "Project 1")
        b = mk("https://code.example/someone/repo", "someone/repo", kind=KIND_BOOKMARK)
        cache = {rt.key(a): {"route": "reference", "target": "Stack / Hoster"},
                 rt.key(b): {"route": "reference", "target": "Tools"}}
        sa, sb = self.sg([a, b], cache)
        self.assertEqual((sa["route"], sa["category"]), ("drop", "Stack console pages"))
        self.assertEqual(sb["target"], "Tools")
        links = rt.stack_links({"stack": self.STACK})
        self.assertEqual({x["url"] for x in links}, {"https://dash.hosting.example/", "https://code.example/"})

    def test_stack_policy_keeps_model_attribution_relevance_and_caution(self):
        it = mk("https://dash.hosting.example/query/1", "Query")
        cache = {rt.key(it): {"route": "reference", "target": "Stack / Hoster", "model": "gpt-6.1-sol",
                              "related_projects": ["webapp"], "why": "Check unsaved work before closing"}}
        sg = self.sg([it], cache)[0]
        self.assertEqual(sg["route"], "drop")
        self.assertEqual(sg["model"], "gpt-6.1-sol")
        self.assertEqual(sg["related_projects"], ["webapp"])
        self.assertIn("Check unsaved work", sg["why"])

    def test_same_console_twice(self):
        a = mk("https://console.cloud.example/a", "A")
        b = mk("https://console.cloud.example/b", "B", kind=KIND_BOOKMARK)
        cache = {rt.key(a): {"route": "reference", "target": "Accounts"}, rt.key(b): {"route": "reference", "target": "Accounts"}}
        sa, sb = self.sg([a, b], cache)
        self.assertEqual(sa["route"], "reference")
        self.assertEqual(sb["category"], "Same console twice")

    def test_youtube_goes_to_a_playlist(self):
        v = mk("https://www.youtube.com/watch?v=abc", "A talk")
        w = mk("https://www.youtube.com/watch?v=def", "Noise video")
        cache = {rt.key(v): {"route": "learn", "field": "Psychology", "mode": "depth", "next_step": "watch it"},
                 rt.key(w): {"route": "drop", "why": "no value"}}
        sv, sw = self.sg([v, w], cache)
        self.assertEqual((sv["route"], sv["target"], sv["next_step"]), ("video", "knowledge", "watch it"))
        self.assertEqual(sw["route"], "drop")
        sv = self.sg([v], {rt.key(v): {"route": "venture-os", "target": "m1"}})[0]
        self.assertEqual(sv["target"], "dump")                   # no business playlist configured

    def test_merged_fields(self):
        a = mk("https://x.example/ds", "Raft explained")
        cache = {rt.key(a): {"route": "learn", "field": "Distributed Systems", "mode": "bridge", "bridge_to": "Software Design"}}
        cfg = {"stack": {}, "merge_fields": {"distributed systems": "Software Architecture",
                                             "Software Design": "Software Architecture"}}
        s = self.sg([a], cache, cfg)[0]
        self.assertEqual((s["field"], s["mode"], s["bridge_to"]), ("Software Architecture", "depth", ""))
        self.assertEqual(cache[rt.key(a)]["field"], "Distributed Systems")   # the cache is not rewritten

    def test_review_page_stays_open(self):
        it = mk("file:///home/u/Dev/projects/tab-rescue/out/review.html", "tab-rescue")
        self.assertEqual(rt.suggestion(it, {})["route"], "keep")


class ApplyExtrasTests(unittest.TestCase):
    def test_duplicate_learning_bookmarks_keep_distinct_subject_choices(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            c, yt, out = ctx(tmp), fake_yt(tmp), tmp / "out"
            original = decision("https://course.example", "learn", "Courses", kind="bookmark",
                                field="History", mode="breadth", source_fingerprint="old")
            other = {**original, "id": "second", "field": "Music Theory", "mode": "depth"}
            ap.apply([original, other], c, yt, out, log=lambda _: None)
            path = next((c.vault / "Knowledge/Learning").glob("*.md"))
            self.assertIn("Subjects: History, Music Theory", path.read_text())
            state = rt.read_json(out / "applied.json")
            variants = state["bookmark|https://course.example"]["learning_decisions"]
            self.assertEqual({v["field"] for v in variants}, {"History", "Music Theory"})
            for d in (original, other):
                item = mk(d["url"], "Courses", kind="bookmark")
                item["id"] = d["id"]
                payload = report.compact_item(item, applied=state)["ap"]["decision"]
                self.assertEqual(payload["field"], d["field"])
            snapshot = {p: p.read_bytes() for p in c.vault.rglob("*.md")}
            self.assertEqual(ap.apply([original, other], c, yt, out, log=lambda _: None), {})
            self.assertEqual(snapshot, {p: p.read_bytes() for p in c.vault.rglob("*.md")})
            ap.apply([{**other, "source_fingerprint": "new"}], c, yt, out, log=lambda _: None)
            state = rt.read_json(out / "applied.json")
            second = next(v for v in state["bookmark|https://course.example"]["learning_decisions"]
                          if v["id"] == "second")
            self.assertEqual(second["source_fingerprint"], "new")
            self.assertEqual(snapshot, {p: p.read_bytes() for p in c.vault.rglob("*.md")})

    def test_one_learning_record_for_reading_and_practice_preserves_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            c, yt, out = ctx(tmp), fake_yt(tmp), tmp / "out"
            learn = decision("https://http.example/cache", "learn", "HTTP caching",
                             field="Web Fundamentals", mode="depth", next_step="Explain cache validation")
            practice = {**learn, "kind": "bookmark", "route": "practice", "field": "Software Craft",
                        "next_step": "Implement conditional requests", "note": "Use a local test server"}
            ap.apply([learn, practice], c, yt, out, log=lambda _: None)
            records = list((c.vault / "Knowledge/Learning").glob("*.md"))
            self.assertEqual(len(records), 1)
            record = records[0]
            body = record.read_text()
            self.assertIn("Computer Science", body)
            self.assertIn("Software Craft", body)
            self.assertIn("Web Fundamentals", body)
            self.assertIn("Activities: understand, practise", body)
            self.assertIn("- [ ] Explain cache validation", body)
            self.assertIn("- [ ] Implement conditional requests", body)
            self.assertIn("Not assessed yet.", body)
            indexes = [c.vault / "Knowledge/Reading/Web Fundamentals.md",
                       c.vault / "Knowledge/Reading/Software Craft.md", c.vault / "Next/Dev - Practice.md"]
            for index in indexes:
                self.assertIn(f"[[Knowledge/Learning/{record.stem}|HTTP caching]]", index.read_text())
                self.assertNotIn("- [ ]", index.read_text())
                self.assertNotIn("Implement conditional requests", index.read_text())
            record.write_text(body.replace("- [ ] Implement conditional requests",
                                           "- [x] Implement conditional requests") + "My result: 304 received.\n")
            ap.apply([{**practice, "note": "Updated filing note"}], c, yt, out, log=lambda _: None)
            self.assertIn("My result: 304 received.", record.read_text())
            self.assertIn("- [x] Implement conditional requests", record.read_text())
            self.assertIn("Updated filing note", record.read_text())
            self.assertEqual(list((c.vault / "Knowledge/Learning").glob("*.md")), records)
            for index in indexes:
                self.assertEqual(index.read_text().count(f"[[Knowledge/Learning/{record.stem}|"), 1)
            snapshot = {p: p.read_bytes() for p in c.vault.rglob("*.md")}
            ap.apply([learn, {**practice, "note": "Updated filing note"}], c, yt, out, log=lambda _: None)
            self.assertEqual({p: p.read_bytes() for p in c.vault.rglob("*.md")}, snapshot)

    def test_learning_keeps_legacy_applied_notes_until_explicit_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            c, yt, out = ctx(tmp), fake_yt(tmp), tmp / "out"
            d = decision("https://old.example", "practice", field="Software Craft")
            rt.write_json(out / "applied.json", {
                "tab|https://old.example": {**ap.decision_details(d), "url": d["url"], "title": "Old"}})
            legacy = c.vault / "Next/Dev - Practice.md"
            legacy.parent.mkdir(parents=True)
            legacy.write_text("- [x] Existing exercise with my results\n")
            before = legacy.read_bytes()
            self.assertEqual(ap.apply([d], c, yt, out, log=lambda _: None), {})
            self.assertEqual(legacy.read_bytes(), before)
            self.assertFalse((c.vault / "Knowledge/Learning").exists())

    def test_reference_folder_consolidation_preserves_decisions_and_annotations(self):
        entries = [
            {"url": "https://assets.example", "title": "Images", "target": "Design / Assets",
             "note": "Check license", "related_projects": ["forge"]},
            {"url": "https://inspiration.example", "title": "Portfolio", "target": "Design / Inspiration"},
            {"url": "https://books.example", "title": "Wishlist", "target": "Books / Wishlist"},
        ]
        before = json.dumps(entries, sort_keys=True)
        folders = {"Design": "Design & Creativity", "Books": "Books",
                   "Books / Wishlist": "Books / Wishlist"}
        html = ap.reference_html(entries, folders)
        self.assertEqual(html.count("<H3>Design &amp; Creativity</H3>"), 1)
        self.assertNotIn("<H3>Assets</H3>", html)
        self.assertNotIn("<H3>Inspiration</H3>", html)
        self.assertIn("<H3>Wishlist</H3>", html)
        self.assertIn("<DD>Check license", html)
        self.assertIn("Also relevant to: forge", html)
        self.assertEqual(html.count("<DT><A HREF="), len(entries))
        self.assertEqual(json.dumps(entries, sort_keys=True), before)
        self.assertEqual(rt.reference_target("Designing", folders), "Designing")
        self.assertEqual(rt.reference_target("Design & Creativity", folders), "Design & Creativity")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            c, yt = ctx(tmp), fake_yt(tmp)
            d = {"kind": "bookmark", "url": "https://assets.example", "norm": "https://assets.example",
                 "route": "reference", "target": "Design / Assets", "note": "Check license"}
            ap.apply([d], c, yt, tmp / "out", reference_folders=folders, log=lambda _: None)
            state = rt.read_json(tmp / "out/applied.json")
            self.assertEqual(state["bookmark|https://assets.example"]["target"], "Design / Assets")
            self.assertIn("Design &amp; Creativity", (tmp / "out/reference-bookmarks.html").read_text())
            self.assertEqual(ap.apply([d], c, yt, tmp / "out", reference_folders=folders,
                                      log=lambda _: None), {})

    def test_reference_export_deduplicates_same_shelf_without_losing_annotations(self):
        entries = [
            {"url": "https://example.com/doc", "title": "Doc", "target": "Tools",
             "note": "Try this", "related_projects": ["forge"]},
            {"url": "https://example.com/doc", "title": "Doc again", "target": "Technology",
             "note": "Read licensing", "related_projects": ["forge", "infra"]},
            {"url": "https://example.com/doc", "title": "Doc third copy", "target": "Tools",
             "note": "Try this"},
            {"url": "https://example.com/doc#section", "title": "Specific section", "target": "Tools"},
            {"url": "https://example.com/doc", "title": "Career use", "target": "Career"},
        ]
        before = json.dumps(entries, sort_keys=True)
        html = ap.reference_html(entries, {"Tools": "Tools & Resources",
                                           "Technology": "Tools & Resources"})
        self.assertEqual(html.count("<DT><A HREF="), 3)
        self.assertEqual(html.count('<A HREF="https://example.com/doc">'), 2)
        self.assertIn('HREF="https://example.com/doc#section"', html)
        self.assertEqual(html.count("<DD>Try this"), 1)
        self.assertIn("<DD>Read licensing", html)
        self.assertIn("Also relevant to: forge, infra", html)
        self.assertEqual(json.dumps(entries, sort_keys=True), before)

    def test_note_video_and_stack_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            c = ctx(tmp)
            c.areas = {"knowledge": "https://youtube.example/pl"}
            dec = [
                {"kind": "tab", "url": "https://design.example/", "norm": "https://design.example", "title": "Nice site",
                 "route": "integrate", "target": "webapp", "next_step": "", "why": "moved by hand",
                 "note": "inspiration for personal brand pages"},
                {"kind": "tab", "url": "https://www.youtube.com/watch?v=abc", "norm": "https://youtube.com/watch?v=abc",
                 "title": "A talk", "route": "video", "target": "knowledge", "note": "deep work"},
                {"kind": "bookmark", "url": "https://tool.example/", "norm": "https://tool.example", "title": "Tool",
                 "route": "reference", "target": "Tools", "note": "invoice tool"},
            ]
            stack = [{"title": "Hoster", "url": "https://dash.hosting.example/", "target": "Stack"}]
            yt = fake_yt(tmp)
            yt.root = tmp / "yt"
            counts = ap.apply(dec, c, yt, tmp / "out", log=lambda m: None, stack=stack)
            q = (tmp / "yt" / "state" / "queue" / "knowledge.txt").read_text()
            self.assertEqual(q, "https://www.youtube.com/watch?v=abc\tA talk\n")
            ap.apply(dec, c, yt, tmp / "out", log=lambda m: None, stack=stack)          # again: no duplicate
            self.assertEqual((tmp / "yt" / "state" / "queue" / "knowledge.txt").read_text(), q)
            self.assertEqual(counts["youtube · knowledge"], 1)
            inbox = (tmp / "webapp" / "INBOX.md").read_text()
            self.assertIn("inspiration for personal brand pages", inbox)
            self.assertNotIn("moved by hand", inbox)
            vids = (tmp / "out" / "youtube-playlists.md").read_text()
            self.assertIn("## knowledge · [playlist](https://youtube.example/pl)", vids)
            self.assertIn("deep work", vids)
            ref = (tmp / "out" / "reference-bookmarks.html").read_text()
            self.assertIn("<H3>Stack</H3>", ref)
            self.assertIn("<DD>invoice tool", ref)


class ClosePlanRootsTests(unittest.TestCase):
    def test_folders_need_verified_destinations_and_never_get_delete_instructions(self):
        items = [{"kind": "bookmark", "norm_url": f"https://x.example/{i}", "url": f"https://x.example/{i}", "folder": f}
                 for i, f in enumerate(["Bookmarks Toolbar", "Bookmarks Toolbar / tools", "Bookmarks Toolbar / tools / cms",
                                        "Bookmarks Toolbar / misc"])]
        applied = {f"bookmark|https://x.example/{i}": {"route": "reference", "target": "Tools", "url": f"https://x.example/{i}"}
                   for i in range(3)}
        plan = "\n".join(ap.close_plan(items, applied))
        self.assertIn("all verified or dropped: 0 of 4", plan)   # applied but unverified: nothing is ready
        verification = {"placements": {k: {"route": "reference", "target": "Tools", "status": "verified"}
                                       for k in applied}}
        plan = "\n".join(ap.close_plan(items, applied, verification=verification))
        self.assertIn("ready    Bookmarks Toolbar: 1 bookmarks  (built-in folder: remove only its loose bookmarks)", plan)
        self.assertIn("ready    Bookmarks Toolbar / tools: 1 bookmarks", plan)
        self.assertNotIn("Bookmarks Toolbar / misc", plan.split("dropped")[1])
        for word in ("DELETE", "EMPTY"):
            self.assertNotIn(word, plan)
        verification["placements"]["bookmark|https://x.example/1"]["status"] = "missing"
        self.assertNotIn("ready    Bookmarks Toolbar / tools:", "\n".join(ap.close_plan(items, applied, verification=verification)))


class LastExportTests(unittest.TestCase):
    def test_compact_item_carries_last_export(self):
        it = inventory()[0]
        d = report.compact_item(it, {"route": "learn", "field": "Psychology"}, None, {it["id"]: "learn||Psychology"})
        self.assertEqual(d["ex"], "learn||Psychology")
        self.assertEqual(d["s"]["f"], "Psychology")


    def test_server_export_folder_counts_and_the_newest_file_wins(self):
        import os
        from unittest import mock
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as out:
            downloads, exports = Path(home) / "Downloads", Path(out) / "exports"
            downloads.mkdir()
            exports.mkdir()
            def write(path, route, mtime):
                path.write_text(json.dumps({"scanId": "s1", "decisions": [{"id": "a", "route": route}]}))
                os.utime(path, (mtime, mtime))
            write(downloads / "tab-rescue-decisions.json", "learn", 1000)
            write(exports / "decisions-20261210T100000.json", "drop", 2000)
            with mock.patch.object(Path, "home", return_value=Path(home)):
                self.assertTrue(report.last_export("s1")["a"].startswith("learn|"))       # Downloads only
                self.assertTrue(report.last_export("s1", Path(out))["a"].startswith("drop|"))  # server export is newer
                write(downloads / "tab-rescue-decisions(1).json", "keep", 3000)
                self.assertTrue(report.last_export("s1", Path(out))["a"].startswith("keep|"))
                self.assertEqual(report.last_export("other-scan", Path(out)), {})


class ReconcileTests(unittest.TestCase):
    def test_tab_title_or_window_change_is_not_a_context_change(self):
        old = mk("https://example.org/a", "Old title", window="1")
        state = {rt.key(old): {"route": "learn", "field": "Psychology",
                               "source_fingerprint": reconcile.fingerprint(reconcile.sources([old])[old["norm_url"]])}}
        retitled = dict(old, title="New title", window="2")
        link = reconcile.build([retitled], [old], {}, state)["links"][old["norm_url"]]
        self.assertEqual(link["status"], "previously-handled")
        self.assertEqual(link["sources"][0]["title"], "New title")   # kept as context
        moved_profile = dict(old, profile="Other")
        self.assertEqual(reconcile.build([moved_profile], [old], {}, state)["links"][old["norm_url"]]["status"],
                         "changed-context")

    def test_bookmark_title_change_still_counts(self):
        old = mk("https://example.org/b", "Old name", kind=KIND_BOOKMARK, folder="Dump")
        renamed = dict(old, title="New name")
        state = {rt.key(old): {"route": "learn"}}
        self.assertEqual(reconcile.build([renamed], [old], {}, state)["links"][old["norm_url"]]["status"],
                         "changed-context")

    def test_records_with_the_older_full_fingerprint_are_still_recognised(self):
        old = mk("https://example.org/c", "Title")
        entries = reconcile.sources([old])[old["norm_url"]]
        state = {rt.key(old): {"route": "learn", "source_fingerprint": reconcile.content_fingerprint(entries)}}
        self.assertEqual(reconcile.build([old], [old], {}, state)["links"][old["norm_url"]]["status"],
                         "previously-handled")
        self.assertTrue(reconcile.matches(entries, reconcile.content_fingerprint(entries)))
        self.assertFalse(reconcile.matches(entries, "something else"))

    def test_rebuild_indexes_records_by_link(self):
        import time
        items = [mk(f"https://example.org/p{i}", f"T{i}") for i in range(200)]
        items = [dict(items[i % 200], url=f"https://example.org/p{i}", norm_url=f"example.org/p{i}") for i in range(5000)]
        applied = {f"tab|example.org/p{i}": {"route": "learn"} for i in range(0, 5000, 2)}
        routes = {f"tab|example.org/p{i}": {"route": "drop"} for i in range(1, 5000, 2)}
        start = time.perf_counter()
        result = reconcile.build(items, [], routes, applied)
        elapsed = time.perf_counter() - start
        self.assertEqual(result["summary"]["previously-handled"], 2500)
        self.assertEqual(result["summary"]["previously-proposed"], 2500)
        self.assertLess(elapsed, 2.0, f"5k links took {elapsed:.2f}s")

    def test_legacy_missing_profile_path_does_not_invent_a_context_change(self):
        old = mk("https://example.org/a", "A", folder="Dump")
        current = dict(old, profile_path="/profiles/original")
        self.assertEqual(reconcile.build([current], [old], {}, {})["summary"]["seen-untriaged"], 1)

    def test_new_prior_changed_and_missing_links_preserve_all_contexts(self):
        old = mk("https://example.org/prior", "Original", kind=KIND_BOOKMARK, folder="Dump")
        changed = dict(old, folder="webapp")
        duplicate = dict(changed, folder="Other / Dump", title="Another reason")
        fresh = mk("https://example.org/new", "Fresh")
        absent = mk("https://example.org/absent", "Absent")
        state = {rt.key(old): {"route": "learn", "field": "Psychology"}}
        result = reconcile.build([changed, duplicate, fresh], [old, absent], {}, state)
        link = result["links"][old["norm_url"]]
        self.assertEqual(link["status"], "changed-context")
        self.assertEqual(len(link["sources"]), 2)
        self.assertEqual(link["previous_decisions"], state)
        self.assertFalse(link["destination_verified"])
        self.assertEqual(result["absent_since_previous_scan"], [absent["norm_url"]])
        self.assertEqual(result["summary"]["new"], 1)
        unchanged = reconcile.build([old], [old], {}, state)
        self.assertEqual(unchanged["links"][old["norm_url"]]["status"], "previously-handled")

    def test_ledger_can_recognize_the_link_across_tab_and_bookmark_kinds(self):
        bookmark = mk("https://example.org/prior", "Saved", kind=KIND_BOOKMARK)
        state = {"tab|" + bookmark["norm_url"]: {"route": "learn"}}
        result = reconcile.build([bookmark], [], {}, state)
        self.assertEqual(result["summary"]["previously-handled"], 1)
        self.assertFalse(result["links"][bookmark["norm_url"]]["context_comparable"])

    def test_untitled_tabs_and_duplicate_bookmarks_are_not_automatic_drops(self):
        untitled = mk("https://example.org/unknown", "")
        self.assertEqual(untitled["rec"], "review")
        self.assertFalse(rt.noise_reason(untitled))
        bookmark = mk("https://example.org/duplicate", "Saved", kind=KIND_BOOKMARK)
        copy = dict(bookmark, dup_group="d1", dup_primary=False, reason="duplicate bookmark (2 copies)")
        self.assertFalse(rt.noise_reason(copy))
        self.assertEqual(len(rt.todo([bookmark, copy], {})), 1)


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.out = self.root / "out"
        self.out.mkdir()
        self.c = ctx(self.root)
        self.cfg = dict(rt.DEFAULTS)
        self.inv = {"scan_id": "scan", "items": inventory(), "clusters": [], "summary": {},
                    "cluster_method": "tfidf", "sources": []}

    def tearDown(self):
        self.tmp.cleanup()

    def request(self, **kw):
        path = handoff.export_batch(self.inv, self.c, self.cfg, self.out, **kw)
        packet = rt.read_json(path)
        manifest = rt.read_json(path.with_name(packet["request_id"] + ".manifest.json"))
        response = {"request_id": packet["request_id"],
                    "routes": [{"i": entry["i"], **rt.clean(
                        {"route": "reference", "target": "Tools", "why": "Reusable tool; specific intent unclear"},
                        self.c)} for entry in manifest["items"]]}
        return path, packet, manifest, response

    def feedback(self, protected=None):
        protected = protected or []
        cache = {rt.key(it): rt.clean({"route": "reference", "target": "Tools", "why": "Reusable"}, self.c)
                 for it in rt.todo(self.inv["items"], {})}
        rt.write_json(self.out / "routes.json", cache)
        provenance = reconcile.sources(self.inv["items"])
        rendered = {it["id"]: report.compact_suggestion(sg) for it, sg in
                    zip(self.inv["items"], rt.suggestions(self.inv["items"], cache, self.cfg, self.c))}
        blocked = {rt.key(it) for it in self.inv["items"] if it["id"] in protected}
        data = {
            "format": "tab-rescue-feedback", "version": 1, "scanId": self.inv["scan_id"],
            "instruction": "Keep general marketing in M3, except client-specific resources.",
            "protected": protected,
            "candidates": [{"id": it["id"], "proposal": rendered[it["id"]],
                            "source_fingerprint": reconcile.fingerprint(provenance[it["norm_url"]])}
                           for it in rt.todo(self.inv["items"], {}) if rt.key(it) not in blocked],
            "examples": [{"id": i, "action": "one-batch", "before": rendered[i],
                          "after": {"route": "venture-os", "target": "m3", "note": "General marketing"}}
                         for i in protected],
        }
        path = self.out / "tab-rescue-feedback.json"
        rt.write_json(path, data)
        return path, data, cache

    def test_feedback_selects_exact_untouched_keys_and_continues_across_batches(self):
        reviewed = self.inv["items"][0]
        feedback, data, old = self.feedback([reviewed["id"]])
        candidates = [it for it in rt.todo(self.inv["items"], {}) if it["id"] not in data["protected"]]
        keys = self.out / "keys.json"
        rt.write_json(keys, [rt.key(candidates[0])])
        _, packet, manifest, response = self.request(feedback=feedback, keys=keys, limit=1)
        self.assertIn("one-batch", packet["user"])
        self.assertIn("General marketing", packet["user"])
        self.assertNotIn("Invoice 42", packet["user"])
        self.assertEqual([it["key"] for it in manifest["items"]], [rt.key(candidates[0])])
        response["routes"][0].update(target="Research", why="Reconsidered, still unapproved")
        self.assertEqual(handoff.import_batch(response, self.inv, self.c, self.cfg, self.out, model="gpt-6.1-sol"), 1)
        cache = rt.read_json(self.out / "routes.json")
        self.assertEqual(cache[rt.key(reviewed)], old[rt.key(reviewed)])
        self.assertIn("feedback_digest", cache[rt.key(candidates[0])])
        # Already reconsidered keys from this same feedback snapshot are not routed again.
        _, _, second, _ = self.request(feedback=feedback, limit=20)
        self.assertNotIn(rt.key(candidates[0]), [it["key"] for it in second["items"]])
        # A rule revises links that already have a proposal: its request still counts as waiting.
        from tab_rescue import status
        waiting = status.outstanding_requests(self.out, self.inv, rt.read_json(self.out / "routes.json"))
        self.assertEqual([p.name.split(".")[0] for p in waiting], [second["request_id"]])
        self.assertEqual(second["feedback_file"], str(feedback))
        self.assertFalse((self.out / "applied.json").exists())
        self.assertFalse(self.c.vault.exists())

    def test_feedback_rejects_protected_keys_and_stale_review_snapshots_atomically(self):
        reviewed = self.inv["items"][0]
        feedback, data, old = self.feedback([reviewed["id"]])
        keys = self.out / "keys.json"
        rt.write_json(keys, [rt.key(reviewed)])
        with self.assertRaisesRegex(ValueError, "protected"):
            self.request(feedback=feedback, keys=keys)
        with self.assertRaisesRegex(ValueError, "requires --feedback"):
            self.request(keys=keys)
        for field in ("scanId", "proposal", "source_fingerprint"):
            changed = json.loads(json.dumps(data))
            if field == "scanId":
                changed[field] = "different"
            else:
                changed["candidates"][0][field] = "outdated"
            rt.write_json(feedback, changed)
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.request(feedback=feedback)
        rt.write_json(feedback, data)
        candidate = next(it for it in self.inv["items"] if it["id"] == data["candidates"][0]["id"])
        applied = {rt.key(candidate): {"route": "reference", "target": "Approved"}}
        rt.write_json(self.out / "applied.json", applied)
        with self.assertRaisesRegex(ValueError, "protected, applied"):
            self.request(feedback=feedback)
        self.assertEqual(rt.read_json(self.out / "routes.json"), old)
        self.assertEqual(rt.read_json(self.out / "applied.json"), applied)
        self.assertFalse((self.out / "agent-routing").exists())

    def test_applied_keys_are_never_revised_even_if_applied_after_export(self):
        selected = self.inv["items"][0]
        applied = {rt.key(selected): {"route": "reference", "target": "Approved"}}
        rt.write_json(self.out / "applied.json", applied)
        self.assertIsNone(handoff.export_batch(self.inv, self.c, self.cfg, self.out, redo=r"hosting\.example"))
        rt.write_json(self.out / "applied.json", {})
        _, _, _, response = self.request(redo=r"hosting\.example")
        rt.write_json(self.out / "applied.json", applied)
        with self.assertRaisesRegex(ValueError, "applied after export"):
            handoff.import_batch(response, self.inv, self.c, self.cfg, self.out, model="gpt-6.1-sol")
        self.assertFalse((self.out / "routes.json").exists())
        self.assertEqual(rt.read_json(self.out / "applied.json"), applied)

    def test_roundtrip_is_attributed_idempotent_and_never_applies(self):
        prior = {"unrelated": {"route": "drop", "why": "Existing proposal"}}
        rt.write_json(self.out / "routes.json", prior)
        applied = '{"untouched": {"route": "keep"}}'
        (self.out / "applied.json").write_text(applied)
        _, packet, manifest, response = self.request(limit=2)
        self.assertEqual(rt.read_json(self.out / "routes.json"), prior)
        self.assertEqual(handoff.import_batch(response, self.inv, self.c, self.cfg, self.out, model="gpt-6.1-sol"), 2)
        cache = rt.read_json(self.out / "routes.json")
        for entry in manifest["items"]:
            self.assertEqual(cache[entry["key"]]["model"], "gpt-6.1-sol")
            self.assertEqual(cache[entry["key"]]["method"], "agent-handoff")
            self.assertEqual(cache[entry["key"]]["request_id"], packet["request_id"])
            # The cache keeps the identity fingerprint (stable across tab title changes); the packet the model
            # read is checked against its full content, title included.
            entries = reconcile.sources(self.inv["items"])[entry["key"].partition("|")[2]]
            self.assertEqual(cache[entry["key"]]["source_fingerprint"], reconcile.fingerprint(entries))
            self.assertEqual(entry["source_fingerprint"], reconcile.content_fingerprint(entries))
        snapshot = self.out / "agent-routing" / (packet["request_id"] + ".previous-routes.json")
        self.assertEqual(rt.read_json(snapshot), prior)
        self.assertEqual(handoff.import_batch(response, self.inv, self.c, self.cfg, self.out, model="gpt-6.1-sol"), 0)
        response["routes"].reverse()
        self.assertEqual(handoff.import_batch(response, self.inv, self.c, self.cfg, self.out, model="gpt-6.1-sol"), 0)
        response["routes"][0]["why"] = "Changed response"
        with self.assertRaisesRegex(ValueError, "already imported"):
            handoff.import_batch(response, self.inv, self.c, self.cfg, self.out, model="gpt-6.1-sol")
        self.assertEqual(rt.read_json(self.out / "routes.json"), cache)
        self.assertEqual((self.out / "applied.json").read_text(), applied)
        self.assertFalse((self.root / "webapp/INBOX.md").exists())
        self.assertFalse(self.c.vault.exists())

    def test_export_contains_only_sanitized_metadata_not_local_keys_or_paths(self):
        it = mk("https://mail.example.com/inbox?token=supersecret", "Private invoice title",
                kind=KIND_BOOKMARK, folder="Dump")
        it["profile_path"] = "/private/browser/profile"
        other = dict(it, title="Another private title", folder="webapp")
        self.inv["items"] = [it, other]
        _, packet, manifest, _ = self.request(limit=2)
        text = json.dumps(packet)
        for secret in ("supersecret", "Private invoice title", "Another private title", "/private/browser/profile"):
            self.assertNotIn(secret, text)
        self.assertIn("(private)", text)
        self.assertIn('"folder": "webapp"', packet["user"])
        self.assertEqual(len(manifest["items"]), 1)
        self.assertIn("supersecret", manifest["items"][0]["key"])

    def test_invalid_or_incomplete_responses_never_write_proposals(self):
        _, _, _, good = self.request(limit=2)
        changes = [
            lambda r: r["routes"].pop(),
            lambda r: r["routes"][1].update(i=0),
            lambda r: r["routes"][0].update(i=True),
            lambda r: r["routes"][0].update(i=99),
            lambda r: r["routes"][0].update(route="teleport"),
            lambda r: r["routes"][0].update(route="integrate", target="missing", next_step="Do something"),
            lambda r: r["routes"][0].update(related_projects=["missing"]),
            lambda r: r["routes"][0].update(why=""),
            lambda r: r["routes"][0].pop("mode"),
            lambda r: r.update(extra="not allowed"),
            lambda r: r.update(request_id="../../outside"),
        ]
        for change in changes:
            response = json.loads(json.dumps(good))
            change(response)
            with self.subTest(response=response):
                with self.assertRaises(ValueError):
                    handoff.import_batch(response, self.inv, self.c, self.cfg, self.out, model="gpt-6.1-sol")
                self.assertFalse((self.out / "routes.json").exists())

    def test_stale_scan_source_and_routing_context_are_rejected(self):
        _, _, _, response = self.request(limit=2)
        changed = {**self.inv, "scan_id": "different"}
        with self.assertRaisesRegex(ValueError, "context changed"):
            handoff.import_batch(response, changed, self.c, self.cfg, self.out, model="gpt-6.1-sol")
        original = self.inv["items"][0]["title"]
        self.inv["items"][0]["title"] = "Different purpose"
        with self.assertRaisesRegex(ValueError, "source context changed"):
            handoff.import_batch(response, self.inv, self.c, self.cfg, self.out, model="gpt-6.1-sol")
        self.inv["items"][0]["title"] = original
        self.c.projects[0]["needs"].append("Changed project priorities")
        with self.assertRaisesRegex(ValueError, "context changed"):
            handoff.import_batch(response, self.inv, self.c, self.cfg, self.out, model="gpt-6.1-sol")
        self.assertFalse((self.out / "routes.json").exists())

    def test_changed_cache_or_request_is_rejected_without_overwrite(self):
        path, _, manifest, response = self.request(limit=2)
        prior = {manifest["items"][0]["key"]: {"route": "learn", "field": "Psychology"}}
        rt.write_json(self.out / "routes.json", prior)
        with self.assertRaisesRegex(ValueError, "proposal changed"):
            handoff.import_batch(response, self.inv, self.c, self.cfg, self.out, model="gpt-6.1-sol")
        packet = rt.read_json(path)
        packet["user"] += "\nAltered"
        rt.write_json(path, packet)
        with self.assertRaisesRegex(ValueError, "missing or altered"):
            handoff.import_batch(response, self.inv, self.c, self.cfg, self.out, model="gpt-6.1-sol")
        self.assertEqual(rt.read_json(self.out / "routes.json"), prior)

    def test_redo_selects_only_matching_items_and_empty_export_writes_nothing(self):
        it = self.inv["items"][0]
        rt.write_json(self.out / "routes.json", {rt.key(it): {"route": "drop"}})
        _, _, manifest, _ = self.request(limit=5, redo=r"hosting\.example")
        self.assertEqual([entry["key"] for entry in manifest["items"]], [rt.key(it)])
        before = set((self.out / "agent-routing").iterdir())
        self.assertIsNone(handoff.export_batch(self.inv, self.c, self.cfg, self.out, redo="no-match.invalid"))
        self.assertEqual(set((self.out / "agent-routing").iterdir()), before)
        with self.assertRaisesRegex(ValueError, "positive"):
            handoff.export_batch(self.inv, self.c, self.cfg, self.out, limit=0)

    def test_redo_never_exports_kept_open_tabs(self):
        it = self.inv["items"][0]
        self.assertEqual(it["kind"], "tab")
        self.cfg["keep_open"] = {"groups": [], "hosts": [re.escape(it["host"])]}
        self.assertIsNone(handoff.export_batch(self.inv, self.c, self.cfg, self.out, redo=re.escape(it["host"])))


if __name__ == "__main__":
    unittest.main()
