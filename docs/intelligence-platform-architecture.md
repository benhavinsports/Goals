# NHL Intelligence Platform — Architecture Charter

Status: architecture baseline; implementation is phased and evidence-first.
Scope: independent data and intelligence platform. NHL Blender remains a consumer and its G0–G10 selection logic is out of scope for this document.

## Shared implementation tracker

Use [Goals issue #24](https://github.com/benhavinsports/Goals/issues/24) as the handoff between platform inventory and the ongoing Ledger evidence backfill. Check it and current `main` before starting overlapping work. Post inventory findings and field-level gaps there so the backfill can pick up unclaimed evidence batches; post verified batch results there so the inventory reflects the latest Ledger. Keep the same player and event IDs, preserve existing data, and leave Blender gates and picks unchanged.

## Non-negotiable principles

1. The platform owns the durable knowledge; downstream applications consume it through versioned internal interfaces.
2. Every fact is traceable to one or more source receipts, including source identity, URL or endpoint, retrieval time, event time, source version/hash where available, and transformation version.
3. Raw observations are immutable. Corrections and new observations append revisions; they do not silently overwrite history.
4. Unknown, not collected, not applicable, conflicting, stale, and verified zero are distinct states.
5. No inferred player attribute is promoted to fact. Inferences carry method, supporting observations, confidence/calibration, and revision history.
6. Identity is resolved through stable NHL player/team/game/event identifiers, not names alone.
7. Every active player and goalie has an explicit field-level coverage report. Completeness is measured against a versioned contract, not record counts.
8. Historical facts, season aggregates, current status, and projected information are stored separately with valid-time and observed-time semantics.
9. Collection failures never become negative evidence and never eliminate a player.
10. The Blender's gate logic is not changed by data-platform work.

## Logical architecture

- **Source adapters:** scheduled and on-demand ingestion from official NHL feeds, NHL EDGE, MoneyPuck and other approved providers. Each adapter has a documented contract, rate limit, retry policy, and health check.
- **Immutable evidence store:** raw payloads, checksums, retrieval metadata, source references, event identity, and parser version.
- **Canonical entity registry:** players, goalies, teams, games, rosters, lines, officials, and events keyed by stable IDs; alias and identity-resolution history.
- **Canonical event store:** credited goals and other relevant events with game/event IDs, participants, coordinates/zone where available, strength, shot type, assists, goalie-in-net, and source receipts.
- **Feature and profile store:** reproducible player/goalie profiles, archetype evidence, handedness, position, finishing mechanisms, deployment, goalie vulnerabilities, and interaction records.
- **Relationship graph:** scorer-to-goalie, shooter-archetype-to-goalie-concession, teammate/assist, line/PP, team/opponent, event-to-profile links.
- **Quality and coverage engine:** field-level requirements, source freshness, duplicate detection, cross-source conflicts, reconciliation checks, and repair queues.
- **Internal query/API layer:** versioned, read-only contracts for Blender and UI. No gate logic lives in ingestion or profile builders.
- **Ledger UI:** searchable player and goalie cards, event timelines, source receipts, charts, field coverage, change history, and unresolved-evidence views.
- **Operations:** scheduler, ingestion runs, dead-letter/retry queue, monitoring, data snapshots, backups, and reproducible rebuilds.

## Canonical evidence record

Required common fields:
- evidence_id (stable deterministic identifier)
- entity_type and entity_id
- evidence_type and normalized_value
- raw_value and raw_payload_reference
- source_id, source_uri, source_record_id
- observed_at, valid_from, valid_to (nullable)
- retrieved_at, parser_version, schema_version
- verification_status: verified | corroborated | provisional | conflicting | unavailable
- confidence (nullable; never fabricated)
- supersedes_evidence_id (nullable)

## Profile contract

Every player/goalie profile includes:
- stable identity, aliases, team history, position history, handedness/catches and their dated sources
- season and career boundaries; no mixing of seasons without labels
- event-linked scoring/concession records and complete source receipts
- archetype and finishing/weakness classifications with evidence links and method versions
- deployment/role observations with effective dates
- charts generated from stored observations, never hand-entered summaries
- per-field state: populated, verified_zero, unavailable, not_collected, not_applicable, conflicting, stale
- field-level source count, last observed time, freshness threshold, and repair status

Goalie-specific:
- goals conceded by shooter handedness, position, archetype, shot/finish mechanism, strength, and location where supported
- EDGE zone records and location-level outcomes, with sample sizes and denominators
- net-entry and opportunity-origin observations only when actually sourced
- goalie-in-net confirmation and empty-net exclusions

Skater-specific:
- credited-goal event timeline and scorer identity
- handedness, position, archetype evidence, finishing actions, shot types, and location/zone evidence
- strength-situation and deployment splits with sample sizes
- assists and setup/finisher relationships when supported

## Data quality gates (platform QA, not Blender gates)

- identity uniqueness and alias collision checks
- official final score reconciles with credited goal events
- goal event has stable game/event ID and scorer identity
- goalie-in-net and empty-net status are explicit
- aggregates reconcile to event-level data when the source supports reconciliation
- source freshness is evaluated independently for every field
- duplicate events are detected across feeds without deleting source receipts
- conflicting sources are preserved and flagged, not silently resolved
- every displayed chart exposes its source, date range, denominator/sample size, and unavailable-state behavior
- rebuild from immutable inputs produces the same canonical output for the same code/schema versions

## Operating model

1. Ingest and archive raw source payloads.
2. Normalize identities and event keys.
3. Validate and reconcile source records.
4. Append canonical evidence.
5. Recompute affected profiles and relationships only.
6. Run field-level coverage and freshness audits.
7. Publish a versioned snapshot and internal API.
8. Render cards and charts from that snapshot.
9. Let Blender consume the stable API without conducting duplicate research.

## Implementation sequence

**Phase 0 — Inventory and contract:** map all existing files, scripts, workflows, data owners, identifiers, and overlaps. Do not rebuild useful existing datasets.

**Phase 1 — Identity and evidence foundation:** canonical entity IDs, immutable source receipts, normalized event store, schema versions, and provenance.

**Phase 2 — Complete profile compiler:** join permanent profiles, MoneyPuck, NHL EDGE, official play-by-play, scouting snapshots, and dated annotations by stable IDs. Preserve all source rows and event-level links.

**Phase 3 — Coverage and reconciliation:** per-field audit for every active player and goalie, missing-data queue, conflict handling, freshness, and automated regression checks.

**Phase 4 — Intelligence and relationship graph:** evidence-backed scorer archetypes, goalie vulnerabilities, scoring mechanisms, and event-linked matchup relationships.

**Phase 5 — Internal APIs and UI:** versioned contracts, searchable cards, timelines, charts, coverage dashboards, and source inspection.

**Phase 6 — Operations and resilience:** scheduled ingestion, incremental refresh, retries, dead-letter queue, monitoring, backups, reproducible rebuilds, and deployment health.

## Definition of done

The platform is not complete because it has many cards or a successful deployment. It is complete only when:
- every in-scope entity is accounted for;
- every required field has an explicit state and provenance;
- all supported source feeds have ingestion and health monitoring;
- event and aggregate reconciliation passes or has a documented source limitation;
- conflicts and missing evidence are visible and actionable;
- every profile can be reproduced from archived inputs;
- Blender can retrieve the required information from the internal API without re-researching it;
- data-platform changes pass tests without changing Blender selection logic.

## Explicit non-goals

- No fabricated values to reach 100% filled cells.
- No silent source substitution.
- No untraceable black-box scores.
- No gate changes, weights, vetoes, or player selections in this platform layer.
- No claim that all possible hockey data exists in public sources. The platform records source coverage and limitations honestly.
