---
type: runbook
title: Install and run tab-rescue (draft)
updated: 2026-12-09
---

# Install and run tab-rescue (draft)

Draft written from the README; review before relying on it.

**Use when:** setting tab-rescue up on a machine, or running the tab-to-destination flow.

1. Precondition: Python 3.14 and numpy. For `route` and `apply`, a yt-extract checkout at the path in
   `tab-rescue.toml` (`yt_extract`, default `~/Dev/projects/yt-extract`).
2. Optional: link `bin/tab-rescue` into `~/.local/bin` so it works from any folder.
3. `bin/tab-rescue scan --auto` reads the browsers (read-only) and writes `out/inventory.json` and `out/review.html`.
4. `bin/tab-rescue route` proposes a destination per item (model call per 50 items).
5. Open `out/review.html`, answer the questions and export the decisions file to `~/Downloads`.
6. `bin/tab-rescue apply --dry-run` shows what would be written; `bin/tab-rescue apply` writes the newest
   `~/Downloads/tab-rescue-decisions*.json`.
7. After editing `tab-rescue.toml`, `bin/tab-rescue page` rebuilds the page without a model call.

**Check:** `python3 -m unittest` passes; `apply --dry-run` lists the expected writes.
**Rollback:** `apply` only appends or prepends to inbox and list files; remove the added lines by hand.
Browser profiles are never written.
