# NHL TRUE BLENDER — Goals

A clean repository for the user's NHL goal-scorer identification and pairing engine.

## Current live execution authority (December 16, 2026)

The **only** current selection engine is Unrestricted G0–G10: `unrestricted/run_g0_g10.py`, invoked by `unrestricted/run_from_nhl.py`. Follow [AGENTS.md](AGENTS.md), the [current gate contract](unrestricted/G0-G10-CONTRACT.md) and its [Ledger-first cutover](unrestricted/LEDGER-CUTOVER.md). The live workflow is `.github/workflows/live-execution.yml`; its version guard verifies the current Eastern slate, runner path, G0–G10 identity and returned trace. Do not reconstruct decisions from old cards or archives.

The published [player Ledger](https://benhavinsports.github.io/Goals/ledger.html) is the profile authority. Execution is separate from development; do not edit gates, Ledger, or saved cards to resolve an execution request.

## Historical source archive — not live selection authority

The earlier engine, master spec, overlay, `run_true_blender.py`, and experimental gate documents remain for historical audit only. Do not run them for current selections. Shared evidence utilities under `nhl_true_blender_engine/` are not themselves selection engines.

## Projected lineup provenance

The Unrestricted projected-lineup adapter reads dated goalie status, PP1/PP2 assignments and injury information from RotoWire's NHL starting-lineups page. It supplements these with explicit even-strength Line 1–4 player/team/position rows from RotoWire's advanced-lineups page, preserving a separate URL and timestamp for each unit. Only rows actually published by RotoWire are used; hidden or missing entries are not inferred. The official NHL current roster is used for stable player identity and the complete skater census only; it is not treated as a projected lineup. NHL.com preview articles and third-party projection feeds are not lineup inputs. Players without an explicitly sourced current unit remain in the eligible pool with deployment unknown.

## Multi-source shooter-mechanism research

G4 collects player-owned shot-type evidence from both official NHL dated play-by-play and the published MoneyPuck season shot-event ZIP. MoneyPuck rows are joined to official NHL game IDs/dates and stable NHL player IDs; their provider record IDs are never mislabeled as NHL event IDs. This evidence supplements G4 only. It does not replace official appearance/boxscore reconciliation, recent pressure, goal-credit ownership, or deployment evidence. Provider failures are retained as source failures and the pregame recovery loop continues searching; no gate verdict is fabricated.

MoneyPuck attribution: https://moneypuck.com/data.htm. Its published shot-event dataset excludes blocked attempts and its archive freshness is not assumed by the engine.

## Archived original-engine fidelity note

The retrieved conformance contract documents the full G0–G18 and 16 overlay operations, their ownership map and their timing. It does **not** contain a verbatim numbered list of the user's separate 17 scoring-alignment situations. The engine must not fabricate or substitute those 17 situations. Exact situation definitions and pairing logic must be recovered from the original user-authored material before claiming that the 17-situation layer is implemented.

## Verification note

A version check or passing test is not a verified live slate, canonical Core, or publication. Read the dated native G0–G10 output.

## Local verification

```bash
python -m pip install -r requirements.txt
python -m pip install -r nhl_true_blender_engine/requirements.txt
python -m pytest nhl_true_blender_engine/tests -q
```
