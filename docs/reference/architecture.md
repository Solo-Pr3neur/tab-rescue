---
type: reference
title: Architecture (draft)
updated: 2026-12-09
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
4. **route** (`route.py`) proposes one destination per item with a model call per 50 items, using
   `prompts/route.md`. Destinations, the project registry and model backends are imported from yt-extract.
   Only titles, hosts, URL paths, tab group and folder names go to the model. Results are cached in
   `out/routes.json`.
5. **apply** (`apply.py`) writes the decisions exported from `review.html` to their destinations (inbox and
   list files, append or prepend only). It is the only code that writes outside `out/`. Applied items are
   recorded in `out/applied.json`, so re-applying is a no-op.
6. **page** rebuilds `review.html` from the last scan without a model call.

## Configuration

`tab-rescue.toml` (all optional): yt-extract location, inbox file name, model, batch size, `private_hosts`,
`[stack.*]` services and `[merge_fields]`.

## Data

`out/` and `scratch/` are ignored by version control because they contain real URLs. Tests: `python3 -m unittest`.
