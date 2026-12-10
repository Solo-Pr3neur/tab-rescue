---
type: work
title: Run retrospective, November 17-18, 2026
updated: 2026-12-10
expires: 2027-01-09
---

> **Status, 2026-12-10.** This report describes the November run and the fixes made during it (125 tests).
> It predates most of the code on the `wip/ganbare-2026-12-09-main` branch, which implements its section 7
> P0 items and some P1 items: destination verification (`verify.py`), the cleanup gate (`cleanup.py`),
> the run summary (`status.py`, `tab-rescue next`), durable star-sort handoffs (`starsort.py`), disk-saved
> review state with a local server (`store.py`, `server.py`) and automatic snapshots (`snapshot.py`).
> Sections 7 and 10 ("not yet implemented", "no verification receipts") are therefore out of date; the
> architecture reference describes the current code.

# Tab-rescue run retrospective: November 17-18, 2026

## Executive assessment

The run produced usable organized bookmarks, project notes and linked Learning
records, but the path to those outputs required too much explanation, repeated
review and recovery. The user had to expose several product bugs while doing
their actual sorting work. Successful output does not make that experience
acceptable.

The central failure was treating classification as the whole workflow. In
practice, a resource must travel through discovery, reconciliation, suggestion,
human approval, durable export, destination writing, destination verification
and only then source cleanup. Those states were spread across files, browser
storage, terminal output and this conversation. The interface sometimes presented
an earlier state as if it implied a later one.

Several root causes have been fixed: protected reanalysis, bulk destination
selection, progress backup, duplicate-aware Reference output, reuse of applied
choices and recoverable GitHub export. The most important unfinished work is
destination verification and an unambiguous end-of-run checklist.

**The next approximately 600 links should be an incremental reconciliation run,
not another clean-slate classification or another opportunity to redesign the
product while the user is reviewing.** A smoother run is achievable, but it is
not yet guaranteed by the existing software.

This report documents the completed run and proposes follow-up work. It does not
implement that follow-up, scan the next batch or authorize deletion.

## 1. Evidence, scope and counting

This account combines saved session checkpoints, the user's reported actions,
documented code behavior and persisted run artifacts. It distinguishes checks
performed at the time from the user's latest browser state.

| Measurement | Observed value | Meaning and limit |
|---|---:|---|
| November 13 backup | 457 bookmarks; 446 normalized URLs | A browser backup, not the Reference export |
| Initial analyzed scan `3b8c3de5e9` | 1,589 source rows | 58 tabs and 1,531 bookmarks |
| Initial routing coverage | 1,560 kind/normalized-URL keys | 1,441 assistant proposals, 104 prior-approved keys and 15 policy-only keys |
| Unfinished eligible routing keys after full analysis | 0 | Coverage, not proof of good recommendations |
| Protected semantic reanalysis | 590 candidate keys revised | 970 protected routing keys left unchanged |
| Later Firefox scan `a8a274563c` | 1,813 source rows | 51 tabs and 1,762 bookmarks |
| GitHub handoff export | 43 repositories; 55 source links | Repository deduplication retains original source links |
| Latest applied export | 43 decisions/context updates | Not 43 newly created bookmarks |
| Current generated Reference HTML | 537 links | Includes configured service-console links |

The current inventory and the 537-link output were rechecked while preparing
this report. The inventory is still the saved scan, not a live view after the
user's subsequent bookmark deletion.

Different units caused considerable confusion:

- A source row is one tab or bookmark occurrence.
- A routing key is a kind plus normalized URL, potentially covering several rows.
- A Learning record can be shared across tab and bookmark kinds.
- A Reference placement is an exact URL in a final shelf.
- A GitHub repository can have several exact issue, file or documentation links.
- A decision update can confirm context without writing a new destination entry.

These counts must have explicit labels. They must not be presented as
interchangeable totals.

## 2. What happened

### 2.1 Recovery and reconciliation came before routing

The user had prior decisions and imported bookmarks from another device. A
simple fresh classification would have ignored that history.

The November 13 backup contained 352 normalized URLs absent from the then-current
inventory. All 352 already had applied decisions. There were no missing,
untriaged URLs in that comparison. Restoring everything would have revived
already handled material.

The Reference HTML was also initially easy to mistake for a backup. It contained
only accepted Reference choices and configured consoles, not every original
bookmark or every destination type.

**Lesson:** reconcile backups against both current sources and applied history.
Absence from the browser is not evidence that a resource was lost.

### 2.2 Full routing was completed, but quality initially lagged coverage

The user requested this assistant as the routing brain. A sanitized local-file
handoff was implemented instead of silently calling a different model backend.

The first delivery stopped after a 50-item pilot even though the user wanted full
analysis. The user had to ask why the rest was unfinished. The remaining eligible
items were subsequently analyzed.

Later feedback exposed a deeper problem: some superficially complete proposals
used generic rationales and broad Reference destinations without enough
item-specific reasoning. Complete schema coverage had been mistaken for
satisfactory semantic work.

A protected reanalysis then revised 590 untouched candidates using individual
recommendations, explicit user preferences and targeted public checks where
necessary. The previously approved and edited material was preserved.

**Lesson:** a batch size is not a completion boundary. Report remaining work
explicitly and evaluate recommendation usefulness separately from coverage.

### 2.3 Review exposed interaction and persistence problems

The user needed to move many links to arbitrary existing destinations, select
secondary projects without a tiny multiselect, drop batches, and keep their
place while changing one item.

The app also exhausted browser storage because persisted undo snapshots competed
with current decisions. Reloading could lose the Back history even though other
state survived. These were not just cosmetic problems: they undermined trust in
whether work had been saved.

Bulk controls, searchable pickers, in-memory undo, explicit progress backup and
clearer save failures were added during the review.

**Lesson:** review state is user data. Storage, recovery and stable navigation
must work before asking someone to process hundreds of links.

### 2.4 The information architecture changed during the run

Many singleton Reference folders made the output feel more fragmented than
organized. The user approved broad shelves rather than retaining every old
folder name.

The separation between reading and practice also confused the purpose of the
Learning output. A unified resource record was introduced, with subjects and
understanding/practice activities as connected dimensions.

**Lesson:** agree on output structure before bulk review. Presentation changes
must not silently invalidate approvals or rewrite original decision identity.

### 2.5 A later scan exposed repeat-run and handoff gaps

The Firefox-only scan found many familiar resources, including an imported
Reference collection. Changes in source context and stale proposals could bring
previously organized links back into review.

The user also wanted GitHub repositories sent to star-sort rather than mixed into
general tools. Exporting an intake packet introduced another state: locally
pending, but not yet imported into the destination.

The app was updated to reuse matching applied choices independently of source
cleanup eligibility, and to make pending GitHub packets recoverable.

**Lesson:** "already filed" and "safe to remove this particular source" are
different questions. Moving a bookmark into an imported folder should not
reopen its unchanged filing decision.

### 2.6 Final application still required manual verification

The user's final 43-decision apply wrote project/backlog notes, two Learning
records, updated Reference HTML and recorded decisions/context updates.

Read-only checks of that final export found:

- 25 explicit drop choices, which require no saved destination.
- 12 file-backed choices whose exact URLs were found in their destination notes.
- Four Reference choices already in their expected Firefox folders.
- Two Reference choices still in the original dump folder rather than their new
  shelves.

At that checkpoint, 535 of the 537 generated Reference placements already
existed in Firefox. The imported collection contained 631 rows but 569 unique
exact URL/folder pairs: 62 extra duplicate copies. Reimporting the complete file
into that existing collection would not have been a synchronization operation.

The user later reported deleting all existing bookmarks and bookmark folders.
The full 537-link Reference file was then identified as the file to import.
The final import after that deletion has not been independently checked.

**Lesson:** cleanup instructions must depend on current destination state. A
full import is appropriate for an empty replacement destination, not automatically
for an already populated one.

## 3. Failure analysis and actual fixes

| Observed problem | Root cause | Implemented response | Remaining limit |
|---|---|---|---|
| Full analysis stopped at 50 | Internal batch size became the delivery boundary | Completed remaining eligible routing and checked coverage | Future runs still need an explicit completion contract |
| Generic, shallow destinations | Metadata coverage was treated as semantic quality | Protected, item-specific reanalysis of 590 candidates | No persistent semantic preference learner |
| Previously reviewed links appeared again | Applied choices lost precedence; context changes reopened filing | Applied-choice baseline and `matchesFiledDecision` | Cleanup still needs current source/context checks |
| "Yes" appeared stuck | Guided answer skipped earlier manual moves needing reconfirmation | Removed the unconditional moved-row skip | Changes in actual choices still legitimately require review |
| Moving one row changed the question | Full queue rerender/resort reset the user's place and selections | Remove resolved rows in place; advance only when empty | Broader usability was not visually audited end to end |
| Selecting dozens of GitHub links was tedious | No efficient within-question selection workflow | Search, Select only matches, Tick shown and Untick shown | Hidden selections must remain visibly counted |
| Project/relevance selection was painful | Native multiselect and narrow bulk actions | Searchable project checkboxes and all-destination move modal | Moves are explicit approval actions, not suggestion updates |
| Progress could not be saved | Many full undo snapshots filled localStorage | In-memory undo, obsolete-history cleanup, backup/restore and explicit save warnings | Undo does not survive reload |
| Export seemed lost | Download request was confused with a saved file; Back was memory-only | Re-download pending intake and return-to-review controls | No automatic confirmation that the browser saved a download |
| Renamed GitHub file was missed | Search relied on generated filename patterns | Found and validated the user-renamed JSON by contents | Artifact discovery remains too dependent on conversation |
| Identical Reference bookmarks repeated in review | Every source ID was rendered as an independent question row | Conservative copy grouping, preserving underlying IDs | Different contexts or edits intentionally remain separate |
| Reference output could repeat identical placements | Export deduplication did not use final shelf plus exact URL | One exact URL per final shelf; merge notes and relevance | Existing Firefox duplicates are not removed |
| Too many narrow folders | Old folder taxonomy leaked directly into output | Broad Reference shelf mapping | Unmapped/new destinations remain possible |
| Reading and practice felt disconnected | Two queue-oriented routes duplicated resource work | Canonical Learning record with link-only indexes | No historical migration or Dojo implementation |
| Cleanup language sounded authoritative | Applied routing was presented too much like verified saving | Clearer review labels and documented limits | CLI `DELETE`/`EMPTY` suggestions still lack a destination-verification gate |

## 4. Durable product and routing decisions

### 4.1 Classify the resource's role, not just its subject

An article mentioning marketing is not automatically a new business task. A
developer tool is not automatically a backlog project. Filing must consider
whether the user intends to use it now, study it, retain it as reference or
discard it.

Use one primary home and optional secondary project relevance. Do not duplicate
tasks just because a resource could help several projects. Preserve the user's
notes about intended use.

Meaningful source folders are evidence. Dump, later, import and date folders are
mostly provenance. Neither should override an explicit user choice.

Prefer a reasonable provisional broad placement when metadata supports one.
Use Unsorted for genuinely opaque material, not as a substitute for analysis.
Do not invent an active project, prerequisite mastery or an implementation task
to make a classification look decisive.

### 4.2 Carry these confirmed preferences into the next batch

- Music Theory may include music history, artists and listening context.
- General marketing supports Venture OS M3 unless it belongs to a specific
  project.
- Relevant PR-review tools may belong to pr-goblin, with Forge as secondary
  relevance; a generic future-project bucket is not always appropriate.
- SwingSociety promotion resources can belong to the registered
  swing-society-web project.
- Persistent workspace tabs, including the user's stack workspace, must not be
  treated as disposable merely because they are service consoles.
- Personal, hobby, career and historical research are legitimate references.
  Not every saved link needs to become productive work.
- The Career collection supports a biweekly job-search routine. A finer
  boards/vacancies/research split was discussed, not implemented.

These are explicit run findings, not proof that the app now learns preferences
automatically. Include them in the next routing brief and protect existing
choices.

### 4.3 Keep Reference broad and Learning connected

The approved broad Reference shelves include Accounts & Admin, Tools &
Resources, Design & Creativity, Reading & Research, Books, Music & Dance,
Health & Movement, Home & Garden, Food & Brewing, Outdoors & Travel, Shopping &
Gifts, Car, Career and Watch & Play. Books / Wishlist remains an intentional
subcollection. Configured service consoles are also retained in output.

Shelf consolidation is a display/export layer. It does not rewrite the raw
historical targets or manufacture a new approval.

Learning now uses one URL-keyed resource record, with subject links and optional
understanding/practice activities. Web Fundamentals, Software Craft, Software
Architecture and AI Engineering also connect to Computer Science. Subject and
practice indexes link to the same record.

This is link filing plus learning seeds, not page-content extraction, a generated
curriculum, a mastery assessment or a completed Dojo integration. Historical
notes are not automatically migrated.

### 4.4 GitHub has two independent responsibilities

A repository belongs in a catalog; a specific issue, source file or guide may
also have a project or Learning destination. Catalog membership must not erase
that exact deep link or its purpose.

The implemented star-sort intake:

- Deduplicates repository names case-insensitively.
- Preserves all source records, exact URLs, notes and decisions.
- Validates and merges a local intake file idempotently.
- Does not star/unstar repositories, classify them or update curated verdicts.
- Does not prove a destination has been verified or release sources for cleanup.

At the last explicit check, the valid 43-repository/55-source export existed as a
user-renamed file, but the real star-sort intake file had not been created.
Whether the user subsequently imported it is not established by this report.

## 5. State and identity rules that must not regress

### 5.1 The workflow needs separate states

The required conceptual lifecycle is:

```text
Discovered -> Reconciled -> Proposed -> Accepted -> Exported
           -> Applied -> Destination verified -> Cleanup eligible
```

GitHub handoff pending, explicit keep and source warnings are separate conditions,
not aliases for completion. Explicit drop requires no saved destination, but
still does not override pinned/keep/source-safety protections.

This lifecycle is a design requirement. The entire chain is not currently
implemented as durable, queryable states.

| State | What it proves | What it does not prove |
|---|---|---|
| Proposed | A destination was suggested | User agreement |
| Accepted | The user approved a particular choice | A destination was written |
| Exported | A payload was requested/generated | The download exists or was imported |
| Applied | Writes/context updates were recorded | Every destination still contains the resource |
| Already organized | The current filing choice matches history | This source can safely be removed |
| GitHub pending | A local handoff was queued | Intake import, starring or catalog completion |
| Destination verified | Current content matches the requirement | Whole-folder cleanup without checking every source |

### 5.2 There is no single universal duplicate key

Use identity appropriate to the operation:

| Operation | Identity | Preservation requirement |
|---|---|---|
| Source tracking | Individual item ID and source fingerprint | Browser/profile/folder/group provenance |
| Proposal reuse | Kind plus normalized URL | Retain all source contexts |
| Learning resource record | Normalized URL across kinds | Retain different subject/activity choices |
| Reference export | Exact URL plus final shelf | Preserve fragments, subpages and intentional placements |
| GitHub catalog intake | Case-insensitive repository identity | Preserve every exact source link |

Normalization drops tracking details and fragments for some reuse operations.
That is not a license to discard exact URLs from output or deep-link provenance.
The different equivalence rules are deliberate and need focused regression tests.

### 5.3 Human decisions outrank stale proposals

The current effective-choice precedence is:

1. A local manual destination move.
2. A captured local choice snapshot.
3. The previously applied compact choice.
4. The current model/policy suggestion.

Matching applied choices leave guided review and new decision exports, even if
the source folder changed. Strict source/context matching remains separate for
cleanup. New copies with ambiguous historical Learning variants require review
rather than arbitrary selection.

Feedback-driven reanalysis protects all touched rows, including note-only,
secondary-relevance-only and unaccepted edits. If a duplicate shares a protected
routing key, that key is protected. A bulk correction is one correction event,
not dozens of independent preference votes.

## 6. Safety, recovery and assistant lessons

### 6.1 Preserve the evidence before changing the workflow

- Browser bookmark/tab backups, progress backups, accepted-decision exports,
  applied history and destination files serve different purposes.
- The Reference HTML is not a complete backup.
- A saved inventory is not a live browser view.
- A progress backup includes unaccepted edits; a decisions export does not.
- Browser-local state is valuable but insufficient as the only durable record.
- No rescan should replace identities while the user is actively reviewing.
- Rebuilding the same review page is different from scanning again.

The source readers copy browser stores for read-only inspection. The tool does
not implement browser cleanup. The user's manual deletion is not an automated
tab-rescue cleanup outcome.

### 6.2 Privacy boundaries must survive convenience improvements

The assistant routing request uses sanitized titles, hosts, paths and source
contexts. Query strings, raw cache keys and browser profile paths belong in the
private manifest, not in the model-facing request. Private-host titles are
withheld.

The analysis was primarily metadata-based. Targeted public checks were used
during reanalysis, but this was not full page-content reading of every resource.
Model labels in handoff imports are operator declarations, not independently
authenticated API identities.

### 6.3 Communication needs to reduce work, not create it

The assistant should have done better in several specific ways:

- Complete the requested scope instead of handing back an unrequested pilot.
- Admit shallow recommendations rather than equating item coverage with quality.
- Look for local, renamed artifacts by format and content before declaring an
  export missing or asking the user to attach a file already on disk.
- Give one exact command and exact output location, not ambiguous verbs such as
  "apply" or "export" without the artifact involved.
- Distinguish the review page, bookmark import file, project notes, Learning
  records and GitHub intake.
- Explain the next required action, with a precise stop condition.
- Avoid implying that warnings and manual checks constitute an implemented
  safety gate.

The late discovery of a need for output verification was particularly costly.
The app should tell the user what remains in one place rather than relying on
this conversation as its control plane.

## 7. Follow-up priorities before relying on a smooth 600-link run

These are proposed changes, not completed features.

| Priority | Work | Observable acceptance criterion |
|---|---|---|
| P0 | Durable completion/verification summary | One view identifies accepted-but-unapplied, missing outputs, pending handoffs and unverified destinations |
| P0 | Destination verification and cleanup gate | Missing destination URLs prevent cleanup eligibility; restoring them permits a fresh successful check |
| P0 | Safe CLI cleanup wording | No unconditional-looking `DELETE`/`EMPTY` instruction is emitted from routing history alone |
| P0 | Explicit Reference import mode | Replacement and additive workflows are distinguished before import; existing contents are compared |
| P0 | Durable pending handoff tracking | GitHub pending state can be recovered/reconciled across scans, not just from the current browser session |
| P1 | Carry-forward routing brief | The confirmed preferences above are available before routing; no implicit persistent learner is claimed |
| P1 | Artifact manifest and discovery | Show format, scan, timestamp, path and purpose; valid renamed exports remain discoverable |
| P1 | Persistent workspace policy | A confirmed keep-open group stays protected on later scans, rather than relying on repeated manual corrections |
| P1 | Consolidate remaining review copy/actions | Acceptance, drop, queueing and cleanup labels have one consistent meaning |
| P2 | Broader usability and recovery rehearsal | A representative review completes without lost selections, unexplained navigation or ambiguous save state |

Destination verification must inspect contents, not just file existence. A
project inbox must contain the relevant link; a Learning record must contain
the resource; a Reference destination must contain the required placement.
Video and GitHub handoffs need destination-specific evidence. A downloaded
queue summary or an intake packet is not proof of downstream processing.

Existing protection rules remain necessary even after verification: exact source
matching, pinned/keep protection, source-read warnings and pending handoffs.
Do not implement automatic browser deletion as a shortcut around these checks.

## 8. Operational runbook for the next approximately 600 links

This section uses currently available commands. Verification and import
comparison remain operator-assisted where noted. Do not execute it until the
next source batch is identified and the user is ready.

### Phase A: Freeze and preserve the completed run

1. Save a fresh native bookmark backup and preserve current tab/session recovery.
2. Use Backup progress on any still-relevant review state before a new scan.
3. Retain the current inventory, route cache, applied ledger, outputs and exports.
   The next scan archives earlier run artifacts, but this is not a substitute
   for browser and progress backups.
4. Confirm whether the 537-link Reference import actually completed and whether
   the GitHub intake was imported. Do not infer either from the last command
   suggested in chat.
5. Identify where the next 600 links are and what else is in that source. The
   current CLI scans browser profiles; it does not provide a generic
   `import-600-links` command. Plan source staging explicitly rather than
   pretending a profile scan is restricted to that batch.

**Exit condition:** the previous run is recoverable and the new batch boundary
is understood.

### Phase B: Reconcile before spending model or review effort

Use an explicit source rather than discovering unrelated profiles by default.
For the Firefox profile used in this run, from the repository root:

```bash
bin/tab-rescue scan \
  --firefox ~/.config/mozilla/firefox/buxjyd3d.default-release \
  --no-embed
bin/tab-rescue reconcile
```

Inspect source warnings and reconcile new URLs, previously proposed links,
previously handled choices, changed contexts and absent historical links.
The saved scan after this run predates the user's deletion/import activity, so
the first new reconciliation will naturally include those changes too.

Do not reset the route cache or applied ledger. Do not restore all absent links
from an old backup. Do not mistake every imported copy for a new resource.

**Exit condition:** all discovered source rows are accounted for; previously
filed matching choices stay outside the new guided-review queue.

### Phase C: Route the entire eligible batch

1. Supply the confirmed preferences and broad shelf/Learning model up front.
2. Use the existing sanitized assistant handoff:

   ```bash
   bin/tab-rescue route-export --limit 50
   # Assistant authors the complete response for the emitted request.
   bin/tab-rescue route-import out/agent-routing/<request-id>.response.json \
     --model-label <actual-author-model-label>
   ```

3. Repeat exports/imports until no eligible keys remain. Fifty is a manageable
   transport batch size, not permission to stop after the first request.
4. Check representative recommendations for item-specific rationale, valid
   destinations, preserved deep links and no invented projects/tasks. If those
   checks fail, correct untouched proposals before requesting mass acceptance.
5. Report new analysis separately from reused prior decisions and policy-only
   proposals. Six hundred source links do not necessarily require 600 model
   decisions.

**Exit condition:** no eligible item is left unanalyzed; remaining ambiguity is
visible and honest, not hidden behind generic rationale.

### Phase D: Review exceptions without losing momentum

Use the guided review for new or genuinely changed filing choices. Use search
and Select only matches for targeted batch actions. Keep the hidden-selection
count visible. Keep notes and secondary relevance rather than duplicating tasks.

If a repeated preference error appears, export Improve suggestions immediately.
Do not finish hundreds of bad recommendations first. Reanalyse only untouched
candidates, preserving snapshots and prior approvals.

Do not rescan while the user is reviewing. Before refreshing after UI changes,
save progress. A page refresh can retain decisions but cannot restore in-memory
undo history.

**Exit condition:** each relevant row is explicitly approved, already organized,
kept, dropped, intentionally unresolved or pending a named handoff.

### Phase E: Apply an explicit export

Use the exact newly exported filename rather than relying on the newest matching
download when several exports exist:

```bash
bin/tab-rescue apply /absolute/path/to/decisions.json --dry-run
bin/tab-rescue apply /absolute/path/to/decisions.json
```

Only run the second command after the dry-run destinations are correct.
Feedback files, progress backups and GitHub intake packets are not decisions
files and must not be passed to apply.

For GitHub, use its independent local intake command with the actual filename:

```bash
python3 ~/Dev/projects/star-sort/star_sort.py \
  --intake /absolute/path/to/github-intake.json
```

That command stages intake, not stars or classification. Keep pending status
until the intended downstream outcome is checked.

**Exit condition:** selected decisions have corresponding successful write or
context-update outcomes, and downstream handoffs are not misreported as complete.

### Phase F: Verify outputs, then decide on source cleanup

Check exact resource presence in project/vault destinations and the expected
Reference placements. Reconcile browser Reference contents before selecting
an import strategy:

- Empty, deliberately replaced collection: import the complete organized file.
- Existing collection: compare contents first; do not assume HTML import merges
  or synchronizes shelves without duplicates.

Creating a tiny delta HTML file can still create an extra root folder in Firefox.
For a few missing placements, moving existing bookmarks may be clearer.
Neither blanket deletion nor repeat full import is the universal default.

Leave pinned, kept-open, warning-affected and pending-handoff sources alone.
Do not close a whole group merely because some members are resolved. Manual
cleanup remains a separate explicit action, with backups retained.

**Exit condition:** every source selected for removal has a current matching
decision and the required verified destination, or an explicit drop choice,
with no protection or pending-handoff blocker.

## 9. Definition of a genuinely smoother next run

Judge the next run against measurable outcomes:

- Every discovered row is accounted for; the actual approximately 600-link
  batch is distinguishable from historical/imported material.
- Zero matching previously applied choices reopen solely because folders changed.
- Zero accepted, moved, noted or relevance-edited choices are overwritten by
  reanalysis.
- Zero eligible routing keys remain when analysis is declared complete.
- Zero unexplained generic bulk rationales substitute for semantic review.
- Zero silent save failures; a backup can recover current decisions and pending
  handoffs. Undo persistence is not promised.
- Zero exact URL/final-shelf duplicates occur in generated Reference HTML.
- Distinct deep links, source contexts and conflicting choices remain preserved.
- An identical accepted apply replay produces no duplicate destination work,
  while legitimate amendments remain detectable.
- Pending intake is never counted as completed downstream processing.
- No cleanup recommendation is presented as safe without its necessary checks.
- The final handoff names the actual output files, what was verified and the
  exact remaining actions.

These are acceptance criteria, not claims that all corresponding automation
already exists.

## 10. Validation history and final status

During implementation, the latest recorded full tab-rescue suite passed 125
tests; the star-sort suite passed 14. Focused checks covered handoff validation,
protected feedback, duplicate output, repeated-run skipping, Learning identity,
idempotency and stale manual confirmations. A temporary-vault simulation
processed 256 accepted Learning decisions into 254 shared resource records.

Those are historical validation results from this run, not a new test execution
for this report, and not an end-to-end visual usability sign-off.

Known final boundaries:

- The generated Reference HTML exists with 537 links.
- The latest 43-decision apply completed, with the limited destination checks
  described above.
- All historical project/vault destinations have not been independently verified.
- The user's latest bookmark deletion is reported, not reconstructed from a
  fresh scan. The subsequent full import is not independently confirmed.
- The GitHub export was valid; subsequent real intake status remains unconfirmed.
- No automatic destination-verification receipts or browser cleanup exist.
- The run's implementation changes remain uncommitted at report preparation.
- The next 600 links have not been scanned or sorted as part of this report.

The main lesson is not "use better categories." It is **preserve decisions,
reconcile before reviewing, make every handoff recoverable, and prove that the
resource arrived before calling the source disposable.**
