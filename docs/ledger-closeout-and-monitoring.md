# Player Ledger coverage closeout and operations

The live data/ledger-coverage.json report is produced from the exact player-ledger artifact on every dashboard release. Its input SHA-256 is the hash of the unmodified player-ledger bytes. It enumerates every named skater and goalie, every officially credited goal, and all four event-field evidentiary states. Multiple card views do not count as multiple goals.

The audit fails on the wrong credited player or goalie, duplicates, an unexpected empty-net goalie concession, a wrong official source, or disagreement between the mirrored views. The Dec. 14 conflict register preserves original claims and exact archive and broadcast receipts. A value without a field-level receipt is not counted as source-backed. An unverified field does not mean zero.

The read-only monitor checks every six hours and on the workflow's first push. It retries transient downloads, verifies integrity and freshness (maximum 30 hours), and keeps the downloaded snapshot and audit artifact for 30 days. These checks do not run Blender or choose picks.

## Frozen and live field-review registers

- `data/ledger-dec14-conflict-register.json` is the immutable December 14 review snapshot. Do not append later disagreements to it or rewrite its frozen counts.
- `data/ledger-live-conflict-register-2026-12-15.json` stores newer live source disagreements. New records must include exact game, event, scorer and goalie IDs, field, competing source URLs, a concise finding, and excerpt hashes whenever verbatim text is included.
- The Pages player-card build and the public coverage audit load both registers. A review attaches only when all four event identity fields match. Every competing claim and source remains visible on both scorer and goalie cards; no review record silently overwrites the card's existing value.
- The current combined register contains 26 reviews: 24 frozen (21 open, 3 resolved/compatible) and 2 live (both open). The two live conflicts are Liam Ohgren vs. Yaroslav Askarov (glove-side vs. blocker-side) and Cole Caufield vs. Jeremy Swayman (blocker-side vs. glove-side).
- Keep unresolved disagreements visible as conflicts. Do not turn a source disagreement into a forced value or use it to eliminate a player.
