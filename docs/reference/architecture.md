---
type: reference
title: Architecture (draft)
updated: 2026-12-10
---

# Architecture (draft)

Draft written from the README and the code; review before relying on it.

tab-rescue turns open browser tabs and bookmarks into one destination per item. Python 3.14, stdlib plus numpy,
entry point `bin/tab-rescue` (or `python3 -m tab_rescue` inside the repo). Subcommands live in `tab_rescue/cli.py`.

## Pipeline

1. **scan** reads Firefox (`firefox.py`: session store via `lz4.py`, bookmarks from `places.sqlite`) and the
   Chromium family (`chromium.py`: bookmarks JSON, SNSS session files). Profiles come from `discover.py`
   (`--auto`) or flags. Browser files are only copied to a temp dir (`tmpcopy.py`) and read from the copy.
2. `analyze.py` and `normalize.py` find duplicates, temporary tabs and stale items. `cluster.py` groups items
   (numpy k-means) using Ollama `nomic-embed-text` embeddings (`embed.py`, localhost only) or TF-IDF.
3. `report.py` writes `out/inventory.json` and the self-contained `out/review.html`
   (`review_template.html`, no network requests).
4. **route** proposes one destination per routing key (kind + normalised URL). Either a configured model
   (`route.py`, `prompts/route.md`, one call per batch) or the assistant file handoff (`handoff.py`:
   `route-export` writes a sanitised `.request.json` and a private `.manifest.json`; `route-import`
   validates the answer). Destinations, the project registry and model backends come from yt-extract.
   `reconcile.py` marks each link new, previously handled or changed-context against the ledger, so
   applied choices are not asked again. Results are cached in `out/routes.json`.
5. **review** (`server.py`) serves the review page on 127.0.0.1 with a per-run token. Every answer is
   committed to `out/state.sqlite` (`store.py`) before the page shows "Saved". Opening `out/review.html`
   as a file still works, with browser storage and downloaded decision files.
6. **apply** (`pipeline.py` → `apply.py`) validates the decisions, keeps them in `out/exports/`, takes a
   snapshot (`snapshot.py`), then writes each destination (append or prepend only; learning records via
   `learning.py`). Applied choices go to `out/applied.json`; each copy of a URL keeps its own choice.
7. **verify** (`verify.py`) reads every destination back (inboxes, learning records, idea queue, a copy of
   Firefox's `places.sqlite`) into `out/verification.json`. Missing links can be marked handled or written
   back. `starsort.py` hands GitHub links to star-sort through its own `--intake` command and reads their
   status from star-sort's files.
8. **next** (`status.py`) reports where the run stands and the one next action; `cleanup.py` derives which
   tabs and bookmarks are safe for the person to remove. tab-rescue never removes anything from a browser.

## Configuration

`tab-rescue.toml` (all optional): yt-extract location, inbox file name, model, batch size, `private_hosts`,
`[stack.*]` services and `[merge_fields]`.

## Data

`out/` and `scratch/` are ignored by version control because they contain real URLs. Tests: `python3 -m unittest`.
