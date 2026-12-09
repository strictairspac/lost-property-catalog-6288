from .bulletin import Bulletin, CATEGORIES, checked_policy, minute, phrase


def rank(item, words, exact, lost_at, policy):
    surfaces = [phrase(item.title), *(phrase(tag) for tag in item.tags)]
    available = set(" ".join(surfaces).split())
    matched = available & words
    if words and len(matched) / len(words) < policy["term_floor"]:
        return None
    lag = item.opening - lost_at if lost_at is not None else 0
    if not 0 <= lag <= policy["max_location_gap"]:
        return None
    score = len(matched) * 6 + 5 * (exact in surfaces) - lag // 10
    return score, sorted(matched), lag


def evaluate(query, records, policy, context):
    checked_policy(policy)
    now = minute(query.get("now", policy["as_of"]), "now")
    station = query.get("station")
    if station is not None and station not in policy["stations"]:
        raise ValueError("unknown station")
    category = query.get("category")
    if category is not None and (not isinstance(category, str) or category not in CATEGORIES):
        raise ValueError("unknown type of item")
    field = query.get("text", "")
    exact = "" if isinstance(field, str) and not field.strip() else phrase(field)
    words = set(exact.split())
    lost_at = query.get("lost_minute")
    if lost_at is not None:
        lost_at = minute(lost_at, "lost_minute")
        if lost_at > now:
            raise ValueError("lost time must be no later than the query time")
    if not words and station is None and category is None:
        return {"items": [], "status": "need_public_description"}
    items = []
    malformed = 0
    for row in records:
        if row.get("kind") != "bulletin":
            continue
        try:
            item = Bulletin.parse(row, policy)
        except ValueError:
            malformed += 1
            continue
        if not item.visible(now, policy) or (station and station != item.station) or (category and category != item.category):
            continue
        match = rank(item, words, exact, lost_at, policy)
        if match is not None:
            score, sources, lag = match
            items.append({**item.public(), "search_evidence": sources, "minutes_after_loss": lag if lost_at is not None else None,
                          "score": score})
    items.sort(key=lambda item: (-item["score"], -item["found_minute"], item["id"]))
    return {"items": items[:12], "status": "results" if items else "no_public_match", "quarantined": malformed}
