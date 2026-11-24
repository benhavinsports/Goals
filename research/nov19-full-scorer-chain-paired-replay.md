# Nov19 full-engine scorer/feeder chain replay — REJECTED (not 3/3)

**Production untouched. This research branch is not mergeable by performance criteria.**

Both original G0–G18 engines were replayed on independent SQLite copies of the same November 19 reconstructed source evidence. For that slate, 1,595 official historical NHL goal events from 346 earlier games were joined to their actual credited scorer and assists by exact game ID, official event ID, and player ID. 398 immutable-versioned mechanism source receipts were enriched. The source was retrieved Nov23, so this is **retrospective**, not a proven pregame capture.

The original G0 attack sides and goalies were **identical** in both runs. All 20 master positions and 16 original overlay operations were executed. No manual recipients or postgame Nov19 scorer names were injected.

| Check | Old source-verified G16 engine | New coordinated scorer/assist actor-chain engine |
|---|---:|---:|
| G4 PASS | 559 | 559 |
| G5 PASS | 219 | 219 |
| G10.5 PASS | 359 | 342 |
| G10.5 ELIMINATED | 64 | 44 |
| G10.5 NOT_EXECUTED | 209 | 246 |
| G17 PASS | 89 | 81 |
| G18 PASS | 3 | 0 |
| Core | Holmström, Kaprizov, Robertson | NO CORE |
| Official goal grade | **1/3 LOSS** | **NO CORE, NOT A WIN** |

New gate receipts for the original three Core candidates:
- **Holmström (0 goals):** G10.5 became NOT_EXECUTED; several non-reciprocal teammate chains remained unresolved.
- **Kaprizov (1 goal):** G10.5 became NOT_EXECUTED; the new actor-pair requirement removed an actual scoring leg.
- **Robertson (0 goals):** G10.5 became ELIMINATED; an observed scorer/assister relationship favored four rivals.

**Inference limited to the observed replay:** Historical scorer-versus-assist actor identity is useful for attributing *past* goal ownership. Requiring a reciprocal scorer/assist relationship in past games to decide *tonight's* scorer is too restrictive. This alone does not solve actual future goal ownership. G4, G5, G10, G12 and G15 gate outcomes remain unchanged, so simply appending the chain to those gate evidence fields is not a coordinated scoring-logic fix.

**Decision: REJECT the scorer-selection behavior for production.** A passing build or historical 1/3 is not the user's accepted 3/3. Keep the branch as research, and do not modify main, frozen cards, or public dashboard.

Validation artifact: `NHL_TRUE_BLENDER_nov19_scorer_chain_replay_bundle.zip` retained with the conversation, including both gate-count summaries, leg-level gate outcomes and provenance checks.
