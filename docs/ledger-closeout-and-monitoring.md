# Player Ledger coverage closeout and operations

The live data/ledger-coverage.json report is produced from the exact player-ledger artifact on every dashboard release. Its input SHA-256 is the hash of the unmodified player-ledger bytes. It enumerates every named skater and goalie, every officially credited goal, and all four event-field evidentiary states. Multiple card views do not count as multiple goals.

The audit fails on the wrong credited player or goalie, duplicates, an unexpected empty-net goalie concession, a wrong official source, or disagreement between the mirrored views. The Dec. 14 conflict register preserves original claims and exact archive and broadcast receipts. A value without a field-level receipt is not counted as source-backed. An unverified field does not mean zero.

The read-only monitor checks every six hours and on the workflow's first push. It retries transient downloads, verifies integrity and freshness (maximum 30 hours), and keeps the downloaded snapshot and audit artifact for 30 days. These checks do not run Blender or choose picks.
