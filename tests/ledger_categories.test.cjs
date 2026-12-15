"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const { buildIndex } = require("../site/ledger-categories.js");

const goal = { gameId:"2026020001", eventId:5, goalieId:20, shooterId:10,
  date:"2026-10-01", shooterPosition:"C", shooterHandedness:"L", officialShotType:"wrist",
  source:"https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play" };
const named = { ...goal, annotation_source:"https://www.nhl.com/recap", goalieTarget:"glove_side",
  finishingAction:"deflection", shooterArchetype:"net_front_redirector", shooterArchetypeSource:"https://www.nhl.com/recap" };
const index = (overrides = {}) => buildIndex({
  official_season_coverage:{season:"20262027"}, skaters:{10:{player_id:10, official_goal_events:[goal], joined_goal_events:[named], ...overrides}},
  goalies:{20:{player_id:20, official_goal_events:[goal], joined_goal_events:[named], scouting:{edge:{
    source:"https://api-web.nhle.com/v1/edge/goalie-shot-location-detail/20/20262027/2",
    areas:{low_slot:{leaguePercentile:.2, shotsAgainst:40, goalsAgainst:10, savePctg:.75},
      high_slot:{leaguePercentile:.7, shotsAgainst:30, goalsAgainst:2, savePctg:.93},
      l_point:{leaguePercentile:null, shotsAgainst:5, goalsAgainst:5, savePctg:0}}
  }}}}
});
test("current credible event indexed under exact identity in both cards", () => {
  const d = index();
  const p = d.skaters.byId.get("10");
  assert.deepEqual([...p.archetype.keys()], ["net_front_redirector"]);
  assert.deepEqual([...p.route.keys()], ["deflection"]);
  assert.deepEqual([...p.target.keys()], ["glove_side"]);
  assert.equal(p.route.get("deflection").events.size, 1);
  assert.equal(d.goalies.byId.get("20").hand.get("left_forward").events.size, 1);
  assert.equal(d.goalies.byId.get("20").zone.get("low_slot").shots, 40);
  assert.equal(d.goalies.byId.get("20").zone.size, 1);
});
test("an official shot tag alone never becomes a finishing action, archetype, zone, or net entry", () => {
  const p = index({joined_goal_events:[goal]}).skaters.byId.get("10");
  for (const records of Object.values(p)) assert.equal(records.size, 0);
});
test("stale seasons and conflicting IDs do not create category membership", () => {
  const d = index({joined_goal_events:[{ ...named, gameId:"2025020001" },{ ...named, goalieId:21 },{ ...named, shooterId:11 }]});
  assert.equal(d.skaters.byId.get("10").archetype.size, 0);
  assert.equal(d.skaters.categoryCounts.archetype.get("__none__"), 1);
});
test("duplicate receipts count once; independent, matched event annotation is included", () => {
  const d = index({joined_goal_events:[goal, goal], scorer_archetype_annotations:[{ ...named, source:named.annotation_source }]});
  const p = d.skaters.byId.get("10");
  assert.equal(p.archetype.get("net_front_redirector").events.size, 1);
});

test("open disputes are not documented category evidence on either card", () => {
  const conflict = { field:"goalieTarget", resolved:false };
  const contested = { ...named, field_conflicts:[conflict], field_reviews:[conflict] };
  const d = buildIndex({ official_season_coverage:{season:"20262027"},
    skaters:{10:{player_id:10, official_goal_events:[goal], joined_goal_events:[contested]}},
    goalies:{20:{player_id:20, official_goal_events:[goal], joined_goal_events:[contested]}} });
  for (const [role, id] of [["skaters","10"],["goalies","20"]]) {
    const p = d[role].byId.get(id);
    assert.equal(p.target.size, 0);
    assert.equal(p.route.get("deflection").events.size, 1);
    assert.equal(p.archetype.get("net_front_redirector").events.size, 1);
  }
  assert.equal(d.goalies.byId.get("20").hand.get("left_forward").events.size, 1);
  assert.equal(contested.goalieTarget, "glove_side");
});
test("open archetype reviews also exclude separate historical annotations", () => {
  const conflict = { field:"shooterArchetype", resolved:false };
  const d = index({ official_goal_events:[{...goal, field_reviews:[conflict]}],
    joined_goal_events:[named], scorer_archetype_annotations:[{...named, source:named.annotation_source}] });
  assert.equal(d.skaters.byId.get("10").archetype.size, 0);
  assert.equal(d.skaters.byId.get("10").target.size, 1);
});
test("resolved compatible evidence remains available without reclassifying the event", () => {
  const d = index({joined_goal_events:[{...named, field_reviews:[{field:"goalieTarget",resolved:true}]}]});
  assert.equal(d.skaters.byId.get("10").target.get("glove_side").events.size, 1);
});
