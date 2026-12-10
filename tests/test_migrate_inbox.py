"""scripts/migrate-inbox.py on fixture folders (never on real ones)."""
import importlib.util
import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tab_rescue import inbox_md

_spec = importlib.util.spec_from_file_location("migrate_inbox", Path(__file__).parent.parent / "scripts/migrate-inbox.py")
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)

TAB = ("# Tab inbox\n\nNewest first. Tabs and bookmarks routed here from the browser; tick or delete when done. "
       "Written by tab-rescue.\n\n- [ ] [T2](https://t2.example/)\n  note\n- [ ] [T1](https://t1.example/)\n")
YT = "# YouTube inbox\n\nNewest first. Written by yt-extract.\n\n- [ ] **V1**: try it (https://youtu.be/1)\n"


def git(repo: Path, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


class MigrateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.backup = self.root / "backup"

    def tearDown(self):
        self.tmp.cleanup()

    def repo(self, name: str, exclude: str = "") -> Path:
        r = self.root / name
        r.mkdir(parents=True)
        git(r, "init", "-q")
        if exclude:
            (r / ".git/info/exclude").write_text(exclude)
        return r

    def run_one(self, folder: Path):
        logs = []
        ok, tracked = mig.migrate(folder, self.backup, logs.append)
        return ok, tracked, logs

    def test_client_repo_merges_both_files_excludes_and_backs_up(self):
        r = self.repo("clients/c", "TAB-INBOX.md\nYOUTUBE-INBOX.md\n")
        (r / "TAB-INBOX.md").write_text(TAB)
        (r / "YOUTUBE-INBOX.md").write_text(YT)
        ok, tracked, _ = self.run_one(r)
        self.assertTrue(ok)
        self.assertEqual(tracked, [])
        self.assertFalse((r / "TAB-INBOX.md").exists() or (r / "YOUTUBE-INBOX.md").exists())
        inbox = r / "INBOX.md"
        self.assertEqual(inbox_md.section_text(inbox, "Tabs"),
                         f"{mig.TABS_INTRO}\n\n- [ ] [T2](https://t2.example/)\n  note\n- [ ] [T1](https://t1.example/)\n")
        self.assertEqual(inbox_md.section_text(inbox, "YouTube"),
                         f"{mig.YOUTUBE_INTRO}\n\n- [ ] **V1**: try it (https://youtu.be/1)\n")
        self.assertIn("INBOX.md", (r / ".git/info/exclude").read_text().splitlines())
        self.assertIn("TAB-INBOX.md", (r / ".git/info/exclude").read_text().splitlines())
        saved = next(self.backup.rglob("manifest.json")).parent
        self.assertEqual((saved / "TAB-INBOX.md").read_text(), TAB)
        self.assertEqual((saved / "YOUTUBE-INBOX.md").read_text(), YT)
        self.assertTrue((saved / "git-info-exclude").exists())

    def test_existing_inbox_keeps_newer_entries_on_top(self):
        r = self.repo("projects/p")
        inbox_md.add_entries(r / "INBOX.md", "Tabs", ["- [ ] [New](https://new.example/)"], intro=mig.TABS_INTRO)
        (r / "TAB-INBOX.md").write_text(TAB)
        self.assertTrue(self.run_one(r)[0])
        lines = inbox_md.section_text(r / "INBOX.md", "Tabs").splitlines()
        self.assertLess(lines.index("- [ ] [New](https://new.example/)"), lines.index("- [ ] [T2](https://t2.example/)"))
        self.assertEqual(self.backup.rglob("INBOX.md").__next__().read_text().count("new.example"), 1)   # backed up first
        self.assertNotIn("INBOX.md", (r / ".git/info/exclude").read_text() if (r / ".git/info/exclude").exists() else "")

    def test_tracked_old_file_is_reported_for_a_commit(self):
        r = self.repo("projects/t")
        (r / "TAB-INBOX.md").write_text(TAB)
        git(r, "add", "TAB-INBOX.md")
        ok, tracked, _ = self.run_one(r)
        self.assertTrue(ok)
        self.assertEqual(tracked, [str(r / "TAB-INBOX.md")])

    def test_rerun_after_a_stop_between_merge_and_delete_adds_nothing_twice(self):
        r = self.repo("projects/s")
        (r / "TAB-INBOX.md").write_text(TAB)
        inbox_md.add_entries(r / "INBOX.md", "Tabs", mig.body(TAB), intro=mig.TABS_INTRO, order="bottom")
        before = (r / "INBOX.md").read_text()
        ok, _, logs = self.run_one(r)
        self.assertTrue(ok)
        self.assertEqual((r / "INBOX.md").read_text(), before)
        self.assertTrue(any("already in ## Tabs" in l for l in logs))
        self.assertFalse((r / "TAB-INBOX.md").exists())

    def test_unknown_shape_keeps_everything_and_headings_stop_the_folder(self):
        r = self.repo("projects/u")
        (r / "TAB-INBOX.md").write_text("Hand-written intro\n\n- [ ] [X](https://x.example/)\n")
        self.assertTrue(self.run_one(r)[0])
        self.assertIn("Hand-written intro", inbox_md.section_text(r / "INBOX.md", "Tabs"))
        h = self.repo("projects/h")
        (h / "YOUTUBE-INBOX.md").write_text("# YouTube inbox\n\n## Week 1\n\n- [ ] a\n")
        ok, _, logs = self.run_one(h)
        self.assertFalse(ok)
        self.assertTrue((h / "YOUTUBE-INBOX.md").exists())
        self.assertFalse((h / "INBOX.md").exists())

    def test_find_and_dry_run_print_paths_and_counts_only(self):
        r = self.repo("projects/vos", "")
        (r / "component-1").mkdir()
        (r / "component-1" / "TAB-INBOX.md").write_text(TAB)
        (r / "YOUTUBE-INBOX.md").write_text(YT)
        (self.root / "projects/deep/a/b/c").mkdir(parents=True)
        (self.root / "projects/deep/a/b/c/TAB-INBOX.md").write_text(TAB)   # depth 5: out of reach
        found = mig.find([self.root / "projects"])
        self.assertEqual(found, [r, r / "component-1"])
        buf = io.StringIO()
        with redirect_stdout(buf):
            for f in found:
                print("\n".join(mig.dry_run(f)))
        out = buf.getvalue()
        self.assertIn("   2 entries", out)
        self.assertNotIn("t1.example", out)
        self.assertNotIn("youtu.be", out)
        self.assertTrue((r / "YOUTUBE-INBOX.md").exists())   # dry run writes nothing
        self.assertFalse((r / "INBOX.md").exists())


if __name__ == "__main__":
    unittest.main()
