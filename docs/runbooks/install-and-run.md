---
type: runbook
title: Install and run tab-rescue (draft)
updated: 2026-12-10
---

# Install and run tab-rescue (draft)

Draft written from the README; review before relying on it.

**Use when:** setting tab-rescue up on a machine, or running the tab-to-destination flow.

1. Precondition: Python 3.14 and numpy. For `route` and `apply`, a yt-extract checkout at the path in
   `tab-rescue.toml` (`yt_extract`, default `~/Dev/projects/yt-extract`).
2. Optional: link `bin/tab-rescue` into `~/.local/bin` so it works from any folder.
3. `bin/tab-rescue scan --auto` reads the browsers (read-only, snapshot first) and writes `out/inventory.json`.
4. `bin/tab-rescue next` says where the run stands and the one next action. Run it any time.
5. Suggestions: `bin/tab-rescue route` with a configured model, or the assistant handoff
   (`route-export`, then `route-import <response.json> --model-label <model>`), repeated until 0 remain.
6. `bin/tab-rescue review` opens the review page; answers are saved to `out/state.sqlite` as you go.
   **Finish** applies, verifies and asks the remaining questions (missing links, bookmark import, star-sort).
7. Without the page: `bin/tab-rescue apply --dry-run FILE`, then `bin/tab-rescue apply FILE`, then
   `bin/tab-rescue verify`.
8. After editing `tab-rescue.toml`, `bin/tab-rescue page` rebuilds the page without a model call.

**Check:** `python3 -m unittest` passes; `apply --dry-run` lists the expected writes.
**Rollback:** every scan, apply, write-back and star-sort handoff takes a snapshot in `out/snapshots/` (newest 12
kept). `apply` only appends or prepends to inbox and list files; remove the added lines by hand.
Browser profiles are never written.
