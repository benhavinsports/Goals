"use strict";
(function (root, build) {
  const api = build();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.LedgerCategories = api;
})(typeof globalThis === "object" ? globalThis : this, () => {
  const normalize = (value) => String(value || "").trim().toLowerCase().replace(/[\s-]+/g, "_");
  const label = (value) => ({
    l_circle: "Left circle", r_circle: "Right circle", l_point: "Left point", r_point: "Right point",
    left_defense: "Left-shot defense", right_defense: "Right-shot defense",
    left_forward: "Left-shot forward", right_forward: "Right-shot forward",
    five_hole: "Five-hole"
  })[value] || value.replaceAll("_", " ").replace(/^./, c => c.toUpperCase());

  const dimensions = {
    skaters: {
      archetype: "Documented scorer archetype",
      route: "Documented finishing action",
      origin: "Documented release zone",
      target: "Documented net-entry target"
    },
    goalies: {
      zone: "NHL EDGE weakness zones",
      target: "Documented net-entry concessions",
      route: "Documented goals against by finish",
      archetype: "Documented scorer archetypes conceded to",
      hand: "Credited goals against by shooter hand / position"
    }
  };
  const notes = {
    archetype: "Sourced archetype labels, not inferred from a shot, roster position, or line assignment. A player can appear in multiple categories.",
    zone: "NHL EDGE zones below the 50th league percentile, with a recorded shot sample. These are release zones, not net-entry targets. Read the sample alongside the rate.",
    target: "Documented puck entry at the net. Counts show observed goals, not a save rate or a complete distribution.",
    route: "Documented finishing actions, separate from shooter archetype. Counts cover the events with this field documented.",
    origin: "Release zones with a source for the zone. Approximate provider zones and raw rink coordinates are not used here.",
    hand: "Official credited goals against, grouped by the scorer’s shooting hand and position. Counts do not measure shooting exposure."
  };
  const gameKey = (e) => String(e.gameId ?? "") + ":" + String(e.eventId ?? "");
  const sameId = (a, b) => a != null && b != null && String(a) === String(b);
  const handKey = (e) => {
    const position = String(e.shooterPosition || "").toUpperCase();
    const hand = String(e.shooterHandedness || "").toUpperCase();
    if (!["L","R"].includes(hand) || !["D","F","C","LW","RW","L","R"].includes(position)) return "";
    return (hand === "L" ? "left" : "right") + "_" + (position === "D" ? "defense" : "forward");
  };

  function buildIndex(data) {
    const season = data.official_season_coverage?.season || "";
    const seasonPattern = /^\d{8}$/.test(season) ? new RegExp("^" + season.slice(0, 4) + "02\\d{4}$") : null;
    const seasonGame = (e) => !!seasonPattern?.test(String(e.gameId));
    const index = {};
    for (const [kind, dims] of Object.entries(dimensions)) {
      const byId = new Map();
      const categoryCounts = Object.fromEntries(Object.keys(dims).map(key => [key, new Map()]));
      for (const p of Object.values(data[kind] || {})) {
        const goalie = kind === "goalies";
        const profile = Object.fromEntries(Object.keys(dims).map(key => [key, new Map()]));
        const own = goalie ? "goalieId" : "shooterId";
        const matches = (e) => sameId(e[own], p.player_id) && e.eventId != null && seasonGame(e);
        const add = (dim, value, event) => {
          const key = normalize(value);
          if (!key || ["unknown", "unresolved", "not_recorded", "n_a"].includes(key)) return;
          if (!profile[dim].has(key)) profile[dim].set(key, { key, label: label(key), events: new Map() });
          const record = profile[dim].get(key);
          record.events.set(gameKey(event), event);
        };
        const official = new Map((p.official_goal_events || []).filter(matches).map(e => [gameKey(e), e]));
        const annotated = new Map((goalie ? p.scorer_annotations_against : p.scorer_archetype_annotations || [])
          ?.filter(matches).map(e => [gameKey(e), e]) || []);
        for (const e of p.joined_goal_events || []) {
          if (!matches(e)) continue;
          const o = official.get(gameKey(e));
          if (!o || !sameId(o.shooterId, e.shooterId) ||
              ((o.goalieId != null || e.goalieId != null) && !sameId(o.goalieId, e.goalieId))) continue;
          // Open reviews retain the prior value for provenance on the event card.
          // Do not count that disputed dimension as a documented category.
          // Other independently supported dimensions of the same goal stand.
          const blocked = new Set([...(e.field_conflicts || []), ...(o.field_conflicts || []),
            ...(e.field_reviews || []).filter(r => r.resolved === false),
            ...(o.field_reviews || []).filter(r => r.resolved === false)].map(r => r.field));
          const a = annotated.get(gameKey(e));
          const annotationMatch = a && sameId(a.shooterId, e.shooterId) && sameId(a.goalieId, e.goalieId);
          if (!blocked.has("shooterArchetype") && e.shooterArchetypeSource) add("archetype", e.shooterArchetype, {...e, categorySource: e.shooterArchetypeSource});
          if (!blocked.has("shooterArchetype") && annotationMatch && a.source) add("archetype", a.shooterArchetype, {...e, ...a, categorySource: a.source});
          const receipt = e.annotation_source || (e.source !== o.source && e.source);
          if (!blocked.has("finishingAction") && (e.ledgerFinishSource || receipt) && e.finishingAction) add("route", e.finishingAction, {...e, categorySource: e.ledgerFinishSource || receipt});
          if (!blocked.has("goalieTarget") && (e.ledgerTargetSource || receipt) && e.goalieTarget) add("target", e.goalieTarget, {...e, categorySource: e.ledgerTargetSource || receipt});
          if (!goalie && !blocked.has("edgeArea") && e.edgeAreaSource && e.edgeArea) add("origin", e.edgeArea, {...e, categorySource: e.edgeAreaSource});
        }
        if (goalie) {
          for (const e of official.values()) if (!e.emptyNet) add("hand", handKey(e), e);
          const edge = p.scouting?.edge || {};
          const edgeSource = edge.source || "";
          if (season && edgeSource.includes("/" + season + "/")) {
            for (const [entry, zone] of Object.entries(edge.areas || {})) {
              const { leaguePercentile: percentile, shotsAgainst: shots, goalsAgainst: goals, savePctg: save } = zone;
              if (!Number.isFinite(percentile) || percentile >= .5 || !(shots > 0) || !Number.isFinite(save)) continue;
              profile.zone.set(entry, { key: entry, label: label(entry), shots, goals, save, percentile, source: edgeSource, asOf: edge.published_at });
            }
          }
        }
        for (const [dim, records] of Object.entries(profile)) {
          const counts = categoryCounts[dim];
          const keys = records.size ? records.keys() : ["__none__"];
          for (const key of keys) counts.set(key, (counts.get(key) || 0) + 1);
        }
        byId.set(String(p.player_id), profile);
      }
      index[kind] = { byId, categoryCounts };
    }
    return index;
  }

  return { buildIndex, label, dimensions, notes };
});
