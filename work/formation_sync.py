"""Server roster reconciliation. IDs stay local. Reports use roster positions."""
import uuid


def draft_record(mode):
    return dict(battle_id=uuid.uuid4().hex[:12], mode=mode, stages=[],
                missing_45143=True, roster_loaded=False, pick0_pos=None,
                uncertain=False, submitted=False, waited_for_server=False)


def positions(catches, pets):
    index = {p.get("catchTime"): i+1 for i, p in enumerate(pets)}
    return [index.get(ct) for ct in catches]


def lineup_from_start(uid, mode, pets, body):
    """Use the full 2504 layout if present. Keep compatibility with shorter layouts."""
    if not uid or not body:
        return [], "missing"
    roster = {int(p.get("catchTime") or 0) for p in pets}
    roster.discard(0)
    expected = 6 if mode == 2 else 3
    tag = int(uid).to_bytes(4, "big")
    offset = body.find(tag)
    if offset < 0 or not roster:
        return [], "missing"
    # Four independent 2504 frames: +24 lead, +104 bench count, 25-byte records.
    cursor = offset
    while cursor >= 0:
        if cursor + 108 <= len(body):
            count = int.from_bytes(body[cursor+104:cursor+108], "big")
            if count == expected - 1 and cursor+112+25*(count-1) <= len(body):
                slots = [24]+[108+25*i for i in range(count)]
                order = [int.from_bytes(body[cursor+s:cursor+s+4], "big") for s in slots]
                if len(set(order)) == expected and set(order) <= roster:
                    return order, "layout"
        cursor = body.find(tag, cursor+1)
    # Older layouts have no reliable count. A partial or oversize scan is never
    # sufficient to replace the chosen lineup.
    data = body[offset+4:offset+4+512]
    order = []
    for i in range(len(data)-3):
        ct = int.from_bytes(data[i:i+4], "big")
        if ct in roster and ct not in order:
            order.append(ct)
    return order, "scan" if len(order)==expected else "partial"


def lineup_from_settlement(row, known, expected):
    """Preserve wire order and reject partial, foreign or inconsistent rosters."""
    active = row.get("petcatchtime")
    if active not in known:
        return []
    order = [active]
    for change in row.get("changehps") or []:
        if not isinstance(change, dict):
            continue
        other = change.get("id")
        if other in known and other not in order:
            order.append(other)
    return order if len(order)==expected else []


def classify(chosen, received, submitted):
    if not chosen or not submitted:
        return "server_only"
    if set(chosen) != set(received):
        return "team_changed"
    if chosen[0] != received[0]:
        return "lead_changed"
    if list(chosen) != list(received):
        return "bench_order"
    return "matched"


def evaluate(policy, order, by_ct, opponents):
    """Rescore just the real lineup. The server lead always stays in slot one."""
    if not policy:
        return 0, 0
    own = [by_ct[ct] for ct in order if ct in by_ct]
    try:
        core = policy.counter_core(own, opponents) if opponents else 0
    except Exception:
        core = 0
    if core not in order:
        try:
            core = max(own, key=policy.pet_score)["catchTime"]
        except Exception:
            core = 0
    try:
        preferred = policy.minimax_lead(own, opponents) if opponents else 0
    except Exception:
        preferred = 0
    return core, preferred if preferred in order else 0


def known_winner(result, uid, opponent):
    if not isinstance(result, dict) or result.get("reason") == 7:
        return None
    winner = result.get("winnerID")
    if not winner or winner not in (uid, opponent):
        return None
    return winner == uid
