from dataclasses import dataclass

from app.domain.categories import detect_category
from app.postings import terms as index_terms
from .bulletin import Bulletin, CATEGORIES, checked_policy, minute, phrase

# A query that only matches one or two short clues still passes the coverage
# floor; longer sentences are accepted once they carry at least two selective
# feature matches (e.g. the two bigrams inside a three-character color clue).
GATE_MIN_MATCHED_TERMS = 2
CJK_RANGE = (0x3400, 0x9FFF)


def feature_weights(text):
    """Selective search features and their ranking weight.

    Shares its tokenizer with the versioned postings index (Latin words and
    CJK unigrams plus adjacent bigrams).  CJK unigrams and single Latin letters
    are dropped for scoring/retrieval because they are too noisy; every kept
    feature therefore has a matching postings row whenever a public field
    contains it.
    """
    weights = {}
    for tok in index_terms(text):
        if len(tok) == 1:
            continue
        if all(CJK_RANGE[0] <= ord(ch) <= CJK_RANGE[1] for ch in tok):
            weight = 3  # adjacent CJK bigram / two-character clue word
        elif any(ch.isalpha() and ord(ch) < 128 for ch in tok):
            weight = 3  # Latin/digit word
        else:
            weight = 2
        if weight > weights.get(tok, 0):
            weights[tok] = weight
    return weights


@dataclass(frozen=True)
class QuerySpec:
    now: int
    station: str | None
    category: str | None
    exact: str
    weights: dict
    lost_at: int | None
    has_text: bool


def prepare_query(query, policy):
    checked_policy(policy)
    now = minute(query.get("now", policy["as_of"]), "now")
    station = query.get("station")
    if station is not None and station not in policy["stations"]:
        raise ValueError("unknown station")
    explicit_category = query.get("category")
    if explicit_category is not None and (
            not isinstance(explicit_category, str) or explicit_category not in CATEGORIES):
        raise ValueError("unknown type of item")
    field = query.get("text", "")
    has_text = isinstance(field, str) and bool(field.strip())
    exact = phrase(field) if has_text else ""
    weights = feature_weights(field) if has_text else {}
    category = explicit_category
    if category is None and has_text:
        category = detect_category(field)
    lost_at = query.get("lost_minute")
    if lost_at is not None:
        lost_at = minute(lost_at, "lost_minute")
        if lost_at > now:
            raise ValueError("lost time must be no later than the query time")
    return QuerySpec(now, station, category, exact, weights, lost_at, has_text)


def combine_score(spec, policy, opening, lost_at, doc_term_factors, exact_surface):
    """Apply the shared gate and scoring formula to one document's term map.

    ``doc_term_factors`` maps query-feature terms (or any term strings) to the
    accumulated field weight (title weighs twice, each keyword once).
    """
    matched = [term for term in spec.weights if term in doc_term_factors]
    if not matched:
        return None
    lag = opening - lost_at if lost_at is not None else 0
    if not 0 <= lag <= policy["max_location_gap"]:
        return None
    matched_weight = sum(spec.weights[term] for term in matched)
    query_weight = sum(spec.weights.values())
    coverage = matched_weight / query_weight if query_weight else 0
    if (coverage < policy["term_floor"]
            and len(matched) < GATE_MIN_MATCHED_TERMS
            and not exact_surface):
        return None
    score = sum(spec.weights[term] * doc_term_factors[term] for term in matched)
    if exact_surface:
        score += 5
    score -= lag // 10
    return score, sorted(matched), lag


def score_item(item, spec, policy):
    surfaces = [phrase(item.title), *(phrase(tag) for tag in item.tags)]
    doc_terms = {}
    for term in feature_weights(item.title):
        doc_terms[term] = doc_terms.get(term, 0) + 2  # title clue weighs twice
    for tag in item.tags:
        for term in feature_weights(tag):
            doc_terms[term] = doc_terms.get(term, 0) + 1
    return combine_score(spec, policy, item.opening, spec.lost_at, doc_terms,
                         spec.exact in surfaces)


def run_search(spec, records, policy):
    if not spec.weights and spec.station is None and spec.category is None:
        return {"items": [], "status": "need_public_description", "quarantined": 0}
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
        if not item.visible(spec.now, policy):
            continue
        if spec.station is not None and spec.station != item.station:
            continue
        if spec.category is not None and spec.category != item.category:
            continue
        match = score_item(item, spec, policy)
        if match is not None:
            score, sources, lag = match
            items.append({**item.public(), "search_evidence": sources,
                          "minutes_after_loss": lag if spec.lost_at is not None else None,
                          "score": score})
    items.sort(key=lambda item: (-item["score"], -item["found_minute"], item["id"]))
    return {"items": items[:12], "status": "results" if items else "no_public_match",
            "quarantined": malformed}


def evaluate(query, records, policy, context=None):
    spec = prepare_query(query, policy)
    return run_search(spec, records, policy)
