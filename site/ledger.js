"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const state = { data: null, index: null, visible: 8, selected: null };
  const categories = window.LedgerCategories;
  const number = (value, digits = 2) => {
    if (value === null || value === undefined || value === "") return "—";
    const n = Number(value);
    if (!Number.isFinite(n)) return String(value);
    return Number.isInteger(n) ? String(n) : n.toFixed(digits);
  };
  const pct = (value) => value === null || value === undefined ? "—" : (Number(value) * 100).toFixed(1) + "%";
  const el = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  };
  const append = (parent, child) => { if (child) parent.append(child); return child; };
  const section = (title, className = "panel") => {
    const box = el("section", className);
    append(box, el("h3", "", title));
    return box;
  };
  function stat(label, value, note) {
    const box = el("div", "stat");
    append(box, el("span", "stat-label", label));
    append(box, el("strong", "stat-value", value));
    if (note) append(box, el("small", "stat-note", note));
    return box;
  }
  function sourceLink(parent, url, label) {
    if (typeof url !== "string" || !/^https?:\/\//i.test(url)) return;
    const a = el("a", "source-link", label || new URL(url).hostname);
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    append(parent, a);
  }
  function singleChart(title, rows, formatter = number) {
    const box = section(title, "panel chart-panel");
    const usable = (rows || []).filter((r) => Number.isFinite(Number(r.value)));
    if (!usable.length) {
      append(box, el("p", "empty", "No saved observations in this profile."));
      return box;
    }
    const max = Math.max(1, ...usable.map((r) => Math.abs(Number(r.value))));
    for (const item of usable) {
      const line = el("div", "chart-row");
      const head = el("div", "chart-head");
      append(head, el("span", "chart-label", item.label));
      append(head, el("strong", "chart-value", formatter(item.value)));
      append(line, head);
      const track = el("div", "bar-track");
      const fill = el("div", "bar-fill");
      fill.style.width = Math.max(0, Math.min(100, Math.abs(Number(item.value)) / max * 100)) + "%";
      append(track, fill);
      append(line, track);
      if (item.detail) append(line, el("small", "chart-detail", item.detail));
      append(box, line);
    }
    return box;
  }
  function pairedChart(title, rows) {
    const box = section(title, "panel chart-panel");
    const usable = (rows || []).filter((r) => Number.isFinite(Number(r.actual)) || Number.isFinite(Number(r.expected)));
    if (!usable.length) {
      append(box, el("p", "empty", "No saved observations in this profile."));
      return box;
    }
    const max = Math.max(1, ...usable.flatMap((r) => [Number(r.actual) || 0, Number(r.expected) || 0]));
    for (const item of usable) {
      const line = el("div", "paired-row");
      append(line, el("div", "chart-label", item.label));
      for (const key of ["actual", "expected"]) {
        const wrap = el("div", "paired-line");
        append(wrap, el("span", "paired-key", key === "actual" ? "Goals" : "xGoals"));
        const track = el("div", "bar-track");
        const fill = el("div", "bar-fill " + key);
        const val = Math.max(0, Number(item[key]) || 0);
        fill.style.width = Math.min(100, val / max * 100) + "%";
        append(track, fill);
        append(wrap, track);
        append(wrap, el("span", "paired-value", number(item[key])));
        append(line, wrap);
      }
      append(box, line);
    }
    const legend = el("div", "legend");
    append(legend, el("span", "legend-goals", "Goals"));
    append(legend, el("span", "legend-xgoals", "Expected goals"));
    append(box, legend);
    return box;
  }
  function keyValueGrid(parent, entries) {
    const grid = el("div", "key-grid");
    for (const [key, value] of entries) {
      if (value === undefined || value === null || value === "") continue;
      const item = el("div", "key-item");
      append(item, el("span", "key-label", key.replaceAll("_", " ")));
      append(item, el("strong", "key-value", typeof value === "object" ? JSON.stringify(value) : value));
      append(grid, item);
    }
    append(parent, grid);
    return grid;
  }
  function eventDetails(title, rows, kind) {
    const details = el("details", "data-details");
    append(details, el("summary", "", title + " · " + (rows || []).length));
    if (!rows || !rows.length) {
      append(details, el("p", "empty", "No event rows are saved for this player."));
      return details;
    }
    for (const row of rows) {
      const item = el("article", "event-item");
      const date = row.date || row.gameDate || "Date not recorded";
      append(item, el("strong", "event-date", date + " · Game " + (row.gameId || row.game_id || "—") + " · Event " + (row.eventId || row.event_id || "—")));
      const fields = kind === "goalie"
        ? ["shooterId", "shooterArchetype", "shooterHandedness", "shooterPosition", "edgeArea", "goalieTarget", "finishingAction", "opportunityOrigin", "delivery", "officialShotType"]
        : ["goalieId", "shooterArchetype", "shooterHandedness", "shooterPosition", "edgeArea", "goalieTarget", "finishingAction", "opportunityOrigin", "delivery", "officialShotType"];
      fields.push("strength", "period", "timeInPeriod", "situationCode", "shot_origin_xy", "emptyNet");
      const disputed = new Set([...(row.field_conflicts || []),
        ...(row.field_reviews || []).filter((r) => r.resolved === false)].map((r) => r.field));
      keyValueGrid(item, fields.filter((key) => row[key] !== undefined)
        .map((key) => [key, disputed.has(key) && row[key] != null
          ? "Disputed · previous value: " + row[key] : row[key]]));
      const source = row.categorySource || row.source || row.official_source || row.annotation_source;
      if (source) sourceLink(item, source, "Open event source");
      if (row.official_source && row.official_source !== source) sourceLink(item, row.official_source, "Official game record");
      for (const [key, label] of [["shooterArchetypeSource","Archetype source"], ["edgeAreaSource","Release-zone source"],
                                  ["ledgerFinishSource","Finishing-action source"], ["ledgerTargetSource","Net-entry source"]]) {
        if (row[key] && row[key] !== source) sourceLink(item, row[key], label);
      }
      const mp = row.moneyPuckGoalEvidence;
      if (mp) {
        keyValueGrid(item, [
          ["MoneyPuck recorded shot type", mp.recordedShotType],
          ["MoneyPuck release x/y (feet; not net entry)", mp.releaseXYFeet],
          ["MoneyPuck rebound", mp.rebound == null ? null : mp.rebound ? "Yes" : "No"],
          ["MoneyPuck rush", mp.rush == null ? null : mp.rush ? "Yes" : "No"],
          ["MoneyPuck archetype evidence", mp.archetypeBasis],
        ]);
        sourceLink(item, mp.source, "Goal-event data: MoneyPuck.com");
      }
      if (row.clip) sourceLink(item, row.clip, "NHL goal clip");
      if (row.trackingReplay) sourceLink(item, row.trackingReplay, "NHL tracking replay data");
      if (row.ledgerRejectedClip && row.ledgerRejectedClip.source) {
        sourceLink(item, row.ledgerRejectedClip.source, "Rejected prior clip · wrong event");
        if (row.ledgerRejectedClip.reason) append(item, el("p", "empty", row.ledgerRejectedClip.reason));
      }
      if (row.ledgerRejectedFinishSource && row.ledgerRejectedFinishSource.source) {
        sourceLink(item, row.ledgerRejectedFinishSource.source, "Rejected prior finishing-action source");
      }
      if (row.ledgerFinishSourceExcerpt) {
        append(item, el("p", "empty", "Verified recap excerpt: " + row.ledgerFinishSourceExcerpt));
      }
      for (const review of (row.field_reviews || [])) {
        const state = review.resolved ? "RESOLVED" : "OPEN CONFLICT";
        const scope = (review.scope || "frozen").toUpperCase();
        const register = review.register_id ? " · " + review.register_id : "";
        append(item, el("strong", "event-date", state + " · " + scope + register + " · " + review.field + " · " + review.status.replace(/_/g, " ")));
        if (review.note) append(item, el("p", "empty", review.note));
        if (review.review && Object.keys(review.review).length) {
          keyValueGrid(item, Object.entries(review.review).map(([key, value]) => [key, value]));
        }
        for (const [claim, urls] of Object.entries(review.source_variants || {})) {
          for (const sourceUrl of (urls || [])) {
            sourceLink(item, sourceUrl, review.field + " claim: " + claim);
          }
        }
      }
      append(details, item);
    }
    return details;
  }
  function actualGameUsage(rows) {
    const details = el("details", "data-details");
    append(details, el("summary", "", "Official completed-game usage · " + rows.length));
    append(details, el("p", "empty", "Actual NHL boxscore observations; time on ice and shifts do not establish a projected line, power-play unit or finishing role."));
    for (const row of rows) {
      const item = el("article", "event-item");
      append(item, el("strong", "event-date", row.date + " · " + row.team + " · Game " + row.game_id));
      const fields = [["Time on ice", row.time_on_ice], ["Shifts", row.shifts]];
      if (typeof row.starter === "boolean") fields.push(["Actual starter", row.starter ? "Yes" : "No"]);
      keyValueGrid(item, fields.filter(pair => pair[1] != null));
      if (row.source) sourceLink(item, row.source, "Official NHL boxscore");
      append(details, item);
    }
    return details;
  }
  function officialRosterHistory(rows) {
    const details = el("details", "data-details");
    append(details, el("summary", "", "Official season team and position history · " + rows.length));
    append(details, el("p", "empty", "Dated official NHL game roster listings, not proof of ice time, continuous tenure or a complete career history."));
    for (const row of rows) {
      const item = el("article", "event-item");
      append(item, el("strong", "event-date", row.team + " · " + row.position + " · " + row.first_observed_date + " – " + row.last_observed_date));
      keyValueGrid(item, [["Official roster listings", row.roster_listings]]);
      if (row.first_source) sourceLink(item, row.first_source, "First observed roster");
      if (row.source) sourceLink(item, row.source, "Latest observed roster");
      append(details, item);
    }
    return details;
  }
  function contextDetails(title, rows, kind) {
    const details = el("details", "data-details");
    append(details, el("summary", "", title + " · " + (rows || []).length));
    if (!rows || !rows.length) {
      append(details, el("p", "empty", "No dated observations are saved for this player."));
      return details;
    }
    const fields = {
      lineup: ["team", "projected_units", "projected_unit", "goalie", "availability", "mode", "confirmed", "shoots"],
      deployment: ["team", "unit", "role", "role_projection_method", "role_evidence_goal", "not_current_role_confirmation", "mode", "confirmed"],
      goalie_start: ["team", "opponent", "home_away", "goalie_status", "mode", "confirmed", "game_mode", "game_confirmed", "start_utc"]
    }[kind] || [];
    for (const row of rows) {
      const item = el("article", "event-item");
      const date = row.date || row.snapshot_date || "Date not recorded";
      const game = row.game_id || "—";
      let status = row.confirmed ? "CONFIRMED" : (row.mode || "UNVERIFIED").toUpperCase();
      if (kind === "deployment" && row.not_current_role_confirmation) {
        status = "PROJECTED ROLE · NOT CURRENT ROLE CONFIRMATION";
      } else if (kind === "goalie_start" && row.goalie_status) {
        status = row.goalie_status + (row.confirmed ? "" : " · NOT CONFIRMED");
      } else if (row.mode === "projected" && row.confirmed !== true) {
        status = "PROJECTED · NOT CONFIRMED";
      }
      append(item, el("strong", "event-date", date + " · Game " + game + " · " + status));
      keyValueGrid(item, fields.filter((key) => row[key] !== undefined).map((key) => [key, row[key]]));
      for (const [key, label] of [
        ["source", "Roster/deployment source"],
        ["unit_source", "Line-unit source"],
        ["identity_source", "Official roster identity"],
        ["lineup_source", "Goalie/lineup source"],
        ["role_evidence_source", "Historical role evidence"]
      ]) {
        if (row[key]) sourceLink(item, row[key], label);
      }
      const unitSources = row.unit_source_by_unit || {};
      for (const [unit, url] of Object.entries(unitSources)) {
        if (url) sourceLink(item, url, unit + " source");
      }
      if (kind === "deployment" && row.not_current_role_confirmation) {
        append(item, el("p", "empty", "Historical credited-goal evidence joined to a projected line unit. This is not confirmation of the player's current role."));
      }
      if (kind === "lineup" && row.mode === "projected" && row.confirmed !== true) {
        append(item, el("p", "empty", "Projected roster/line assignment only; verify the dated status before treating it as confirmed."));
      }
      append(details, item);
    }
    return details;
  }
  function edgeRecoveryDetails(status) {
    const details = el("details", "data-details");
    append(details, el("summary", "", "NHL EDGE collection status · " + (status.status || "NOT RECORDED").replaceAll("_", " ")));
    if (status.source) sourceLink(details, status.source, "NHL EDGE profile endpoint");
    if (status.verification_source) sourceLink(details, status.verification_source, "Official NHL sample verification");
    if (status.reason) append(details, el("p", "empty", status.reason));
    if (status.status === "UNAVAILABLE_PENDING_VERIFICATION") {
      append(details, el("p", "empty", "No goal-origin zones have been inferred. This player remains unresolved until the official EDGE profile is available or an official no-tracking status is verified."));
    } else if (status.status === "NO_CURRENT_SEASON_TRACKING_DATA") {
      append(details, el("p", "empty", "No current-season NHL EDGE zone profile applies; no prior-season or AHL data has been substituted."));
    }
    return details;
  }
  function moneyPuckRows(profile, situation) {
    const situations = (profile.moneypuck || {}).situations || {};
    const rows = [];
    for (const [sit, teams] of Object.entries(situations)) {
      if (situation !== "all" && sit !== situation) continue;
      for (const [team, m] of Object.entries(teams || {})) {
        rows.push({ label: team + " · " + sit, actual: m.goals, expected: m.xgoals,
          detail: "Games " + number(m.games) + " · rebounds " + number(m.rebounds) + " · rebound goals " + number(m.rebound_goals) });
      }
    }
    return rows;
  }
  function dangerRows(danger) {
    return ["low", "medium", "high"].map((band) => ({
      label: band + " danger",
      actual: danger && danger[band] ? (danger[band].actual_goals ?? danger[band].goals ?? 0) : null,
      expected: danger && danger[band] ? (danger[band].expected_goals ?? danger[band].xgoals) : null
    }));
  }
  function documentedRows(kind, profile, dimension) {
    const rows = state.index[kind].byId.get(String(profile.player_id))?.[dimension];
    return Array.from(rows?.values() || [], row => ({label: row.label, value: row.events.size}))
      .sort((a, b) => b.value - a.value || a.label.localeCompare(b.label));
  }
  function sourcePanel(profile) {
    const box = section("Profile sources", "panel sources-panel");
    const permanentSources = (profile.permanent || {}).profile_sources || {};
    for (const [name, value] of Object.entries(permanentSources)) {
      const row = el("div", "source-row");
      append(row, el("span", "source-label", name.replaceAll("_", " ")));
      if (typeof value === "string" && /^https?:\/\//i.test(value)) sourceLink(row, value, value);
      else append(row, el("span", "source-value", value));
      append(box, row);
    }
    const moneySource = (profile.moneypuck || {}).source;
    if (moneySource) sourceLink(box, moneySource, "MoneyPuck source");
    const scouting = profile.scouting || {};
    const edge = scouting.edge || {};
    if (edge.source) sourceLink(box, edge.source, "NHL EDGE player profile");
    const goalieEdge = (profile.permanent || {}).latest_goalie_edge_zone_profile;
    if (goalieEdge && goalieEdge.source) sourceLink(box, goalieEdge.source, "NHL EDGE goalie profile");
    const annotationRows = profile.scorer_archetype_annotations || [];
    for (const row of annotationRows) if (row.source) sourceLink(box, row.source, "Scorer annotation · " + (row.date || "dated"));
    if (box.children.length === 1) append(box, el("p", "empty", "No source links were saved on this card."));
    return box;
  }
  function rawDataDetails(profile) {
    const details = el("details", "data-details");
    append(details, el("summary", "", "Full player card data · JSON"));
    const pre = el("pre", "raw-json", JSON.stringify({
      player_id: profile.player_id, name: profile.name, team: profile.team, teams: profile.teams,
      position: profile.position, permanent: profile.permanent, moneypuck: profile.moneypuck,
      scouting: profile.scouting, scorer_archetype_annotations: profile.scorer_archetype_annotations,
      scorer_annotations_against: profile.scorer_annotations_against, official_handedness: profile.official_handedness,
      official_goal_events: profile.official_goal_events, official_event_summary: profile.official_event_summary,
      joined_goal_events: profile.joined_goal_events, lineup_observations: profile.lineup_observations,
      deployment_observations: profile.deployment_observations, goalie_start_observations: profile.goalie_start_observations,
      official_roster_history: profile.official_roster_history,
      official_game_usage: profile.official_game_usage,
      field_coverage: profile.field_coverage
    }, null, 2));
    append(details, pre);
    return details;
  }
  function rawMoneyRows(profile, kind) {
    const rows = (profile.moneypuck || {}).source_rows || [];
    if (!rows.length) return null;
    const columns = (((state.data || {}).source_inventory || {}).moneypuck_columns || {})[kind] || Object.keys(rows[0]);
    const details = el("details", "data-details");
    append(details, el("summary", "", "Complete MoneyPuck CSV rows · " + rows.length));
    const wrap = el("div", "table-wrap");
    const table = el("table", "source-table");
    const head = el("tr");
    for (const column of columns) append(head, el("th", "", column));
    const thead = el("thead"); append(thead, head); append(table, thead);
    const tbody = el("tbody");
    for (const row of rows) {
      const tr = el("tr");
      for (const column of columns) append(tr, el("td", "", row[column] ?? "—"));
      append(tbody, tr);
    }
    append(table, tbody); append(wrap, table); append(details, wrap);
    return details;
  }
  function displayName(profile) {
    const permanent = profile.permanent || {};
    const money = profile.moneypuck || {};
    const scouting = profile.scouting || {};
    return profile.name || permanent.name || money.name || scouting.name || ("Name not present in source · " + profile.player_id);
  }
  function loadDimensions() {
    const kind = $("kind").value;
    $("dimension").replaceChildren();
    for (const [value, title] of Object.entries(categories.dimensions[kind])) {
      const option = el("option", "", title);
      option.value = value;
      append($("dimension"), option);
    }
    loadCategories();
  }
  function loadCategories() {
    if (!state.index) return;
    const kind = $("kind").value;
    const dimension = $("dimension").value;
    const data = state.index[kind];
    const counts = data.categoryCounts[dimension];
    const grouped = [...counts].filter(([key]) => key !== "__none__");
    grouped.sort(([a], [b]) => categories.label(a).localeCompare(categories.label(b)));
    const blank = counts.get("__none__") || 0;
    const make = (key, label) => { const o = el("option", "", label); o.value = key; return o; };
    $("category").replaceChildren(
      make("", "All " + data.byId.size + " player cards"),
      ...grouped.map(([key, count]) => make(key, categories.label(key) + " (" + count + ")"))
    );
    if (blank) append($("category"), make("__none__", "No documented category (" + blank + ")"));
    $("category-note").textContent = "Current regular season · " + (data.byId.size - blank) + " of " + data.byId.size +
      " cards with entries in this view. " + categories.notes[dimension];
  }
  function evidenceText(record) {
    if (record.events) return record.events.size + " " + (record.events.size === 1 ? "credited goal" : "credited goals");
    return pct(record.save) + " saves · " + record.goals + " GA / " + record.shots + " shots · " + pct(record.percentile) + " league percentile";
  }
  function categoryEvidence(profile, kind) {
    const index = state.index[kind].byId.get(String(profile.player_id));
    const root = section("Current-season category evidence", "panel category-evidence");
    for (const [dim, title] of Object.entries(categories.dimensions[kind])) {
      const group = el("div", "evidence-group");
      append(group, el("h4", "", title));
      const records = [...(index[dim] || new Map()).values()].sort((a,b) => a.label.localeCompare(b.label));
      if (!records.length) {
        const n = (profile.official_goal_events || []).length;
        const message = dim === "zone" ? "No recorded below-median zone in the current EDGE sample."
          : n ? number(n) + " season " + (kind === "goalies" ? "concessions" : "goals") + " on record; this detail is not documented."
          : (kind === "goalies" ? "No season concessions on record for this goalie." : "No season goals on record for this skater.");
        append(group, el("p", "empty", message));
      }
      for (const record of records) {
        if (record.events) {
          const details = el("details", "data-details");
          append(details, el("summary", "", record.label + " · " + evidenceText(record)));
          details.addEventListener("toggle", () => {
            if (details.open && details.childElementCount === 1) {
              const rows = [...record.events.values()].sort((a, b) => String(b.date).localeCompare(String(a.date)));
              const list = eventDetails("Receipts", rows, kind === "goalies" ? "goalie" : "skater");
              list.open = true;
              append(details, list);
            }
          });
          append(group, details);
        } else {
          append(group, el("p", "", record.label + " · " + evidenceText(record)));
          sourceLink(group, record.source, "NHL EDGE zone data" + (record.asOf ? " · " + String(record.asOf).slice(0, 10) : ""));
        }
      }
      append(root, group);
    }
    return root;
  }
  function renderDirectory(players, kind, dimension, category) {
    const root = $("directory-list");
    root.replaceChildren();
    $("directory-count").textContent = players.length + " named player profiles in this selection. Select a name to open its full card.";
    for (const profile of players) {
      const button = el("button", "directory-item");
      button.type = "button";
      const name = el("strong", "directory-name", displayName(profile));
      const meta = el("span", "directory-meta", [profile.team || (profile.teams || []).join("/"), profile.position, "ID " + profile.player_id].filter(Boolean).join(" · "));
      append(button, name); append(button, meta);
      const match = state.index[kind].byId.get(String(profile.player_id))[dimension].get(category);
      if (match) append(button, el("span", "directory-receipt", evidenceText(match)));
      button.addEventListener("click", () => {
        state.selected = String(profile.player_id);
        render();
        const card = document.getElementById("player-" + profile.player_id);
        if (card) { card.tabIndex = -1; card.focus({preventScroll:true}); card.scrollIntoView({behavior:"smooth", block:"start"}); }
      });
      append(root, button);
    }
  }
  function renderCard(profile, kind, situation) {
    const goalie = kind === "goalies";
    const permanent = profile.permanent || {};
    const scouting = profile.scouting || {};
    const card = el("article", "player-card");
    card.id = "player-" + profile.player_id;
    const head = el("div", "player-head");
    const titleWrap = el("div", "player-title");
    append(titleWrap, el("h2", "", displayName(profile)));
    append(titleWrap, el("p", "player-subtitle", (profile.teams || [profile.team].filter(Boolean)).join(" / ") + " · " + (profile.position || "Position not recorded") + " · ID " + profile.player_id));
    append(head, titleWrap);
    const chips = el("div", "chips");
    append(chips, el("span", "chip", goalie ? "GOALIE PROFILE" : "SKATER PROFILE"));
    const hand = (profile.official_handedness || {}).hand || permanent.shooting_hand || ((scouting.hands || []).map((x) => x.hand).filter(Boolean).filter((v, i, a) => a.indexOf(v) === i).join(" / "));
    if (hand) append(chips, el("span", "chip", "Shoots " + hand));
    if (permanent.position_group) append(chips, el("span", "chip", permanent.position_group));
    append(head, chips);
    append(card, head);

    const summary = el("div", "stat-grid");
    if (goalie) {
      append(summary, stat("Primary danger band", permanent.primary_danger_band_vulnerability || "Not classified"));
      append(summary, stat("Verified hand/position concessions", number(permanent.hand_position_concession_event_count || 0)));
      append(summary, stat("EDGE zone snapshots", number((permanent.goalie_edge_zone_profiles || []).length)));
      append(summary, stat("Saved event concessions", number((scouting.concessions || []).length)));
    } else {
      append(summary, stat("Statistical danger profile", (permanent.derived_scoring_archetype || {}).statistical_archetype || "Not classified"));
      append(summary, stat("Documented archetypes", number(documentedRows(kind, profile, "archetype").length)));
      append(summary, stat("Credited goal events", number((profile.official_goal_events || []).length)));
      append(summary, stat("Rebound goals", number(permanent.rebound_goal_count || 0)));
    }
    append(card, summary);
    append(card, categoryEvidence(profile, kind));

    const chartGrid = el("div", "chart-grid");
    const danger = goalie ? permanent.scoring_danger_concessions : permanent.scoring_danger_profile;
    append(chartGrid, pairedChart(goalie ? "MoneyPuck danger-band concessions · goals vs xGoals" : "MoneyPuck danger-band scoring · goals vs xGoals", dangerRows(danger || {})));
    append(chartGrid, pairedChart("MoneyPuck strength-situation scoring · goals vs xGoals", moneyPuckRows(profile, situation)));
    if (goalie) {
      const edgeProfile = permanent.latest_goalie_edge_zone_profile ||
        ((permanent.goalie_edge_zone_profiles || []).slice(-1)[0] || {});
      const zones = edgeProfile.zones || (scouting.edge || {}).areas || {};
      const edgeRows = Object.entries(zones).map(([name, row]) => ({ label: name.replaceAll("_", " "), value: row.goals ?? row.goalsAgainst ?? 0,
        detail: "Shots " + number(row.shots ?? row.shotsAgainst) + " · saves " + number(row.saves) + " · save% " + pct(row.save_pct ?? row.savePctg) }));
      append(chartGrid, singleChart("NHL EDGE goals conceded by exact area", edgeRows));
      const saveRows = Object.entries(zones).map(([name, row]) => ({ label: name.replaceAll("_", " "), value: row.save_pct ?? row.savePctg,
        detail: "Goals against " + number(row.goals ?? row.goalsAgainst) + " · league percentile " + number(row.league_percentile ?? row.leaguePercentile) }));
      append(chartGrid, singleChart("NHL EDGE save percentage by area", saveRows, pct));
      const hands = (profile.official_event_summary || {}).hand_position || permanent.verified_concessions_by_shooter_hand_position || {};
      const handRows = (profile.official_goal_events || []).length ?
        ["L-shot defense", "R-shot defense", "L-shot forward", "R-shot forward"]
          .concat(hands.Unclassified ? ["Unclassified"] : []).map(label => ({ label, value: hands[label] ?? 0 })) : [];
      append(chartGrid, singleChart("Verified concessions by shooter hand / position", handRows));
      const entries = documentedRows(kind, profile, "target");
      append(chartGrid, singleChart("Observed net-entry concession targets", entries));
    } else {
      const archetypes = documentedRows(kind, profile, "archetype");
      append(chartGrid, singleChart("Documented scorer archetype observations", archetypes));
      append(chartGrid, singleChart("Observed finishing actions", documentedRows(kind, profile, "route")));
      const shotTypes = (profile.official_event_summary || {}).shot_types || permanent.observed_shot_types || {};
      append(chartGrid, singleChart("Official season goal shot types",
        Object.entries(shotTypes).map(([label, value]) => ({ label: label.replaceAll("_", " "), value }))));
      const skaterEdge = (scouting.edge || {}).areas || {};
      append(chartGrid, singleChart("NHL EDGE credited goal origins",
        Object.entries(skaterEdge).map(([label, row]) => ({ label: label.replaceAll("_", " "), value: row.goals,
          detail: "Shots on goal " + number(row.sog) }))));
    }
    append(card, chartGrid);
    if (!goalie && profile.edge_recovery_status) append(card, edgeRecoveryDetails(profile.edge_recovery_status));

    const events = goalie
      ? (permanent.hand_position_concession_events || []).concat(scouting.concessions || [])
      : (permanent.goal_events || []).concat(scouting.goals || []);
    const uniqueEvents = [];
    const seen = new Set();
    for (const row of events) {
      const key = [row.gameId || row.game_id, row.eventId || row.event_id, row.shooterId || row.shooter_id, row.goalieId || row.goalie_id].join(":");
      if (!seen.has(key)) { seen.add(key); uniqueEvents.push(row); }
    }
    append(card, eventDetails(goalie ? "Official season goalie concessions" : "Official season credited goals",
      profile.official_goal_events || [], goalie ? "goalie" : "skater"));
    append(card, eventDetails(goalie ? "Verified goalie concession events" : "Verified credited-goal / scorer evidence", uniqueEvents, goalie ? "goalie" : "skater"));

    const joined = (profile.joined_goal_events || []).filter(row => row.ledgerTargetSource || row.ledgerFinishSource || row.shooterArchetypeSource || row.edgeAreaSource);
    if (joined.length) {
      append(card, eventDetails("Dated finishing, archetype and release-zone evidence", joined, goalie ? "goalie" : "skater"));
    }
    if (!goalie && (profile.scorer_archetype_annotations || []).length) {
      append(card, eventDetails("New dated scorer-archetype annotations", profile.scorer_archetype_annotations, "skater"));
    }
    if (!goalie && (profile.lineup_observations || []).length) {
      append(card, contextDetails("Dated roster and projected line assignments", profile.lineup_observations, "lineup"));
    }
    if (!goalie && (profile.deployment_observations || []).length) {
      append(card, contextDetails("Dated projected deployment and role evidence", profile.deployment_observations, "deployment"));
    }
    if (goalie && (profile.goalie_start_observations || []).length) {
      append(card, contextDetails("Dated goalie start observations", profile.goalie_start_observations, "goalie_start"));
    }
    if ((profile.official_roster_history || []).length) append(card, officialRosterHistory(profile.official_roster_history));
    if ((profile.official_game_usage || []).length) append(card, actualGameUsage(profile.official_game_usage));
    append(card, sourcePanel(profile));
    const moneyRows = rawMoneyRows(profile, kind);
    if (moneyRows) append(card, moneyRows);
    append(card, rawDataDetails(profile));
    return card;
  }
  function renderCoverage() {
    const root = $("coverage");
    root.replaceChildren();
    const c = state.data.coverage || {};
    const counts = state.data.counts || {};
    const items = [
      ["Goalie cards", counts.goalies || c.goalie_profiles || 0],
      ["Skater cards", counts.skaters || c.skater_profiles || 0],
      ["Official season goals", (state.data.official_season_coverage || {}).credited_goals ?? c.verified_goal_event_records ?? 0],
      ["Final games reconciled", (state.data.official_season_coverage || {}).final_games_reconciled ?? "Not loaded"],
      ...(state.data.season_recap_coverage ? [["Official recaps reviewed", state.data.season_recap_coverage.games_reviewed]] : []),
      ...(state.data.goal_clip_coverage ? [["Official goal clip descriptions reviewed", state.data.goal_clip_coverage.descriptions_reviewed]] : []),
      ["Goalies with EDGE zones", counts.goalies_with_edge_profiles ?? c.goalies_with_saved_edge_zone_profiles ?? 0],
      ["Skaters with handedness", counts.skaters_with_handedness ?? c.skaters_with_direct_handedness_evidence ?? 0],
      ["Skaters with NHL EDGE profiles", counts.skaters_with_edge_profiles || 0],
      ["Skaters with EDGE lookup unresolved", counts.skaters_with_unavailable_edge_profiles || 0],
      ["Skaters with sourced archetype", counts.skaters - (state.index.skaters.categoryCounts.archetype.get("__none__") || 0)],
      ["Goalies with sourced net entry", counts.goalies - (state.index.goalies.categoryCounts.target.get("__none__") || 0)],
      ["Skaters with dated lineup snapshots", counts.skaters_with_dated_lineup || 0],
      ["Skaters with dated deployment snapshots", counts.skaters_with_dated_deployment || 0],
      ["Goalies with dated start snapshots", counts.goalies_with_dated_starts || 0],
      ...(state.data.field_review_summary ? [
        ["Frozen field reviews", (state.data.field_review_summary.by_scope.frozen || {}).total || 0],
        ["Live field reviews", (state.data.field_review_summary.by_scope.live || {}).total || 0],
        ["Open field conflicts", state.data.field_review_summary.open],
        ["Resolved field reviews", state.data.field_review_summary.resolved]
      ] : [])
    ];
    for (const [label, value] of items) append(root, stat(label, number(value)));
  }
  function render() {
    if (!state.data) return;
    const kind = $("kind").value;
    const query = $("query").value.trim().toLowerCase();
    const situation = $("situation").value;
    const source = state.data[kind] || {};
    const dimension = $("dimension").value;
    const category = $("category").value;
    const players = Object.values(source).filter((p) => {
      const haystack = [displayName(p), p.player_id, p.team, ...(p.teams || [])].join(" ").toLowerCase();
      const records = state.index[kind].byId.get(String(p.player_id))[dimension];
      const matches = category === "__none__" ? !records.size : !category || records.has(category);
      return matches && (!query || haystack.includes(query));
    }).sort((a, b) => (a.name || "").localeCompare(b.name || ""));
    const shown = state.selected ? players.filter(p => String(p.player_id) === state.selected) : players.slice(0, state.visible);
    renderDirectory(players, kind, dimension, category);
    $("count").textContent = "Showing " + shown.length + " of " + players.length + " " + kind + " profiles. Search by name, team, or NHL player ID.";
    const results = $("results");
    results.replaceChildren();
    if (!players.length) append(results, el("p", "empty", "No matching player card. Try a player name, team, or player ID."));
    for (const profile of shown) {
      try { append(results, renderCard(profile, kind, situation)); }
      catch (error) {
        const fallback = el("article", "player-card");
        append(fallback, el("h2", "", displayName(profile)));
        append(fallback, el("p", "empty", "Some chart details failed to render. The named player record remains available."));
        append(fallback, el("p", "player-subtitle", "NHL ID " + profile.player_id));
        append(results, fallback);
      }
    }
    if (state.selected || players.length > shown.length) {
      const more = el("button", "show-more", state.selected ? "Back to all matching cards" : "Show next " + Math.min(8, players.length - shown.length) + " player cards");
      more.type = "button";
      more.addEventListener("click", () => { if (state.selected) state.selected = null; else state.visible += 8; render(); });
      append(results, more);
    }
  }
  function start() {
    $("meta").textContent = "Loading the unified permanent player ledger…";
    fetch("./data/player-ledger.json?v=20261215-live-field-reviews-v1", { cache: "no-store" })
      .then((response) => { if (!response.ok) throw new Error("HTTP " + response.status); return response.json(); })
      .then((data) => {
        state.index = categories.buildIndex(data);
        state.data = data;
        loadDimensions();
        $("meta").textContent = "Single player-ID lookup · updated " + (data.as_of || data.generated_at || "date unavailable") +
          " · MoneyPuck, permanent profiles, verified event evidence, NHL EDGE, dated roster/deployment receipts, and visible field-review history.";
        renderCoverage();
        render();
      })
      .catch((error) => {
        $("meta").textContent = "Player ledger could not load: " + error.message + ". The source records were not replaced.";
        $("results").replaceChildren();
      });
    for (const id of ["kind", "query", "situation", "dimension", "category"]) {
      $(id).addEventListener(id === "query" ? "input" : "change", () => {
        if (id === "kind") loadDimensions();
        if (id === "dimension") loadCategories();
        state.visible = 8;
        if (id !== "situation") state.selected = null;
        render();
      });
    }
  }
  document.addEventListener("DOMContentLoaded", start);
})();
