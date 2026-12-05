# NHL TRUE BLENDER — Goals

A clean repository for the user's NHL goal-scorer identification and pairing engine.

## Decision authority

The integrated selection authority is `nhl_true_blender_engine.engine.execute`. Research adapters collect evidence; they do not choose players. The engine carries the full master gate sequence G0–G18 (including G10.5) and the independent original overlay operations. One canonical G18 card is the only selection authority.

## Rebuild provenance

- `docs/MASTER_SPEC.md`: restored master supplied by the user.
- `docs/ORIGINAL_BLENDER_CONFORMANCE.md`: original master-prompt conformance contract and execution-order findings recovered from the prior engine repository.
- `nhl_true_blender_engine/`: ported engine, source adapters, evidence, storage, audit and recovery modules.
- `run_true_blender.py`: engine runner.
- `gate_executor.py`: ordered evidence-bound gate trace utility.

The old repository is used as source material only. All new commits and future repairs are in this repository.

## Projected lineup provenance

The Unrestricted projected-lineup adapter reads dated goalie status, PP1/PP2 assignments and injury information from RotoWire's NHL starting-lineups page. It supplements these with explicit even-strength Line 1–4 player/team/position rows from RotoWire's advanced-lineups page, preserving a separate URL and timestamp for each unit. Only rows actually published by RotoWire are used; hidden or missing entries are not inferred. The official NHL current roster is used for stable player identity and the complete skater census only; it is not treated as a projected lineup. NHL.com preview articles and third-party projection feeds are not lineup inputs. Players without an explicitly sourced current unit remain in the eligible pool with deployment unknown.

## Multi-source shooter-mechanism research

G4 collects player-owned shot-type evidence from both official NHL dated play-by-play and the published MoneyPuck season shot-event ZIP. MoneyPuck rows are joined to official NHL game IDs/dates and stable NHL player IDs; their provider record IDs are never mislabeled as NHL event IDs. This evidence supplements G4 only. It does not replace official appearance/boxscore reconciliation, recent pressure, goal-credit ownership, or deployment evidence. Provider failures are retained as source failures and the pregame recovery loop continues searching; no gate verdict is fabricated.

MoneyPuck attribution: https://moneypuck.com/data.htm. Its published shot-event dataset excludes blocked attempts and its archive freshness is not assumed by the engine.

## Critical fidelity note

The retrieved conformance contract documents the full G0–G18 and 16 overlay operations, their ownership map and their timing. It does **not** contain a verbatim numbered list of the user's separate 17 scoring-alignment situations. The engine must not fabricate or substitute those 17 situations. Exact situation definitions and pairing logic must be recovered from the original user-authored material before claiming that the 17-situation layer is implemented.

## Current status

**Engine source port in progress; not yet live-certified.** No Core is claimed. A passing import/test run is not a verified live slate, canonical Core, or publication.

## Local verification

```bash
python -m pip install -r requirements.txt
python -m pip install -r nhl_true_blender_engine/requirements.txt
python -m pytest nhl_true_blender_engine/tests -q
```
