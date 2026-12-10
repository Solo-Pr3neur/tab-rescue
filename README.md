# tab-rescue

Organizes open tabs and bookmarks (Firefox, Chromium/Chrome/Brave). Each link gets one primary
home: a project inbox, Venture OS, a knowledge field in the vault, a reference folder, or drop.
Other relevant projects can be recorded without creating duplicate tasks. This files links, not
page contents: knowledge extraction, learning and training belong to the separate Dojo project.

```
bin/tab-rescue scan --auto     # read browsers (read-only); snapshot of records + Firefox bookmarks first
bin/tab-rescue next            # where the run stands and the ONE next action (run it any time)
bin/tab-rescue route-export    # suggestions via the assistant handoff (or `route` with a configured model)
bin/tab-rescue review          # the review page, saved to disk as you answer; Finish writes and checks
```

**The run, start to finish.** `next` and the review page read the same evidence and show the same steps:

| Step | Done when | Evidence |
|---|---|---|
| Route | every eligible routing key has a suggestion | `routes.json`, unanswered requests in `agent-routing/` |
| Review | no source row is left to decide (*review complete*) | `state.sqlite` |
| Apply | nothing accepted is waiting | `applied.json`, `exports/decisions-*.json` |
| Verify | every applied link is found at its destination | `verification.json` (project inboxes, learning records, idea queue) |
| Import bookmarks | every Reference placement is in Firefox | `verification.json` (reads a copy of `places.sqlite`) |
| GitHub | every handed-off link is in star-sort's intake | `handoffs.json`, star-sort `data/intake.json` |

*Run complete* means all of these, not just the review. Cleanup is never a step tab-rescue performs: the
page and `verify --cleanup` list which tabs/bookmarks are **ready to remove**, which requires a current
decision **and** a verified destination (or an explicit drop), and nothing protecting the source
(pinned, `keep_open` workspace, read warnings, pending GitHub handoff, or the bookmark *being* the
destination). There are no `DELETE`/`EMPTY` instructions any more.

**`tab-rescue review`** serves the page on 127.0.0.1 (per-run token, loopback Host only). Every answer is
committed to `out/state.sqlite` before "Saved" shows; Back works after a reload; a stale tab gets a
conflict instead of overwriting newer work. No downloads: **Finish** shows what will be written,
takes a snapshot, applies, verifies, and then asks the remaining questions one at a time:

- links no longer in their file (usually done and removed): *Yes, I dealt with them* (recorded in
  `handled.json`) or *Write them back*;
- Reference bookmarks: import the full file into an empty Firefox, add a few missing ones by hand, or
  import `reference-missing.html` (only the missing ones) when many are missing; then *check again*;
- GitHub links not yet in star-sort: *Stage them in star-sort* (rebuilds the packet if it was lost).

Before the first bulk question it asks once to agree on the Reference shelves and to spot-check 10
random suggestions (if several are wrong, *Improve suggestions* first). The first time it opens on a
scan it takes over your newest `~/Downloads/tab-rescue-progress*.json` for that scan.

**Snapshots** (`out/snapshots/`, newest 12 kept) are taken before every scan, apply, write-back and
star-sort handoff: tab-rescue's records, the review database and read-only copies of each scanned
Firefox profile's `places.sqlite` and session store.

**Repeat copies of one URL** keep their own applied choice (`copies` in the ledger): dropping a
duplicate bookmark no longer brings its sibling back as "ready" after every apply.

**Preferences** in `tab-rescue.toml` (`preferences`, `[keep_open]`) lead every routing request; they are
guidance for proposals, not approvals. Opening `out/review.html` as a file still works (browser storage,
downloads, `tab-rescue apply FILE`), but has none of the above.

**Use the assistant in this conversation as the routing brain:**

```
bin/tab-rescue route-export --limit 50
# The assistant reads the emitted out/agent-routing/<id>.request.json and writes its JSON response.
bin/tab-rescue route-import out/agent-routing/<id>.response.json --model-label gpt-6.1-sol
# Prints how many routing keys are still without a suggestion; repeat until 0.
# route-export re-prints a request that is still unanswered instead of making a new one (--new forces one).
```

This is a local file handoff, not an API backend or a nested model call. Only the `.request.json`
is assistant input: titles (private-host titles withheld), hosts, URL paths, folder/group contexts
and routing instructions/destinations. Query strings, full URL cache keys and browser profile paths
stay in the separate private `.manifest.json`. Do not send the manifest to a model.

Export defaults to one configured-size batch of pending items. Repeat after import for the next batch;
`route-export --redo REGEX` selects only matching eligible links, including ones already proposed.
Import requires every item exactly once and rejects invalid destinations, missing fields, stale
scans/source contexts/routing configuration and conflicting cache changes before writing anything.
It archives the previous route cache per request, records the declared model label and handoff request
id, and rebuilds the review. The label is operator-supplied attribution, not an independently verified
API identity. Identical re-imports are a no-op; changing an already imported response requires a new
export. Existing Claude/Ollama backends and their allowlist are unchanged. No browser, vault, project
inbox or external processing queue is written by export/import.

**Improve suggestions during review.** Click **Improve suggestions**, optionally describe a filing
preference, and export `tab-rescue-feedback.json`. This does not approve or apply anything, and you
do not need to finish the review first. It includes corrected examples (a bulk action is one example
group), identifies untouched candidates and protects every edited/accepted/moved/noted item and
previously applied item. It is a separate format, rejected by `apply`.

```
bin/tab-rescue route-export --feedback ~/Downloads/tab-rescue-feedback.json --limit 50
# Optional: --keys /path/to/keys.json selects an exact JSON list of routing keys within those candidates.
# Give only the resulting .request.json to the assistant; import its response as above, then refresh.
```

Feedback requests include sanitized example metadata and your explicit notes/preferences. They
reject stale proposals, source contexts and scans. Repeating export with the same feedback file
selects the next unrevised candidates; already revised keys are skipped. Applied keys are excluded
from all handoff exports and protected against imports if applied while a request was outstanding.
There is no automatic semantic learner or live model call: the assistant still authors each revision.
You can keep reviewing on the updated page: touched rows retain a snapshot of their original proposal,
so incoming revisions cannot silently alter an acceptance, note-only edit or secondary-project edit.
Keep the same page location and browser storage; do not Reset during this review.

**Progress safety (file mode only; `tab-rescue review` saves to disk).** Decisions are saved in browser storage; the last 60 undo checkpoints stay in
memory only and are lost on reload. Old persisted undo history is reclaimed without deleting decisions.
All JSON downloads (decisions, routing feedback and progress backups) include a UTC date/time and
unique suffix in their suggested filenames to avoid accidental overwrites. `apply` needs the exact file
(`tab-rescue apply ~/Downloads/tab-rescue-decisions-….json`); it no longer guesses the newest download.
Use **Backup progress** to download all review state, including unaccepted edits, notes and skipped
questions, or restore it for the same scan and unchanged sources. This is not an apply file.
If saving still fails, keep the page open and use the warning's full-backup download before reloading.

**GitHub repository handoff.** In a guided question, **Send GitHub to star-sort (N)** selects only
repository links among the ticked rows; other selections stay unchanged. Overview destination lists
can send the GitHub links currently shown by their filter. Confirm **Export intake and mark pending**
to download `tab-rescue-star-sort-<timestamp>-<unique>.json`. This is not an accepted-decisions file.
Repository candidates are deduplicated case-insensitively while retaining each exact URL, notes,
source fingerprint and primary/secondary destinations. Account/settings/search pages are excluded.
In a long guided list, search `github.com` and click **Select only matches** to tick its matching
links and untick the rest in one action. Search alone preserves selections; the count warns about
selected hidden links. **Tick shown** and **Untick shown** affect only matching rows. Clearing search
restores all remaining rows without changing selections or decisions.

Pending Reference links leave normal destination questions and are excluded from accepted exports.
Project and Learning choices remain independent and exportable. **GitHub / star-sort** in the header
opens all repository candidates, lets you select links or re-export pending intake, and can return
selected pending links to review. Back undoes a batch; full progress backups include pending state.
Guided questions also show **Re-download pending GitHub intake** and **Return pending GitHub links
to review** whenever a batch is pending, including after reload when undo history is gone.
Pending means queued locally, not proof of a saved download or successful import. A cancelled/lost
download can be requested again without repeating selection or changing any decisions.
The review page blocks pending links from its cleanup indicators, even if an older decision was applied.
This pending state is browser-local, not a new verification claim in the applied ledger or CLI close plan.

Import the downloaded file with the existing sibling tool:

```bash
python3 ~/Dev/projects/star-sort/star_sort.py --intake ~/Downloads/tab-rescue-star-sort-....json
```

Use the exact filename shown after export. Intake merges locally into star-sort's `data/intake.json`;
it never stars/un-stars anything or modifies its curated verdicts/catalog. Starring, catalog refresh
and live destination verification are separate steps. Keep originals pending until those checks
succeed; a repository star alone does not save a specific issue, file or documentation page.
No automatic verification receipt or cleanup release is implemented by this handoff.

**Duplicate Reference bookmarks.** Guided review displays identical bookmark copies in the same
source location as one row with a copy count. Its checkbox, destination change, note and secondary
project edits apply to all those source IDs; exports retain every ID. Different URLs, source
locations, choices, notes and relevance remain separate. This does not delete browser duplicates.
Reference HTML writes an exact URL once per final shelf, preserving distinct notes and the union
of secondary projects. Distinct subpage/fragment URLs and intentional placements in different
shelves remain separate.

`bin/tab-rescue` works from any folder (link it into `~/.local/bin` if you like); inside this folder
`python3 -m tab_rescue` does the same.

**Second runs.** A scan archives the previous inventory, review page, proposals, applied ledger and
reference/video exports under `out/history/<timestamp>/` before replacing the inventory. It retains
the route cache and applied ledger. `out/reconciliation.json` and the review page account for new,
seen-but-untriaged, previously proposed, previously handled and changed-context links by normalized URL,
including overlap between tabs and bookmarks. The report also lists links absent since the preceding
scan and earlier applied links not currently present. This is not a new scan: `reconcile` only rebuilds
the report from the saved inventory.

Every link retains all source titles, browser/profile locations, folders and groups. Duplicate
bookmarks share a model proposal without discarding their different contexts. Specific project/topic
folders are evidence, not instructions; dump/later/import/date folders are provenance, not intent.
Unclear intent can remain in `reference / Unsorted` without inventing a task. Expand "Original contexts"
in the review to see the source locations and earlier decisions.

**Repeat-run review skips unchanged applied choices.** The applied user choice is the default for an
untouched row, ahead of old model/noise proposals. Existing local moves, captured choices, notes and
secondary-project edits are preserved; real differences from the applied record still need review.
Moving a bookmark to an imported folder does not by itself reopen its filing decision. Matching
choices appear under **Already organized**, outside the guided queue and new decision exports.
Previously un-applied choices can still need confirmation after their source context changes.
Ambiguous new copies of URLs with conflicting learning choices are not silently assigned one.

This only reuses filing history: it does not mark a changed source context safe for cleanup, verify
destination contents or complete a pending GitHub handoff. **Cleanup checks** remains separate.
Use `route --redo REGEX` if you want a fresh model proposal; an existing applied choice remains the
default until explicitly edited. Legacy decisions without source fingerprints are
identified as having unavailable earlier context. Project-needs or prompt changes are not automatically
rerouted: use `--redo` for affected links. Nothing replays old decisions automatically across item kinds.
Source-read errors, missing stores and session fallback warnings are printed, recorded in the inventory,
shown on the review page and block closure/deletion indicators for the affected profiles.

**Applied is not verified.** Prior ledger entries do not prove a destination file still contains a link.
Pinned tabs, explicit `keep` decisions and the review page block group closure. Merely having a matching
bookmark is no longer sufficient to mark a tab resolved. Apply rejects exports from a different scan or
changed source context. Edits to fields, notes and secondary relevance are no longer skipped; updates
retain earlier ledger decisions. Markdown updates are append-only and do not remove old entries;
confirming context alone updates the ledger without duplicating tasks. Unsent idea annotations are
updated in their queue; amendments to already-sent ideas require a manual destination update and
produce an explicit error rather than recording success.
The reference HTML contains only accepted reference links plus configured service consoles, not a full
bookmark backup or proof that it was imported. Keep browser backups and check destinations manually.

**Reference shelves.** `[reference_folders]` in `tab-rescue.toml` consolidates old reference paths
into broad categories in the review and the browser-import HTML. Links can live directly in a broad
folder; Books / Wishlist remains a separate intentional collection. The longest matching path wins,
including descendants. Unmapped and explicitly created new folders remain available.
This is a presentation/export organization layer: original targets, acceptance signatures, notes,
secondary relevance and keep/drop/project/learning choices stay intact. Old decisions exports still
work: `apply` uses the current folder mapping when writing `reference-bookmarks.html`.
Run `bin/tab-rescue page` to update review grouping; it does not apply or import bookmarks.

**Learning, not separate reading/practice silos.** The review groups both legacy routes under
**Learning**, with subject and activity filters in **Learning: all subjects**. Computer Science is
the parent of Web Fundamentals, Software Craft, Software Architecture and AI Engineering; those
specific subjects remain on each item. This grouping never changes saved approvals or export identity.

On the next `apply`, newly filed learning resources get a stable Markdown record in
`Knowledge/Learning/`, keyed by normalized URL. A tab and bookmark for the same resource share a
record, including both activities when supplied. Subject indexes (including parent/bridge subjects)
and `Next/Dev - Practice.md` contain links, not duplicate exercise checkboxes. Track work in the record:
resource, suggested understanding/practice activities, filing notes and source context, plus editable
learning question, prerequisites and results sections. No prerequisite mastery or curriculum is inferred.
Amendments update the marked generated section and retain checked exercises and writing outside it.
Keep your own observations outside that generated section.

Dojo is not implemented in the local projects; yt-extract documents it as a future consumer of linked
knowledge. These records are learning seeds, not a claimed Dojo import format. Existing field notes,
legacy queues and previously applied tasks are not migrated or deleted automatically. Unchanged
already-applied decisions remain a no-op; restructuring older written notes requires a separate
preview and approval. Old `learn`/`practice` decision exports remain accepted without another review.

| Route | Lands in |
|---|---|
| `integrate` → project | `<repo>/INBOX.md`, section `## Tabs` (client repos: git-excluded); vault `Next/Dev - <id>.md` if no repo |
| `venture-os` m1–m4 | the module's `INBOX.md`, section `## Tabs` (m2 = forge) |
| `intake` | yt-extract's idea queue → `yt-extract ideas --send` → Coda |
| `learn` (depth / bridge / breadth) | the same learning-record format; linked from `Knowledge/Reading/<field>.md` and its field overview |
| `practice` | one vault `Knowledge/Learning/<resource-id>.md` record; subject and practice indexes link to it |
| `backlog` | vault `Next/Dev - Backlog.md` (shared with yt-extract) |
| `reference` → folder | `out/reference-bookmarks.html`, import it to replace old bookmark folders |
| `video` → area | YouTube videos: `out/youtube-playlists.md`, to add to the yt-extract area playlist (dev / business / knowledge / dump) |
| `drop` | nothing |
| `keep` | pinned tabs (and this review page): stay open, never sent to the model |

`INBOX.md` is shared: yt-extract writes its `## YouTube` section in the same file. Each tool touches only
its own section (`tab_rescue/inbox_md.py`; yt-extract keeps an identical copy). Folders that still have the
old `TAB-INBOX.md` / `YOUTUBE-INBOX.md`: `python3 scripts/migrate-inbox.py --dry-run`, then without `--dry-run`
(backup first, one folder at a time with `--folder`). `verify` still reads an old `TAB-INBOX.md` until then.

**Projects** are star-sort's `config/projects.json` (id, label, path, needs, `sensitive`) plus every git
repo directly inside `~/Dev/projects` and `~/Dev/clients` (client repos count as sensitive). A repo nested
deeper, like `projects/back-up/task-brain`, needs an entry in `projects.json`; `needs` keywords sharpen
matching for both tab-rescue and yt-extract. After adding one: `python3 -m tab_rescue route --redo '<host regex>'`.

**Stack** services (`[stack]` in `tab-rescue.toml`: Cloudflare, Resend, Vercel, Supabase, GitHub, Google
Cloud): the reference folder `Stack` gets one link per service (its `console`), and every dashboard,
settings or plan page of that service is proposed as drop ("Stack console pages"). Docs and guides are
routed like any other page; on GitHub only your own dashboard and settings count, other repos are routed
by content. Other consoles (`console.*`, `dash.*`, `app.*`) keep one bookmark per host.

**Knowledge fields** are disciplines, about a dozen in total. `[merge_fields]` in `tab-rescue.toml` folds
narrow ones into broader ones (`"Distributed Systems" = "Software Architecture"`); edit it and run
`bin/tab-rescue page`. If a proposal changes after you accepted it (merged field, re-route), the page asks
about it again and shows what it was.

Destinations, the project registry (star-sort `projects.json` + discovered repos) and model backends
are imported from yt-extract (`tab-rescue.toml` → `yt_extract`). Automated backend calls allow only Claude
or local Ollama; the explicit assistant handoff above uses your current conversation instead.
The model sees titles, hosts, URL paths, tab group and folder names, never page content or
query strings, and titles on private hosts (mail, banking, payments) are withheld in every source context.
Duplicate tabs, search, login and browser pages, and already-bookmarked tabs are proposed as drop without
a model call. Untitled web tabs require review, not automatic drop. Suggestions are cached in
`out/routes.json`, applied items in `out/applied.json` (unchanged decisions are a no-op).
`apply --dry-run` shows what would be written. `route --redo REGEX` routes matching hosts/URLs again.

Python 3.14, stdlib + numpy. Browser files are only ever copied to a temp dir and read from the copy;
nothing writes to a browser profile. `scan` clusters with local Ollama `nomic-embed-text` or TF-IDF. The
HTML page makes no network requests (CSP `default-src 'none'`). `out/` and `scratch/` are git-ignored:
they contain your real URLs. Tests: `python3 -m unittest`.

## Run retrospective

The [November 17-18, 2026 retrospective](docs/run-retrospective-2026-11-18.md)
records the run's failures, implemented fixes, remaining verification gaps and
an incremental workflow for the next approximately 600 links.
