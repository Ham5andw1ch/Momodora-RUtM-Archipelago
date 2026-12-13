# Agent Guidance

Keep all project changes inside this repository. Documentation is part of every implementation change: whenever you add or modify source code, tests, build/package scripts, or configuration, update the relevant project documentation in the same change. Do not treat documentation as a follow-up task.

Use these guides according to the area changed:

- Update [CODEBASE.md](docs/CODEBASE.md) when project structure, runtime flow, or cross-component contracts change.
- Update [the Memory Bridge guide](docs/MEMORY-BRIDGE.md) for bridge, process-memory, source-map, loader, overlay, or native build changes.
- Update [the client architecture guide](docs/ARCHITECTURE.md) for client responsibilities, data flow, packaging, or protocol changes.
- Update [the Python client guide](docs/CLIENT.md) for user-visible commands, setup, operation, safety, or diagnostics changes.
- Update [the test room guide](docs/TEST-ROOM.md) when fixture setup or end-to-end test procedures change.

For changes that cross areas, update every affected guide. Keep source maps, examples, protocol descriptions, and test commands accurate. Before finishing, compare the changed behavior and validation against the relevant documentation; if a change is intentionally internal, still update the closest architecture guide to record its responsibility or constraints.

## Ponytail

Read and apply the [Ponytail skill](agent-notes/ponytail.md) for coding tasks,
following the repository guidance above.

## Client and bridge releases

Bump [VERSION](VERSION) whenever shipping changes to the client or bridge,
especially changes to requests, responses, or their meaning. Rebuild and
distribute both together. The connection handshake requires an exact match.

## Install after each build

Read [AGENTS.local.md](agent-notes/AGENTS.local.md) when it exists and follow its
post-build installation and verification steps. Keep machine-specific
installation paths in that Git-ignored file.

## Disposable test server

Use the fixture described in [goals.md](agent-notes/goals.md). For local testing, start
the server as a transient systemd user service so it stays up after the
agent's turn ends. Read `agent-notes/AGENTS.local.md` for the local startup command when
available. Reuse a healthy room unless a reset is requested, and verify a
WebSocket `RoomInfo` response before handing it over.
