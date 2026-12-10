---
type: work
title: "Session 10 Dec 2026: WIP review and one INBOX.md per project"
updated: 2026-12-10
expires: 2027-01-09
---

# Session 10 Dec 2026: WIP review and one INBOX.md per project

**Chat scope:** this thread (+ forks), not whole-repo
**Branch (this chat):** none left; `wip/ganbare-2026-12-09-main` and `feat/inbox-md` are merged and deleted
**Related:** tab-rescue #4, #5, #6, #7; yt-extract #2; ci-templates #8 (tag `v1.2.2`); anastasov-web #4, #5; spouce-couch #5; venture-os #3; swing-shuffle #684
**Forge log:** not a Forge project

### What happened this session
- WIP branch reviewed: it implements the P0 follow-ups of `docs/work/2026-11-18-run-retrospective.md`. Fixed 3 bugs (kept-open tabs in redo/feedback exports, copy placements that could never be cleared, star-sort status going back) and small ones; docs brought up to date → merged as #4.
- One `INBOX.md` per project, one `##` section per source: shared writer `tab_rescue/inbox_md.py` (identical copy in yt-extract), flock + atomic replace, tests with two tools on one file. tab-rescue writes `## Tabs`, yt-extract `## YouTube`.
- #5 merged into the WIP branch instead of `main` (the base branch still existed after #4 merged, so GitHub did not retarget it); the same commit went to `main` as #6.
- Migration run on ganbare: 18 folders, 29 old files merged into `INBOX.md`, counts checked against the dry run (0 mismatches). Backups in `~/Dev/tmp/inbox-merge/backup/`.
- `INBOX.md` is local only: client repos exclude it via `.git/info/exclude`; anastasov-web, spouce-couch (staging) and venture-os ignore it in `.gitignore`.
- ci-templates docs-check allows `INBOX.md` at a root and one folder down; tagged `v1.2.2`; swing-shuffle, anastasov-web and tab-rescue bumped.

### Commits this session
| Commit | Summary |
|---|---|
| `70363b4` | Fix review findings (kept-open tabs, copy placements, star-sort status) |
| `6f34f2f` | Retrospective to docs/work; architecture, runbook, AGENTS.md up to date |
| `0a120ca` | One INBOX.md per project: tab-rescue writes its ## Tabs section; migration script |
| `5e5c239` | ci: ci-templates v1.2.2 |

### Next actions
#### Must do
- [ ] Apply the agent-config rules patch (`~/Dev/tmp/inbox-merge/patches/0001-*.patch`, root `AGENTS.md` §10), merge, then `./bootstrap.sh --apply` on ganbare and alfa
- [ ] spouce-couch `v1`: commit the deletion of `TAB-INBOX.md` and merge `staging` in when the WIP is picked up
#### Should do
- [ ] Tab fingerprint includes title and window (#8)
- [ ] `report.last_export()` only reads `~/Downloads` (#10)
#### Nice to have
- [ ] reconcile rebuild is O(n×m) (#9)
- [ ] Delete `scripts/migrate-inbox.py` once alfa is confirmed clean (#11)

### Learning topics
- Stacked PRs and base-branch retargeting (GitHub retargets only when the base branch is deleted)
- Concurrent-safe file edits: `fcntl.flock` on the folder + temp file + `os.replace`
- Migrations that can stop anywhere: backup with checksums, merge, verify by line multiset, then delete
- Keeping files out of git: `.git/info/exclude` vs `.gitignore` vs `git rm` of a tracked file

### Operator steps
None beyond the Must-do items above (agent-config is applied by the user, per the global rules).
