# tab-rescue: turns browser tabs and bookmarks into next actions. Docs map: [docs/README.md](docs/README.md)

## Rules
- Browser profiles are read-only: copy files to a temp dir (`tab_rescue/tmpcopy.py`) and read the copy.
  `apply.py` is the only code that writes outside `out/`.
- Only Claude or local Ollama models may see item data; never page content or query strings.
- `out/` and `scratch/` hold real URLs and stay out of version control.
- `tab_rescue/prompts/route.md` is the model prompt used by `route.py`, not documentation.

## Verify
- `python3 -m unittest`: parsers, clustering, routing, report and CLI tests.

## Gotchas
- `python3 -m tab_rescue` only works from the repo root; `bin/tab-rescue` works from any folder.
- `route` and `apply` need the yt-extract checkout named in `tab-rescue.toml`.
