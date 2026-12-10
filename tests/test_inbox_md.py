"""Tests for inbox_md, the section-aware INBOX.md writer. Identical in tab-rescue and yt-extract."""
import multiprocessing
import tempfile
import unittest
from pathlib import Path

try:
    from tab_rescue import inbox_md
except ImportError:  # the yt-extract copy
    from yt_extract import inbox_md

TABS_INTRO = "Newest first. Tabs and bookmarks routed here from the browser; tick or delete when done."
YT_INTRO = "Newest first. Written by yt-extract."


def _writer(args):
    path, section, n = args
    for i in range(n):
        inbox_md.add_entries(Path(path), section, [f"- [ ] {section} {i}"], intro="Newest first.")


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.path = self.root / inbox_md.FILENAME

    def tearDown(self):
        self.tmp.cleanup()

    def text(self):
        return self.path.read_text(encoding="utf-8")

    def test_new_file_gets_header_section_intro_and_entries(self):
        inbox_md.add_entries(self.path, "Tabs", ["- [ ] a", "- [ ] b"], intro=TABS_INTRO)
        self.assertEqual(self.text(), inbox_md.HEADER + f"\n## Tabs\n\n{TABS_INTRO}\n\n- [ ] a\n- [ ] b\n")

    def test_nothing_to_add_writes_nothing(self):
        inbox_md.add_entries(self.path, "Tabs", [], intro=TABS_INTRO)
        self.assertFalse(self.path.exists())

    def test_top_order_puts_newest_first_under_the_intro(self):
        inbox_md.add_entries(self.path, "Tabs", ["- [ ] old"], intro=TABS_INTRO)
        inbox_md.add_entries(self.path, "Tabs", ["- [ ] new"], intro=TABS_INTRO)
        self.assertEqual(inbox_md.section_text(self.path, "Tabs"), f"{TABS_INTRO}\n\n- [ ] new\n- [ ] old\n")

    def test_bottom_order_appends_at_the_end_of_the_section(self):
        inbox_md.add_entries(self.path, "Tabs", ["- [ ] first"], intro=TABS_INTRO)
        inbox_md.add_entries(self.path, "YouTube", ["- [ ] video"], intro=YT_INTRO)
        inbox_md.add_entries(self.path, "Tabs", ["- [ ] older"], intro=TABS_INTRO, order="bottom")
        self.assertEqual(inbox_md.section_text(self.path, "Tabs"), f"{TABS_INTRO}\n\n- [ ] first\n- [ ] older\n")
        self.assertIn("- [ ] older\n\n## YouTube\n", self.text())

    def test_a_section_without_intro_still_takes_entries_on_top(self):
        self.path.write_text(inbox_md.HEADER + "\n## Tabs\n\n- [ ] kept\n", encoding="utf-8")
        inbox_md.add_entries(self.path, "Tabs", ["- [ ] new"], intro=TABS_INTRO)
        self.assertEqual(inbox_md.section_text(self.path, "Tabs"), "- [ ] new\n- [ ] kept\n")

    def test_other_sections_and_the_preamble_stay_byte_identical(self):
        self.path.write_text("# My inbox\n\nHand-written note.\n\n## Notes\n\nfree text\n\n## YouTube\n\n"
                             f"{YT_INTRO}\n\n- [ ] v1\n  indented detail\n", encoding="utf-8")
        before = self.text()
        inbox_md.add_entries(self.path, "Tabs", ["- [ ] t1"], intro=TABS_INTRO)
        after = self.text()
        self.assertTrue(after.startswith(before.rstrip("\n") + "\n"))
        inbox_md.add_entries(self.path, "Tabs", ["- [ ] t2"], intro=TABS_INTRO)
        self.assertEqual(inbox_md.section_text(self.path, "YouTube"), f"{YT_INTRO}\n\n- [ ] v1\n  indented detail\n")
        self.assertEqual(inbox_md.section_text(self.path, "Notes"), "free text\n")
        self.assertTrue(self.text().startswith("# My inbox\n\nHand-written note.\n\n## Notes\n"))

    def test_headings_inside_code_fences_are_not_sections(self):
        self.path.write_text(inbox_md.HEADER + "\n## Tabs\n\nNewest first.\n\n- [ ] a\n  ```\n## Tabs\n  ```\n",
                             encoding="utf-8")
        inbox_md.add_entries(self.path, "Tabs", ["- [ ] b"], intro=TABS_INTRO, order="bottom")
        self.assertEqual(self.text().count("\n## Tabs\n"), 2)   # the real one and the fenced one
        self.assertTrue(self.text().endswith("## Tabs\n  ```\n- [ ] b\n"))

    def test_section_names_match_exactly(self):
        inbox_md.add_entries(self.path, "YouTube", ["- [ ] v"], intro=YT_INTRO)
        inbox_md.add_entries(self.path, "YouTube Shorts", ["- [ ] s"], intro=YT_INTRO)
        self.assertEqual(inbox_md.section_text(self.path, "YouTube"), f"{YT_INTRO}\n\n- [ ] v\n")
        self.assertEqual(inbox_md.section_text(self.path, "Tabs"), "")

    def test_two_tools_one_after_the_other(self):
        inbox_md.add_entries(self.path, "Tabs", ["- [ ] tab 1"], intro=TABS_INTRO)
        inbox_md.add_entries(self.path, "YouTube", ["- [ ] video 1"], intro=YT_INTRO)
        inbox_md.add_entries(self.path, "Tabs", ["- [ ] tab 2"], intro=TABS_INTRO)
        inbox_md.add_entries(self.path, "YouTube", ["- [ ] video 2"], intro=YT_INTRO)
        self.assertEqual(self.text(), inbox_md.HEADER +
                         f"\n## Tabs\n\n{TABS_INTRO}\n\n- [ ] tab 2\n- [ ] tab 1\n"
                         f"\n## YouTube\n\n{YT_INTRO}\n\n- [ ] video 2\n- [ ] video 1\n")

    def test_two_processes_at_once_lose_nothing(self):
        ctx = multiprocessing.get_context("fork")
        with ctx.Pool(2) as pool:
            pool.map(_writer, [(str(self.path), "Tabs", 40), (str(self.path), "YouTube", 40)])
        for section in ("Tabs", "YouTube"):
            body = inbox_md.section_text(self.path, section)
            self.assertEqual(sorted(l for l in body.splitlines() if l.startswith("- [ ]")),
                             sorted(f"- [ ] {section} {i}" for i in range(40)))
        self.assertEqual([p.name for p in self.root.iterdir()], [inbox_md.FILENAME])   # no temp or lock files left

    def test_remove_entry_only_touches_its_own_section(self):
        inbox_md.add_entries(self.path, "Tabs", ["- [ ] **Same** (https://x.example/)"], intro=TABS_INTRO)
        inbox_md.add_entries(self.path, "YouTube", ["- [ ] **Same** (https://x.example/)", "  detail line",
                                                    "- [ ] **Other** (https://y.example/)"], intro=YT_INTRO)
        self.assertTrue(inbox_md.remove_entry(self.path, "YouTube", "**Same**", "https://x.example/"))
        self.assertEqual(inbox_md.section_text(self.path, "YouTube"), f"{YT_INTRO}\n\n- [ ] **Other** (https://y.example/)\n")
        self.assertIn("**Same**", inbox_md.section_text(self.path, "Tabs"))
        self.assertFalse(inbox_md.remove_entry(self.path, "YouTube", "**Same**", "https://x.example/"))
        self.assertFalse(inbox_md.remove_entry(self.root / "missing.md", "YouTube", "x", ""))

    def test_ensure_excluded_is_idempotent_and_needs_a_git_folder(self):
        repo = self.root / "client"
        (repo / ".git" / "info").mkdir(parents=True)
        (repo / ".git" / "info" / "exclude").write_text("# git ls-files --others --exclude-from=.git/info/exclude\nTAB-INBOX.md")
        inbox_md.ensure_excluded(repo)
        inbox_md.ensure_excluded(repo)
        self.assertEqual((repo / ".git/info/exclude").read_text().splitlines()[-2:], ["TAB-INBOX.md", "INBOX.md"])
        plain = self.root / "plain"
        plain.mkdir()
        inbox_md.ensure_excluded(plain)
        self.assertFalse((plain / ".git").exists())


if __name__ == "__main__":
    unittest.main()
