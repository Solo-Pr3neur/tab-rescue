---
type: reference
title: tab-rescue docs
updated: 2026-12-09
---

# tab-rescue docs

What this repo is: see the [README](../README.md). Agent rules: [AGENTS.md](../AGENTS.md).

## Reference
- [Architecture (draft)](reference/architecture.md): how scan, route and apply fit together

## Decisions
None yet.

## Runbooks
- [Install and run (draft)](runbooks/install-and-run.md): set up and run the scan, route, apply flow

## Work
Plans, handoffs, reviews and one-off checklists: [work/](work/), newest first. Each expires (see its header);
the Friday sweep folds lasting facts into Reference or a decision and deletes it.

## Exempt
Folders owned by tools, skipped by the docs check:
- `tab_rescue/prompts/`: model prompt used by `route.py`, not documentation
