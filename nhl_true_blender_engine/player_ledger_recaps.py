"""Supplement public player cards from official, event-matched season recaps."""
import hashlib
from unrestricted.nhl_recap_evidence import collect_annotations, official_recap, recap_url


# The league publishes special games and some recaps under a different slug.
# These exact alternatives were verified against the official season schedule.
RECAP_ALTERNATIVES = {
    "2026020182": "https://www.nhl.com/news/montreal-canadiens-winnipeg-jets-heritage-classic-game-recap-october-25-2026",
    "2026020309": "https://www.nhl.com/news/topic/nhl-global-series/carolina-hurricanes-seattle-kraken-global-series-game-recap-november-12-2026",
    "2026020321": "https://www.nhl.com/news/seattle-kraken-carolina-hurricanes-global-series-game-recap-november-14-2026",
    "2026020390": "https://www.nhl.com/blues/news/topic/gameday/new-york-islanders-st-louis-blues-game-recap-november-25-2026-x6026",
    "2026020524": "https://www.nhl.com/news/washington-capitals-colorado-avalance-game-recap-december-12-2026",
}

# Verified multi-sentence recap descriptions that the strict scorer-prefix
# extractor cannot safely generalize. Keyed by all four official identities.
RECAP_REVIEWED = {
    # The event-linked NHL clip attributes the deflection to Lund, not to
    # the point shooter. Preserve the official tip-in and the separate release zone.
    ("2026020575", "716", "8483481", "8482447"): {
        "date": "2026-12-19", "period": 2, "timeInPeriod": "19:03",
        "officialShotType": "tip-in", "emptyNet": False,
        "source": "https://www.nhl.com/video/sjs-van-lund-scores-goal-against-leevi-merilainen-6409950588112",
        "source_excerpt": "Cameron Lund deflects a shot from the point",
        "source_excerpt_sha256": "4914522dace0acb4c0a2d6737f45eb13143a40e845759eaefd25874d2abcefdc",
        "nhl_play_by_play_sha256": "5a175c25dd1dd00963f325b4fe2898fa1dde5bc6b7edf4cfc183a869d2b7f1f8",
        "finishingAction": "deflection",
    },
    # The exact French NHL highlight names Holmberg's left-circle release.
    # Do not import its wrist label or infer goalie entry from "far side".
    ("2026020177", "251", "8480995", "8478872"): {
        "date": "2026-10-24", "period": 1, "timeInPeriod": "10:06",
        "officialShotType": "snap", "emptyNet": False,
        "source": "https://www.nhl.com/fr/video/tbl-uta-holmberg-marque-un-but-contre-karel-vejmelka-6407361078112",
        "source_excerpt": "du cercle gauche",
        "source_excerpt_sha256": "e5dccb7893c7a3449619d8a053ce8a1a3c21376096412abce7ba70bf6807c3d7",
        "source_page_sha256": "8d3755b7df4927ae24615398a16e6e6ff34b5c0303deefad36f8490f19b795a6",
        "nhl_play_by_play_sha256": "de5791d617f072f47c90e8a759d3d5bd7dcfce6369670e951c319eda33df0ac5",
        "edgeArea": "l_circle",
    },
    # Filip Chytil was credited on a cross-ice pass that deflected off
    # backchecking Jordan Greenway's skate; preserve the credited shooter
    # while describing the actual finishing mechanism as a deflection.
    ("2026020377", "152", "8480078", "8482123"): {
        "date": "2026-11-22", "period": 2, "timeInPeriod": "06:39",
        "officialShotType": "wrist", "emptyNet": False,
        "source": "https://www.nhl.com/news/chicago-blackhawks-vancouver-canucks-game-recap-november-22-2026",
        "source_excerpt": "his cross-ice pass on a 2-on-1 rush bounced in off the skate of a backchecking Greenway.",
        "source_excerpt_sha256": "32a03deeb699f69434e912b40f8153f8f601616eec7daefa6444b5d2f917ee2a",
        "finishingAction": "deflection",
    },
    # Official event-linked clips for Spencer Knight; finish or net entry only.
    ('2026020454', '634', '8474564', '8481519'): {
        "date": '2026-12-03', "period": 2, "timeInPeriod": '09:58',
        "source": 'https://www.nhl.com/video/chi-nsh-stamkos-scores-goal-against-spencer-knight-6409246699112',
        'finishingAction': 'put_back',
    },
    ('2026020353', '73', '8478460', '8481519'): {
        "date": '2026-11-19', "period": 1, "timeInPeriod": '01:59',
        "source": 'https://www.nhl.com/video/cbj-chi-werenski-scores-goal-against-spencer-knight-6408628193112',
        'goalieTarget': 'five_hole',
    },
    ('2026020522', '839', '8482699', '8481519'): {
        "date": '2026-12-12', "period": 3, "timeInPeriod": '03:34',
        "source": 'https://www.nhl.com/video/uta-chi-guenther-scores-goal-against-spencer-knight-6409637816112',
        'goalieTarget': 'glove_side',
    },
    ('2026020312', '755', '8476460', '8481519'): {
        "date": '2026-11-14', "period": 2, "timeInPeriod": '16:05',
        "source": 'https://www.nhl.com/video/wpg-chi-scheifele-scores-goal-against-spencer-knight-6408390261112',
        'finishingAction': 'one_timer',
    },
    ('2026020305', '161', '8482671', '8481519'): {
        "date": '2026-11-12', "period": 1, "timeInPeriod": '09:00',
        "source": 'https://www.nhl.com/video/buf-chi-power-scores-goal-against-spencer-knight-6408313133112',
        'finishingAction': 'one_timer',
    },
    # NHL event-linked clip descriptions confirm the actual credited finish.
    # Jake DeBrusk: official clip description; no net-entry claim.
    ("2026020377", "720", "8478498", "8482123"): {
        "date": "2026-11-22", "period": 2, "timeInPeriod": "16:56",
        "source": "https://www.nhl.com/video/chi-van-debrusk-scores-goal-against-drew-commesso-6408749455112",
        "finishingAction": "put_back",
    },
    # Drake Batherson: both highlights show the 18:37 tying goal. The
    # prior PBP URL slug names Pinto, so prefer the credited-scorer replay.
    ("2026020076", "1091", "8480208", "8483575"): {
        "date": "2026-10-10", "period": 3, "timeInPeriod": "18:37",
        "officialShotType": "deflected", "emptyNet": False,
        "source": "https://www.nhl.com/news/nashville-predators-ottawa-senators-game-recap-october-10-2026",
        "source_excerpt": "Batherson tied it 2-2 by tipping a shot from Shane Pinto past Matt Murray.",
        "source_excerpt_sha256": "8b08c921bad484fd174aa3d7c6e0fb3c4a0f38c9c3f71a5499a25848182a5e8a",
        "finishingAction": "deflection",
        "prior_clip": "https://www.nhl.com/video/nsh-ott-pinto-scores-goal-against-matt-murray-6406627326112",
        "clip": "https://www.nhl.com/video/topic/highlights/nsh-ott-batherson-scores-goal-against-matt-murray-6406629011112",
        "clip_correction_reason": "The prior URL slug names Shane Pinto, but the clip shows this same 18:37 tying goal. The replacement replay identifies credited scorer Drake Batherson.",
        # Overhead replay, 41.6–42.1s: the puck emerges behind the line
        # on the same outboard side as Murray's extended right pad/blocker.
        # Keep the recap as evidence for the credited deflection only.
        "goalieTarget": "blocker_side",
        "ledgerTargetSource": "https://www.nhl.com/video/topic/highlights/nsh-ott-batherson-scores-goal-against-matt-murray-6406629011112",
        "target_replay_sha256": "9b4ec256dfc58b213051f866445f626f585506e7f34a404e5a4c08543f11c6cf",
        "target_replay_window": [41.6, 42.1],
    },
    # Pius Suter: official clip description; no net-entry claim.
    ("2026020461", "697", "8480459", "8482123"): {
        "date": "2026-12-04", "period": 2, "timeInPeriod": "17:28",
        "source": "https://www.nhl.com/video/chi-stl-suter-scores-ppg-against-drew-commesso-6409298740112",
        "finishingAction": "put_back",
    },
    # Vasily Podkolzin: official clip description; no net-entry claim.
    ("2026020187", "130", "8481617", "8485545"): {
        "date": "2026-10-26", "period": 1, "timeInPeriod": "06:10",
        "source": "https://www.nhl.com/video/det-edm-podkolzin-scores-goal-against-michal-postava-6407448833112",
        "finishingAction": "deflection",
    },
    # Zeev Buium: official clip description; no net-entry claim.
    ("2026020377", "294", "8484798", "8482123"): {
        "date": "2026-11-22", "period": 1, "timeInPeriod": "13:27",
        "source": "https://www.nhl.com/video/chi-van-buium-scores-goal-against-drew-commesso-6408748815112",
        "finishingAction": "slap", "shooterArchetype": "point_shooter_through_traffic",
    },
    # Official slow-motion replay, 00:37.6–00:38.0: far post, above
    # Martin's right-side blocker. The release origin does not prove the entry.
    ("2026020113", "751", "8482684", "8477484"): {
        "date": "2026-10-15", "period": 2, "timeInPeriod": "16:34",
        "source": "https://www.nhl.com/video/nyr-njd-hughes-scores-goal-against-spencer-martin-6406933962112",
        "goalieTarget": "blocker_side", "finishingAction": "wrist",
    },
    ("2026020035", "861", "8484471", "8479973"): {
        "date": "2026-10-04", "period": 3, "timeInPeriod": "04:56",
        "source": "https://www.nhl.com/redwings/news/recap-detroit-again-shows-pushback-but-drops-3-2-decision-to-jets",
        "shooterArchetype": "interior_receiver",
    },
    ("2026020165", "969", "8483476", "8485545"): {
        "date": "2026-10-22", "period": 3, "timeInPeriod": "10:37",
        "source": "https://www.nhl.com/canucks/news/the-week-in-blue-and-green",
        "shooterArchetype": "interior_receiver",
    },
    ("2026020377", "262", "8484390", "8484268"): {
        "date": "2026-11-22", "period": 1, "timeInPeriod": "11:30",
        "source": "https://www.nhl.com/news/chicago-blackhawks-vancouver-canucks-game-recap-november-22-2026",
        "shooterArchetype": "interior_receiver", "goalieTarget": "glove_side",
    },
    ("2026020036", "1143", "8479369", "8478048"): {
        "date": "2026-10-04", "period": 3, "timeInPeriod": "14:57",
        "source": "https://www.nhl.com/news/utah-mammoth-new-york-rangers-game-recap-october-4-2026",
        "goalieTarget": "glove_side",
    },
    ("2026020384", "327", "8477505", "8479406"): {
        "date": "2026-11-23", "period": 1, "timeInPeriod": "17:29",
        "source": "https://www.nhl.com/wild/news/minnesota-wild-san-jose-sharks-game-recap-november-23-2026-x3705",
        "goalieTarget": "glove_side", "finishingAction": "one_timer", "edgeArea": "r_circle",
    },
    ("2026020514", "150", "8479325", "8476945"): {
        "date": "2026-12-12", "period": 1, "timeInPeriod": "07:19",
        "source": "https://www.nhl.com/news/new-jersey-devils-boston-bruins-game-recap-december-12-2026",
        "goalieTarget": "glove_side", "finishingAction": "wrist", "edgeArea": "l_circle",
    },
}


# Reviewed against the archived NHL play-by-play, team recap and exact
# event-linked clips. Only the named recap-parser conflicts may be replaced.
GAME_0506_RECAP = "https://www.nhl.com/blackhawks/news/chicago-blackhawks-winnipeg-jets-game-recap-december-10-2026-x3424"
GAME_0506_LEGACY_RECAP = "https://www.nhl.com/news/chicago-blackhawks-winnipeg-jets-game-recap-december-10-2026"
GAME_0506_FINISHES = {
    # event, scorer, goalie: period, clock, raw official shot, verified finish, replaceable parser value
    ("275", "8483450", "8482076"): (1, "10:25", "tip-in", "deflection", None),
    ("608", "8478398", "8482123"): (2, "08:10", "wrist", "wrist", "backhand"),
    ("660", "8480289", "8482123"): (2, "12:01", "bat", "put_back", None),
    ("757", "8485391", "8482076"): (2, "19:58", "backhand", "backhand", None),
    ("885", "8476460", "8482123"): (3, "10:25", "snap", "snap", None),
    ("969", "8478398", "8482123"): (3, "16:03", "wrist", "wrist", "slap"),
}


def enrich_reviewed_finish(row):
    game_id, event_id, shooter, goalie = event_key(row)
    if game_id != "2026020506" or row.get("date") != "2026-12-10" or row.get("emptyNet") is not False:
        return row
    approved = GAME_0506_FINISHES.get((event_id, shooter, goalie))
    if not approved:
        return row
    period, clock, shot, finish, prior = approved
    if (row.get("period"), row.get("timeInPeriod"), row.get("officialShotType")) != (period, clock, shot):
        return row
    current = row.get("finishingAction")
    current_source = row.get("ledgerFinishSource")
    source = row.get("official_source") or row.get("source")
    if source != "https://api-web.nhle.com/v1/gamecenter/2026020506/play-by-play":
        return row
    if current and current != finish:
        legacy = row.get("annotation_source") or row.get("source")
        # The merged mirror can stamp the PBP URL onto this legacy recap value.
        # For Connor's exact clip the PBP says wrist, and the recap's backhand
        # is Björck's pass, not the scoring touch. Keep all other sourced
        # disagreements untouched.
        clip = (row.get("clip") or "").replace("https://nhl.com/", "https://www.nhl.com/", 1)
        misattributed_pbp = (
            event_id == "608" and current_source == source
            and clip == "https://www.nhl.com/video/chi-wpg-connor-scores-goal-against-drew-commesso-6409541123112"
        )
        if (prior is None or prior != current or legacy != GAME_0506_LEGACY_RECAP
                or (current_source and not misattributed_pbp)):
            return row
        row["ledgerPreviousFinish"] = {"value": current, "source": legacy}
    row["finishingAction"] = finish
    row.setdefault("ledgerFinishSource", source if event_id == "608" else GAME_0506_RECAP)
    return row


# Exact adjudications where the recap describes a different touch from
# the one that scored. The same-goal highlight and official credit agree.
CREDITED_TOUCH_CORRECTIONS = {
    # Anthony Duclair
    ('2026020125', '154', '8477407', '8475683'): {
        "date": '2026-10-17',
        "period": 1,
        "timeInPeriod": '08:18',
        "officialShotType": 'wrist',
        "prior": 'backhand',
        "prior_source": 'https://www.nhl.com/news/new-york-islanders-toronto-maple-leafs-game-recap-october-17-2026',
        "value": 'wrist',
        "clip": 'https://www.nhl.com/video/nyi-tor-duclair-scores-goal-against-sergei-bobrovsky-6407028547112',
    },
    # Tim Washe
    ('2026020157', '873', '8485512', '8482076'): {
        "date": '2026-10-22',
        "period": 3,
        "timeInPeriod": '08:20',
        "officialShotType": 'tip-in',
        "prior": 'slap',
        "prior_source": 'https://www.nhl.com/news/anaheim-ducks-new-jersey-devils-game-recap-october-22-2026',
        "value": 'deflection',
        "clip": 'https://www.nhl.com/video/ana-njd-washe-scores-goal-against-nicolas-daws-6407264812112',
    },
    # Sidney Crosby
    ('2026020275', '770', '8471675', '8475311'): {
        "date": '2026-11-07',
        "period": 2,
        "timeInPeriod": '17:13',
        "officialShotType": 'deflected',
        "prior": 'one_timer',
        "prior_source": 'https://www.nhl.com/news/pittsburgh-penguins-los-angeles-kings-game-recap-november-7-2026',
        "value": 'deflection',
        "clip": 'https://www.nhl.com/video/pit-lak-crosby-scores-goal-against-darcy-kuemper-6408089762112',
    },
    # Ryan O'Reilly
    ('2026020115', '885', '8475158', '8477968'): {
        "date": '2026-10-15',
        "period": 3,
        "timeInPeriod": '09:05',
        "officialShotType": 'backhand',
        "prior": 'one_timer',
        "prior_source": 'https://www.nhl.com/news/san-jose-sharks-nashville-predators-game-recap-october-15-2026',
        "value": 'backhand',
        "clip": 'https://www.nhl.com/video/sjs-nsh-o-reilly-scores-ppg-against-alex-nedeljkovic-6406943808112',
    },
    # Connor Bedard
    ('2026020203', '252', '8484144', '8476434'): {
        "date": '2026-10-29',
        "period": 1,
        "timeInPeriod": '05:59',
        "officialShotType": 'backhand',
        "prior": 'deflection',
        "prior_source": 'https://www.nhl.com/news/chicago-blackhawks-detroit-red-wings-game-recap-october-29-2026',
        "value": 'backhand',
        "clip": 'https://www.nhl.com/video/chi-det-bedard-scores-goal-against-john-gibson-6407626657112',
    },
}


def enrich_credited_touch_correction(row):
    ref = CREDITED_TOUCH_CORRECTIONS.get(event_key(row))
    if not ref or row.get("emptyNet") is not False:
        return row
    if any(row.get(k) != ref[k] for k in ("date", "period", "timeInPeriod", "officialShotType")):
        return row
    official = "https://api-web.nhle.com/v1/gamecenter/" + str(row["gameId"]) + "/play-by-play"
    if (row.get("official_source") or row.get("source")) != official:
        return row
    if (row.get("clip") or "").replace("https://nhl.com/", "https://www.nhl.com/", 1) != ref["clip"]:
        return row
    previous = row.get("finishingAction")
    current_source = row.get("ledgerFinishSource")
    # Joined rows can inherit the reviewed clip URL but later restore the
    # legacy recap value. Reconcile only the registered value + source pair.
    joined_recap_overlay = (
        current_source == ref["clip"] and previous == ref["prior"]
        and (row.get("annotation_source") or row.get("source")) == ref["prior_source"]
    )
    if current_source and not joined_recap_overlay:
        return row
    if previous and previous != ref["value"]:
        if previous != ref["prior"] or (row.get("annotation_source") or row.get("source")) != ref["prior_source"]:
            return row
        row["ledgerPreviousFinish"] = {"value": previous, "source": ref["prior_source"]}
    row["finishingAction"] = ref["value"]
    row["ledgerFinishSource"] = ref["clip"]
    return row


FIELDS = (
    "shooterArchetype", "shooterArchetypeSource", "edgeArea", "edgeAreaSource",
    "goalieTarget", "finishingAction",
)


def event_key(row):
    return tuple(str(row.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))


def collect(official, collector=collect_annotations, fetch=official_recap):
    normalized = []
    for events in official["skaters"].values():
        for row in events:
            names = (row.get("shooterName") or "").split()
            if len(names) >= 2:
                normalized.append({**row, "scorer_last_name": row.get("shooterLastName") or " ".join(names[1:]),
                                   "time_in_period": row.get("timeInPeriod")})
    games = official["games"]
    canonical = {recap_url(g): RECAP_ALTERNATIVES[g["game_id"]]
                 for g in games if g.get("game_id") in RECAP_ALTERNATIVES}
    def fetch_dated(url):
        # Feed the common extractor the correct source URL via the return
        # wrapper below; never retain a broken canonical link as evidence.
        return fetch(canonical.get(url, url))
    if canonical:
        rows, errors = collector(games, normalized, fetch=fetch_dated, workers=10)
        for row in rows + errors:
            for key in ("source", "shooterArchetypeSource", "edgeAreaSource"):
                if row.get(key) in canonical:
                    row[key] = canonical[row[key]]
    else:
        rows, errors = collector(games, normalized, workers=10)
    # A "from the point" redirect paragraph often describes the preceding
    # shooter's release, not the scorer's tip. Keep both dimensions separate.
    for row in rows:
        if (row.get("finishingAction") == "deflection" and row.get("edgeArea") in {"l_point", "r_point"}
                or row.get("edgeArea") == "crease" and row.get("defensiveBreakdown") == "screen"):
            row.pop("edgeArea", None)
            row.pop("edgeAreaSource", None)
    enrichments = {event_key(row): row for row in rows if all(event_key(row))
                   and any(row.get(k) for k in FIELDS)}
    for row in normalized:
        ref = RECAP_REVIEWED.get(event_key(row))
        if (ref and row.get("emptyNet") is False
                and all(row.get(k) == ref[k] for k in ("date", "period", "timeInPeriod"))
                and (not ref.get("officialShotType") or row.get("officialShotType") == ref["officialShotType"])):
            if ref.get("source_excerpt"):
                digest = hashlib.sha256(ref["source_excerpt"].encode("utf-8")).hexdigest()
                if digest != ref.get("source_excerpt_sha256"):
                    raise ValueError(f"Invalid reviewed source excerpt hash: {event_key(row)}")
            saved = enrichments.setdefault(event_key(row), {})
            for k, value in ref.items():
                if k not in saved:
                    saved[k] = value
                    # Keep the curated clip attached to its field even when the
                    # same event already carries a different recap source.
                    if k == "finishingAction":
                        saved["ledgerFinishSource"] = ref["source"]
                    if k == "goalieTarget":
                        saved["ledgerTargetSource"] = ref.get("ledgerTargetSource") or ref["source"]
            # If a broad clip collector attached the known wrong highlight,
            # replace only that exact prior clip with the reviewed event clip.
            prior = ref.get("prior_clip")
            if prior and saved.get("source"):
                saved_source = saved["source"].replace("https://nhl.com/", "https://www.nhl.com/", 1)
                if saved_source == prior:
                    saved["source"] = ref["source"]
            if prior and saved.get("ledgerFinishSource"):
                finish_source = saved["ledgerFinishSource"].replace("https://nhl.com/", "https://www.nhl.com/", 1)
                if finish_source == prior:
                    saved["ledgerFinishSource"] = ref["source"]
            if ref.get("shooterArchetype") and saved.get("shooterArchetype") == ref["shooterArchetype"]:
                saved.setdefault("shooterArchetypeSource", ref["source"])
            if ref.get("edgeArea") and saved.get("edgeArea") == ref["edgeArea"]:
                saved.setdefault("edgeAreaSource", ref["source"])
    coverage = {"games_reviewed": len(games) - len(errors), "games_unavailable": len(errors),
                "sourced_event_records": len(enrichments)}
    return enrichments, coverage


def enrich_reviewed_holl_finish(row):
    """Attach the exact recap finish to both mirrors; keep the NHL event shot tag."""
    if event_key(row) != ("2026020106", "968", "8475718", "8482487"):
        return row
    if (row.get("date"), row.get("period"), row.get("timeInPeriod"), row.get("officialShotType"), row.get("emptyNet")) != (
        "2026-10-14", 3, "12:29", "snap", False
    ):
        return row
    official = "https://api-web.nhle.com/v1/gamecenter/2026020106/play-by-play"
    clip = "https://www.nhl.com/video/mtl-wsh-holl-scores-goal-against-jakub-dobes-6406881892112"
    if ((row.get("official_source") or row.get("source")) != official
            or (row.get("clip") or "").replace("https://nhl.com/", "https://www.nhl.com/", 1) != clip):
        return row
    recap = "https://www.nhl.com/news/montreal-canadiens-washington-capitals-game-recap-october-14-2026"
    value, receipt = row.get("finishingAction"), row.get("ledgerFinishSource")
    if value and (value != "wrist" or (receipt and receipt != recap)):
        row.setdefault("ledgerPreviousFinish", {"value": value, "source": receipt or row.get("annotation_source") or row.get("source")})
    row["finishingAction"], row["ledgerFinishSource"] = "wrist", recap
    return row


def enrich_reviewed_michaels_finish(row):
    """Correct the clip's pass-versus-shot attribution for this credited goal only."""
    if event_key(row) != ("2026020557", "384", "8486161", "8479193"):
        return row
    if (row.get("date"), row.get("period"), row.get("timeInPeriod"), row.get("officialShotType"), row.get("emptyNet")) != (
        "2026-12-17", 1, "16:25", "snap", False,
    ):
        return row
    official = "https://api-web.nhle.com/v1/gamecenter/2026020557/play-by-play"
    clip = "https://www.nhl.com/video/dal-edm-michaels-scores-goal-against-casey-desmith-6409870895112"
    if ((row.get("official_source") or row.get("source")) != official
            or (row.get("clip") or "").replace("https://nhl.com/", "https://www.nhl.com/", 1) != clip):
        return row
    value, receipt = row.get("finishingAction"), row.get("ledgerFinishSource")
    if value == "backhand" and receipt == clip:
        row.setdefault("ledgerPreviousFinish", {"value": value, "source": receipt})
    elif value not in (None, "", "snap") or receipt not in (None, "", clip):
        return row
    row["finishingAction"], row["ledgerFinishSource"] = "snap", clip
    return row


def enrich_reviewed_ohgren_target(row):
    """Apply the exact replay's glove-side correction on both public cards."""
    if event_key(row) != ("2026020213", "747", "8483499", "8482137"):
        return row
    if (row.get("date"), row.get("period"), row.get("timeInPeriod"), row.get("officialShotType"), row.get("emptyNet")) != (
        "2026-10-29", 2, "18:56", "wrist", False,
    ):
        return row
    official = "https://api-web.nhle.com/v1/gamecenter/2026020213/play-by-play"
    linked_clip = "https://www.nhl.com/video/van-sjs-ohgren-scores-goal-against-yaroslav-askarov-6407638495112"
    if ((row.get("official_source") or row.get("source")) != official
            or (row.get("clip") or "").replace("https://nhl.com/", "https://www.nhl.com/", 1) != linked_clip):
        return row
    recap = "https://www.nhl.com/news/vancouver-canucks-san-jose-sharks-game-recap-october-29-2026"
    replay = "https://www.nhl.com/fr/video/van-sjs-ohgren-marque-un-but-contre-yaroslav-askarov-6407638781112"
    value, source = row.get("goalieTarget"), row.get("ledgerTargetSource")
    # A joined row can carry the recap value and an already corrected
    # source from the official mirror. Check both before repairing the pair.
    if value == "blocker_side" and (source == recap or (source == replay and row.get("source") == recap)):
        row.setdefault("ledgerPreviousTarget", {"value": value, "source": recap})
    elif value not in (None, "", "glove_side") or source not in (None, "", replay):
        return row
    row["goalieTarget"], row["ledgerTargetSource"] = "glove_side", replay
    return row


def enrich_reviewed_burakovsky_target(row):
    """Attach one replay-verified goalie target without touching the release."""
    if event_key(row) != ("2026020560", "2933480", "8477444", "8482123"):
        return row
    if (row.get("date"), row.get("period"), row.get("timeInPeriod"), row.get("officialShotType"), row.get("emptyNet")) != (
        "2026-12-18", 3, "12:43", "snap", False,
    ):
        return row
    official = "https://api-web.nhle.com/v1/gamecenter/2026020560/play-by-play"
    replay = "https://www.nhl.com/video/chi-ott-burakovsky-scores-goal-against-drew-commesso-6409903869112"
    if ((row.get("official_source") or row.get("source")) != official
            or (row.get("clip") or "").replace("https://nhl.com/", "https://www.nhl.com/", 1) != replay):
        return row
    if row.get("goalieTarget") not in (None, "", "glove_side") or row.get("ledgerTargetSource") not in (None, "", replay):
        return row
    # 42.08–42.48 s: track the shot past the raised catching glove into the high
    # net. The rear view at 28.08–28.30 s shows the glove-side netting. The
    # official profile confirms Commesso catches left; this is not shot origin.
    row.update(
        goalieTarget="glove_side", ledgerTargetSource=replay,
        ledgerTargetReplaySha256="ed030aebad8aa168a90719c85096c2ca307cb4768a47da875ff0f17804fc148a",
        ledgerTargetReplayWindowSeconds=[42.08, 42.48],
        ledgerTargetOfficialPlaySha256="52ea28d5eab96f5e697479806dd3c2701d446182a2adcb651a7671573df7d231",
        ledgerTargetGoalieHandSource="https://api-web.nhle.com/v1/player/8482123/landing",
        ledgerTargetGoalieHandSha256="228c4db5073d083e69a85da0e7f1daf62fca44ae6603b12faace037a90c09828",
    )
    return row


def enrich_reviewed_kucherov_target(row):
    """Attach the official team recap's explicit blocker-side observation."""
    key = ("2026020578", "684", "8476453", "8485545")
    if event_key(row) != key or tuple(row.get(k) for k in (
        "date", "period", "timeInPeriod", "officialShotType", "emptyNet",
    )) != ("2026-12-20", 2, "09:41", "snap", False):
        return row
    official = "https://api-web.nhle.com/v1/gamecenter/2026020578/play-by-play"
    clip = "https://www.nhl.com/video/tbl-det-kucherov-scores-goal-against-michal-postava-6409965769112"
    recap = ("https://www.nhl.com/lightning/news/topic/the-backcheck/"
             "the-backcheck-sogaard-steady-in-lightning-road-loss-to-detroit-dec-20-2026")
    if ((row.get("official_source") or row.get("source")) == official
            and (row.get("clip") or "").replace("https://nhl.com/", "https://www.nhl.com/", 1) == clip
            and row.get("goalieTarget") in (None, "", "blocker_side")
            and row.get("ledgerTargetSource") in (None, "", recap)):
        row.update(
            goalieTarget="blocker_side", ledgerTargetSource=recap,
            ledgerTargetSourcePageSha256="fdc3d2b8d2886ecf73ba7312ed912b06974b4cd00764f5bfdec7137651faeb72",
            ledgerTargetOfficialPlaySha256="9a8c6c488c685ddd67f774de21d81be9f4b5418d968ee6d03abcdc3c5bf00f0d",
        )
    return row


def enrich_reviewed_spence_target(row):
    """Preserve the official shot label and add the explicit blocker side."""
    if event_key(row) != ("2026020577", "123", "8481606", "8482123"):
        return row
    if tuple(row.get(k) for k in ("date", "period", "timeInPeriod", "officialShotType", "emptyNet")) != (
        "2026-12-20", 1, "05:18", "snap", False,
    ):
        return row
    official = "https://api-web.nhle.com/v1/gamecenter/2026020577/play-by-play"
    clip = "https://www.nhl.com/video/ott-chi-spence-scores-goal-against-drew-commesso-6409956925112"
    recap = ("https://www.nhl.com/blackhawks/news/"
             "ottawa-senators-chicago-blackhawks-nhl-global-series-game-recap-december-20-2026-x4261")
    if ((row.get("official_source") or row.get("source")) == official
            and (row.get("clip") or "").replace("https://nhl.com/", "https://www.nhl.com/", 1) == clip
            and row.get("goalieTarget") in (None, "", "blocker_side")
            and row.get("ledgerTargetSource") in (None, "", recap)):
        row.update(
            goalieTarget="blocker_side", ledgerTargetSource=recap,
            ledgerTargetSourcePageSha256="8bba7bcf3833ce9baa26bb9c07f6f5c0a646413707d4ea6a59804c0e32c3d5b2",
            ledgerTargetOfficialPlaySha256="a96ef737a3cd4b23ba7b6c2dbf4cea433a3bc93bea6d58d48bd4df97bf5e57aa",
        )
    return row


# Dated recap evidence for exact NHL credits where MoneyPuck recorded empty net.
# Preserve the play-by-play shot label; the Power recap's wrist does not settle snap/wrist.
REVIEWED_OVERTIME_FALLBACK = {
    ("2026020108", "1108", "8482671", "8475683"): (
        "2026-10-15", "03:14", "snap", "edgeArea", "l_circle", "edgeAreaSource",
        "https://www.nhl.com/news/buffalo-sabres-toronto-maple-leafs-game-recap-october-15-2026",
        "d76b15637406076cd15b4b5655149913f4fa00653dbeef595d9443538ea4f95d",
        "e325a295c47f33a0232290e75c074e54244660020c332fc9c88c1a1ae206a676",
    ),
    ("2026020254", "1123", "8479407", "8476412"): (
        "2026-11-05", "01:26", "wrist", "finishingAction", "wrist", "ledgerFinishSource",
        "https://www.nhl.com/blues/news/st-louis-blues-new-jersey-devils-game-recap-november-5-2026-x9551",
        "617fc126c0ec739781198b4c32b447004f1c7452be46159646a22dcc352b7699",
        "010aae61ff8c9510f5afb4aa4919d939d017e03ff9c08aee4375eb596d8b3815",
    ),
    ("2026020301", "1108", "8481596", "8475809"): (
        "2026-11-12", "02:08", "wrist", "goalieTarget", "blocker_side", "ledgerTargetSource",
        "https://www.nhl.com/news/colorado-avalanche-ottawa-senators-game-recap-november-12-2026",
        "d2db9dbb8ee2fe40f60ed11667ac272d2bb170355401c68e699ec6437d42b1af",
        "786b34260478f608fd412b95f9f996d3d3bc56f2ba136ab43a01f4b7c73585da",
    ),
}


def reconcile_reviewed_overtime(row, key):
    date, clock, shot, field, value, source_field, url, page_sha, pbp_sha = REVIEWED_OVERTIME_FALLBACK[key]
    if (row.get("date"), row.get("period"), row.get("timeInPeriod"), row.get("officialShotType"), row.get("emptyNet")) != (
        date, 4, clock, shot, False
    ):
        return row
    if (row.get("official_source") or row.get("source")) != f"https://api-web.nhle.com/v1/gamecenter/{key[0]}/play-by-play":
        return row
    if not row.get(field) and not row.get(source_field):
        row[field], row[source_field] = value, url
        row.setdefault("ledgerOvertimeRecapEvidence", {})[field] = {
            "sourcePageSha256": page_sha, "officialPlayByPlaySha256": pbp_sha,
        }
    return row


def reconcile_reviewed_provider_gap(row):
    """Keep official credit and attribute the documented action to the right player."""
    key = event_key(row)
    if key in REVIEWED_OVERTIME_FALLBACK:
        return reconcile_reviewed_overtime(row, key)
    checks = {
        ("2026020081", "645", "8476419", "8476883"): ("2026-10-10", 2, "11:41", "snap"),
        ("2026020150", "629", "8483395", "8481611"): ("2026-10-20", 2, "13:07", "wrist"),
        ("2026020248", "982", "8483771", "8481519"): ("2026-11-04", 3, "11:01", "slap"),
        ("2026020434", "658", "8482110", "8482123"): ("2026-11-30", 2, "13:33", "wrist"),
    }
    facts = checks.get(key)
    if not facts or row.get("emptyNet") is not False:
        return row
    if tuple(row.get(k) for k in ("date", "period", "timeInPeriod", "officialShotType")) != facts:
        return row
    if (row.get("official_source") or row.get("source")) != f"https://api-web.nhle.com/v1/gamecenter/{key[0]}/play-by-play":
        return row
    if key[0] == "2026020081":
        recap = "https://www.nhl.com/islanders/news/takeaways-islanders-lightning-oct-10-2026"
        clip_id = "6406623409112"
        if (str(row.get("clip") or "").endswith("-" + clip_id)
                and not row.get("finishingAction") and not row.get("ledgerFinishSource")):
            row.update(finishingAction="deflection", ledgerFinishSource=recap,
                       ledgerFinishSourcePageSha256="4f708df584ad3660ea47d9a74965fb40786c3d27f00de326cffdda2db6d229b4",
                       ledgerFinishOfficialPlaySha256="a8826dd3c7a594da0e9eb0a086737195fa9a058225b32f184ce78f72f5f75b5b")
    elif key[0] == "2026020434":
        # The below-dot release is inside the right circle in the
        # event-linked replay; the earlier blocker-side goal was Pionk's.
        if not row.get("edgeArea") and not row.get("edgeAreaSource"):
            row.update(
                edgeArea="r_circle",
                edgeAreaSource="https://www.nhl.com/news/chicago-blackhawks-winnipeg-jets-game-recap-november-30-2026",
                ledgerReleaseSourcePageSha256="4f97d0f4735dd3178c2d7ee301da2207a078e8e07f49053b9bbbac5f7971ea8d",
                ledgerReleaseOfficialPlaySha256="1720b4ded7a5ab8681223ce2fa1037dff02470d1f9e7bca2942c657da0d925b5",
            )
    elif key[0] == "2026020248":
        if not row.get("edgeArea") and not row.get("edgeAreaSource"):
            row.update(
                edgeArea="l_circle",
                edgeAreaSource="https://www.nhl.com/news/chicago-blackhawks-florida-panthers-game-recap-november-4-2026",
                ledgerReleaseSourcePageSha256="3ad45ccb38dcf9ddba8f69a4caabf868d4193f3ff0d3e7d514361679f01e64d5",
                ledgerReleaseOfficialPlaySha256="187bd88d019d68c9a3cd373fa24e46c5970b34f8e56605561b38e2d78dc1d048",
            )
    else:
        recap = "https://www.nhl.com/news/carolina-hurricanes-vancouver-canucks-game-recap-october-20-2026"
        if row.get("edgeArea") == "l_circle" and row.get("edgeAreaSource") == recap:
            row.setdefault("ledgerRejectedLegacyFields", {})["edgeArea"] = {
                "value": "l_circle", "source": recap,
                "reason": "The left-circle release was Buium's; credited scorer Bains deflected it at the net.",
            }
            row.pop("edgeArea")
            row.pop("edgeAreaSource")
    return row


def enrich_reviewed_kadri_finish(row):
    """The recap's wrist shot was a fake; the exact highlight shows the finish."""
    if event_key(row) != ("2026020584", "1095", "8475172", "8475831"):
        return row
    if tuple(row.get(k) for k in ("date", "period", "timeInPeriod", "officialShotType", "emptyNet")) != (
        "2026-12-20", 4, "02:03", "backhand", False,
    ):
        return row
    official = "https://api-web.nhle.com/v1/gamecenter/2026020584/play-by-play"
    recap = "https://www.nhl.com/news/seattle-kraken-colorado-avalanche-game-recap-december-20-2026"
    clip = "https://www.nhl.com/video/sea-col-kadri-scores-goal-6409976740112"
    if ((row.get("official_source") or row.get("source")) != official
            or (row.get("clip") or "").replace("https://nhl.com/", "https://www.nhl.com/", 1) != clip):
        return row
    value, receipt = row.get("finishingAction"), row.get("ledgerFinishSource")
    page_sha = "f38a7c6bca1c98ad0ba57ae32609f629788b4caa69ecd39ab53c1fd02d2332f0"
    play_sha = "7de6119ac341ccb532a58b87b88226ab007a11a5e34a4fa55766e4c035c13497"
    # The field-by-field join can reapply the recap's wrist value
    # without its receipt. Recognize only this exact mixed provenance.
    joined_recap_overlay = (
        (value, receipt) == ("wrist", clip)
        and (row.get("ledgerPreviousFinish") == {"value": "wrist", "source": recap}
             or row.get("annotation_source") == recap)
        and row.get("ledgerFinishSourcePageSha256") == page_sha
        and row.get("ledgerFinishOfficialPlaySha256") == play_sha
    )
    if (value, receipt) == ("wrist", recap) or joined_recap_overlay:
        row.setdefault("ledgerPreviousFinish", {"value": "wrist", "source": recap})
    elif value not in (None, "", "backhand") or receipt not in (None, "", clip):
        return row
    row.update(
        finishingAction="backhand", ledgerFinishSource=clip,
        ledgerFinishSourcePageSha256=page_sha,
        ledgerFinishOfficialPlaySha256=play_sha,
    )
    return row


def enrich(row, by_event):
    """Only add missing fields. Never replace a curated scouting observation."""
    enrich_reviewed_finish(row)
    enrich_credited_touch_correction(row)
    enrich_reviewed_holl_finish(row)
    enrich_reviewed_michaels_finish(row)
    enrich_reviewed_ohgren_target(row)
    enrich_reviewed_burakovsky_target(row)
    enrich_reviewed_kucherov_target(row)
    enrich_reviewed_spence_target(row)
    receipt = by_event.get(event_key(row))
    if not receipt or not receipt.get("source"):
        return enrich_reviewed_kadri_finish(reconcile_reviewed_provider_gap(row))
    # Correct a known wrong event-to-highlight link only when the exact prior
    # clip is still attached to this exact credited goal.
    prior_clip = receipt.get("prior_clip")
    corrected_clip = receipt.get("clip")
    current_clip = (row.get("clip") or "").replace("https://nhl.com/", "https://www.nhl.com/", 1)
    if prior_clip and corrected_clip and current_clip == prior_clip:
        row.setdefault("ledgerRejectedClip", {
            "source": row.get("clip"),
            "reason": receipt.get("clip_correction_reason") or "Wrong event-linked highlight replaced by exact credited-goal clip.",
        })
        row["clip"] = corrected_clip
    # Keep semantic value and its source together; disagreement is not proof.
    for field, source_field in (("shooterArchetype", "shooterArchetypeSource"),
                                ("edgeArea", "edgeAreaSource"),
                                ("goalieTarget", "ledgerTargetSource"),
                                ("finishingAction", "ledgerFinishSource")):
        if not receipt.get(field):
            continue
        if field == "finishingAction" and row.get(field) == receipt.get(field) and prior_clip:
            current_source = (row.get(source_field) or "").replace("https://nhl.com/", "https://www.nhl.com/", 1)
            if current_source == prior_clip:
                row.setdefault("ledgerRejectedFinishSource", {
                    "source": row.get(source_field),
                    "reason": receipt.get("clip_correction_reason") or "Prior source was attached to a different event.",
                })
                row[source_field] = receipt.get("source")
                continue
        if row.get(field):
            continue
        if field == "goalieTarget" and receipt.get("target_replay_sha256") and (row.get("clip") != corrected_clip
                or source_field not in receipt or receipt[source_field] != corrected_clip):
            continue
        if field == "goalieTarget" and row.get("finishingAction") and receipt.get("finishingAction") not in (None, row["finishingAction"]):
            continue
        if field == "finishingAction" and row.get("goalieTarget") and receipt.get("goalieTarget") not in (None, row["goalieTarget"]):
            continue
        row[field] = receipt[field]
        row[source_field] = receipt.get(source_field) or receipt["source"]
        if field == "goalieTarget" and receipt.get("target_replay_sha256"):
            row["ledgerTargetReplaySha256"] = receipt["target_replay_sha256"]
            row["ledgerTargetReplayWindowSeconds"] = receipt["target_replay_window"]
    if (receipt.get("source_excerpt") and receipt.get("source_excerpt_sha256")
            and row.get("finishingAction") == receipt.get("finishingAction")
            and row.get("ledgerFinishSource") == receipt.get("source")):
        row["ledgerFinishSourceExcerpt"] = receipt["source_excerpt"]
        row["ledgerFinishSourceExcerptSha256"] = receipt["source_excerpt_sha256"]
        row["ledgerFinishSourceExcerptHashKind"] = "sha256_of_exact_official_excerpt"
    return enrich_reviewed_kadri_finish(reconcile_reviewed_provider_gap(row))
