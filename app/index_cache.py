"""Bounded in-process search index for one published generation.

The durable inverted index lives in SQLite (``app.postings``) and every
generation is immutable once committed.  For the 20,000-bulletin SLA the hot
search path keeps a compact compiled view of the active generation in process:
term strings are interned as integer ids and per-document field weights are
precomputed, so repeated queries cost only a scan of small integer maps.

The cache keeps at most ``max_generations`` generations and never shares a
generation's structure with another generation: a request pins one generation
and reads only that generation's index, which is what keeps concurrent
publish/search versions from mixing.
"""
from collections import OrderedDict
from threading import Lock

from app.domain.bulletin import Bulletin
from app.postings import analyze_field
from app.releases import materialized


class DocIndex:
    __slots__ = ("id", "title", "station", "category", "desk", "opening",
                 "revision", "status", "term_factors", "surfaces")

    def __init__(self, item, term_factors, surfaces):
        self.id = item.key
        self.title = item.title
        self.station = item.station
        self.category = item.category
        self.desk = item.desk
        self.opening = item.opening
        self.revision = item.revision
        self.status = item.status
        # term id -> accumulated field weight (title +2, each keyword +1)
        self.term_factors = term_factors
        self.surfaces = surfaces


class GenerationIndex:
    __slots__ = ("generation", "vocab", "terms", "docs", "malformed")

    def __init__(self, generation, vocab, terms, docs, malformed):
        self.generation = generation
        self.vocab = vocab       # term string -> term id
        self.terms = terms       # term id -> term string
        self.docs = docs
        self.malformed = malformed


def build_generation_index(db, generation, policy):
    rows = materialized(db, generation)
    vocab = {}
    terms = []
    docs = []
    malformed = 0
    for _document_id, _sequence, body in rows:
        if body.get("kind") != "bulletin":
            continue
        try:
            item = Bulletin.parse(body, policy)
        except ValueError:
            malformed += 1
            continue
        factors = {}
        surfaces = []

        def add_fields(text, field_weight):
            surface, keys = analyze_field(text)
            surfaces.append(surface)
            for term in keys:
                term_id = vocab.get(term)
                if term_id is None:
                    term_id = len(terms)
                    vocab[term] = term_id
                    terms.append(term)
                factors[term_id] = factors.get(term_id, 0) + field_weight

        add_fields(item.title, 2)
        for tag in item.tags:
            add_fields(tag, 1)
        docs.append(DocIndex(item, factors, tuple(surfaces)))
    return GenerationIndex(generation, vocab, terms, docs, malformed)


def search_generation(index, spec, policy):
    query_terms = {}
    for term, weight in spec.weights.items():
        term_id = index.vocab.get(term)
        if term_id is not None:
            query_terms[term_id] = weight
    items = []
    retention = policy["retention_minutes"]
    for doc in index.docs:
        if doc.status != "listed" or not (doc.opening <= spec.now < doc.opening + retention):
            continue
        if spec.station is not None and spec.station != doc.station:
            continue
        if spec.category is not None and spec.category != doc.category:
            continue
        matched = [term_id for term_id in query_terms if term_id in doc.term_factors]
        if not matched:
            continue
        lag = doc.opening - spec.lost_at if spec.lost_at is not None else 0
        if not 0 <= lag <= policy["max_location_gap"]:
            continue
        matched_weight = sum(query_terms[term_id] for term_id in matched)
        query_weight = sum(spec.weights.values())
        coverage = matched_weight / query_weight if query_weight else 0
        exact_surface = spec.exact in doc.surfaces
        if (coverage < policy["term_floor"]
                and len(matched) < 2
                and not exact_surface):
            continue
        score = sum(query_terms[term_id] * doc.term_factors[term_id] for term_id in matched)
        if exact_surface:
            score += 5
        score -= lag // 10
        evidence = sorted(index.terms[term_id] for term_id in matched)
        items.append({"id": doc.id, "title": doc.title, "station": doc.station,
                      "category": doc.category, "desk": doc.desk, "found_minute": doc.opening,
                      "bulletin_revision": doc.revision, "search_evidence": evidence,
                      "minutes_after_loss": lag if spec.lost_at is not None else None,
                      "score": score})
    items.sort(key=lambda item: (-item["score"], -item["found_minute"], item["id"]))
    return {"items": items[:12], "status": "results" if items else "no_public_match",
            "quarantined": index.malformed}


class GenerationCache:
    """Thread-safe bounded LRU of compiled generation indexes.

    Cache hits take the short dict lock.  Cache misses are built under a
    single-flight build lock so concurrent searches for the same generation
    never compile several ~20k-document indexes at once (which would threaten
    the memory budget during publish/search concurrency).
    """

    def __init__(self, max_generations=2):
        self._entries = OrderedDict()
        self._lock = Lock()
        self._build_lock = Lock()
        self.max_generations = max_generations

    def get(self, db, generation, policy):
        with self._lock:
            index = self._entries.get(generation)
            if index is not None:
                self._entries.move_to_end(generation)
                return index
        with self._build_lock:
            with self._lock:
                index = self._entries.get(generation)
                if index is not None:
                    self._entries.move_to_end(generation)
                    return index
            index = build_generation_index(db, generation, policy)
            with self._lock:
                existing = self._entries.get(generation)
                if existing is not None:
                    return existing
                self._entries[generation] = index
                self._entries.move_to_end(generation)
                while len(self._entries) > self.max_generations:
                    self._entries.popitem(last=False)
                return index

    def drop(self, generation=None):
        with self._lock:
            if generation is None:
                self._entries.clear()
            else:
                self._entries.pop(generation, None)
