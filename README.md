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
