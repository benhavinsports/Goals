"""Use independent DNA receipts in the live G9 decision, not as a gate bypass."""
from .permanent_gate_evidence import normalize_lane


def accepted_routes(member, linked_routes, dna_evidence):
    """Match DNA to a scoring route already linked by native Gates 0–9."""
    game, player = map(str, member)
    matches = []
    for proof in dna_evidence.get(game, {}).get(player, []):
        axes = proof.get("axes") or {}
        if proof.get("goalie_target") != "verified_match" or not axes.get("goalie_target"):
            continue
        if not axes.get("release_zone") or not axes.get("strength"):
            continue
        for route in linked_routes:
            unit = route.get("unit") or ""
            if (proof.get("target_goalie") == route.get("goalie")
                and route.get("g0_lane")
                and normalize_lane(axes["release_zone"]) == normalize_lane(route["g0_lane"])
                and (axes.get("action"), axes.get("goalie_target"))
                    == (route.get("action"), route.get("target"))
                and axes["strength"] == unit.split(":")[0].lower()):
                matches.append(proof)
                break
    return matches


def unique_choice(integrated, linked, dna_evidence):
    """Return a unique depth leader only; no names, volume or arbitrary fill."""
    qualified = {pid: accepted_routes(pid, linked.get(pid, ()), dna_evidence)
                 for pid in integrated}
    depths = {pid: max(p["depth"] for p in proofs)
              for pid, proofs in qualified.items() if proofs}
    strongest = max(depths.values(), default=0)
    ties = sorted(pid for pid, depth in depths.items() if depth == strongest)
    if len(ties) != 1:
        return None, []
    winner = ties[0]
    return winner, [p for p in qualified[winner] if p["depth"] == strongest]
