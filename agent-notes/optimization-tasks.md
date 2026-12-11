# Context-Optimization Tasks

Tasks to reduce how much context these files consume for models working in this
repository. Each task is self-contained; scopes do not overlap, so they can run
in parallel. Follow the root AGENTS.md rules in every task.

Measured baseline (2026-12-11): ~634 KB of tracked content; the two
tracker_web JSON files are 132 KB (68 KB + 64 KB) and docs/ totals ~66 KB.

## 1. Dedupe tracker Web data files

**Goal.** `python-client/tracker_web/map-pieces.json` (68 KB) and
`momodora-room-mapping.json` (64 KB) are the repo's largest context cost. Make
exactly one canonical and generate the other, so a model never needs to read
both. Investigate which is the source of truth using `vectorize_map.py` and
`room-mapping.js` (the JS editor exports confirmed assignments). Options: keep
the JSON as data and generate the other at build time from a committed script,
or commit a generator script plus a README note in `tracker_web/`. Do not
hand-edit generated output afterwards.

**Scope.** `python-client/tracker_web/*`, build wiring in
`python-client/CMakeLists.txt` if needed, and the matching line in
`docs/CLIENT.md` (tracker section only). Leave uncommitted; do not git commit.

**Verify.** `python3 -m unittest discover -s python-client -p 'test_*.py'`
passes (33 tests). Generated file byte-identical to the pre-change version.
Report tracker_web bytes before/after.

## 2. Consolidate docs

**Goal.** Docs repeat the same facts across files (the 43807 bridge port appears
in ARCHITECTURE.md, CODEBASE.md, and MEMORY-BRIDGE.md; "Temporary Checks" and
"bell save" semantics appear in three files each). Give each fact one canonical
home and link from the others. Specifically:

1. Add a lookup table to the root AGENTS.md: `| Task | Read | Do not read |` —
   which files answer which question, and which to never open (the two large
   tracker_web JSON files: query with jq, never read whole).
2. Pick a canonical doc per topic (bridge protocol -> MEMORY-BRIDGE.md, client
   behavior -> ARCHITECTURE.md, user commands -> CLIENT.md) and replace restated
   prose with a link plus a one-line summary. Keep existing anchor links working.
3. Tighten prose where a table row replaces a paragraph. Fewer bytes, not fewer
   facts.

**Scope.** `docs/*.md` and the root AGENTS.md only. Leave uncommitted; do not
git commit. Leave unrelated working-tree changes alone.

**Verify.** No doc duplicates the port as prose in two places; every internal
doc link resolves (script check); report docs bytes before/after.

## 3. Source comment pass and game.py removal

**Goal.** Reduce source weight without losing comprehension.

1. Comment pass over `python-client/*.py`, `memory-helper/*.cs`,
   `MomodoraLoader.c`, `MomodoraOverlay.cpp`: delete comments that merely
   restate code or signatures. KEEP every file-header ownership banner, every
   comment explaining WHY / a live-game dependency / an ordering constraint,
   and every contract note. When unsure, keep.
2. Delete `python-client/game.py` (compatibility facade) only if grep proves
   nothing imports it (check python-client/, apworld/, test-room YAMLs, CMake
   and packaging scripts). Update callers instead of keeping the shim if needed.
   Update doc lines mentioning game.py in the same change.
3. Compact `agent-notes/goals.md` into a status table (verified / unverified /
   blocked) without dropping any factual finding from "Live gameplay findings".

**Scope.** Python client sources, memory-helper native sources,
`agent-notes/goals.md`, and minimal doc lines referencing game.py. Not
`tracker_web/` (task 1 owns it). Do not change behavior. Leave uncommitted.

**Verify.** Python tests pass (33); `compileall` on python-client succeeds.
Report bytes before/after for touched files.