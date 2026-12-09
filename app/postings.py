from collections import Counter
from itertools import chain
import re
import unicodedata

TERM = re.compile(r"[^\W_]+", re.UNICODE)


def terms(value):
    normalized = unicodedata.normalize("NFKC", value).casefold()
    words = []
    for match in TERM.finditer(normalized):
        word = match.group()
        if any("\u3400" <= letter <= "\u9fff" for letter in word):
            words.extend(word)
            words.extend(a + b for a, b in zip(word, word[1:]))
        else:
            words.append(word[:60])
    return words


def analyze_field(value):
    """One normalization pass producing ``(phrase_surface, selective_keys)``.

    ``phrase_surface`` matches :func:`app.domain.bulletin.phrase` for valid
    strings (regex runs joined by spaces).  ``selective_keys`` is exactly the
    key set kept by :func:`app.domain.engine.feature_weights` (CJK adjacent
    bigrams and Latin/digit words; CJK unigrams and single letters dropped).
    Used by the compiled generation index to avoid three regex/NFKC passes per
    field during a cold build.
    """
    normalized = unicodedata.normalize("NFKC", value).casefold()
    runs = [match.group() for match in TERM.finditer(normalized)]
    surface = " ".join(runs)
    keys = set()
    for word in runs:
        if any("\u3400" <= letter <= "\u9fff" for letter in word):
            keys.update(a + b for a, b in zip(word, word[1:]))
        elif len(word) > 1:
            keys.add(word[:60])
    return surface, keys


def surface(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return list(chain.from_iterable(surface(element) for element in value[:100]))
    return []


def document_terms(record):
    # Only searchable surface fields are indexed. ACL, workflow state and metadata remain private.
    parts = {"text", "title", "name", "summary", "aliases", "tags", "keywords"}
    tokens = chain.from_iterable(terms(part) for key in sorted(parts & record.keys())
                                 for part in surface(record[key]))
    return Counter(token for token in tokens if token.strip())


def build(db, generation, previous, rows):
    if previous is not None:
        db.execute(
            "INSERT INTO postings(generation,term,document_id,frequency) "
            "SELECT ?,p.term,p.document_id,p.frequency FROM postings AS p "
            "JOIN release_documents AS old ON old.generation=p.generation AND old.document_id=p.document_id "
            "JOIN release_documents AS new ON new.generation=? AND new.document_id=p.document_id "
            "AND old.sequence=new.sequence AND old.body=new.body WHERE p.generation=?",
            (generation, generation, previous),
        )
        reused = {row[0] for row in db.execute(
            "SELECT new.document_id FROM release_documents AS new "
            "JOIN release_documents AS old USING(document_id,sequence,body) "
            "WHERE new.generation=? AND old.generation=?", (generation, previous))}
    else:
        reused = set()
    db.executemany(
        "INSERT INTO postings VALUES (?,?,?,?)",
        ((generation, term, doc, count) for doc, _, record in rows if doc not in reused
         for term, count in document_terms(record).items()),
    )


def lookup(db, generation, query):
    vocabulary = sorted(set(terms(query)))[:48]
    if not vocabulary:
        return []
    placeholders = ",".join("?" for _ in vocabulary)
    return [row[0] for row in db.execute(
        f"SELECT document_id FROM postings WHERE generation=? AND term IN ({placeholders}) "
        "GROUP BY document_id ORDER BY COUNT(*) DESC, SUM(frequency) DESC, document_id LIMIT 250",
        (generation, *vocabulary))]


def candidate_ids(db, generation, vocabulary):
    """All document ids carrying at least one selective query term.

    The result is a high-recall superset: the domain ranker applies the exact
    coverage gate and all business filters afterwards.  Terms are chunked so the
    query never depends on the SQLite variable-number limit.
    """
    vocabulary = list(dict.fromkeys(term for term in vocabulary if term))
    if not vocabulary:
        return []
    ids = []
    seen = set()
    for start in range(0, len(vocabulary), 400):
        chunk = vocabulary[start:start + 400]
        placeholders = ",".join("?" for _ in chunk)
        rows = db.execute(
            f"SELECT DISTINCT document_id FROM postings "
            f"WHERE generation=? AND term IN ({placeholders})",
            (generation, *chunk),
        ).fetchall()
        for row in rows:
            document_id = row[0]
            if document_id not in seen:
                seen.add(document_id)
                ids.append(document_id)
    return ids


def document_bodies(db, generation, document_ids):
    """Fetch stored snapshot bodies for the given ids in bounded chunks."""
    bodies = []
    for start in range(0, len(document_ids), 400):
        chunk = document_ids[start:start + 400]
        placeholders = ",".join("?" for _ in chunk)
        bodies.extend(row[0] for row in db.execute(
            "SELECT body FROM release_documents WHERE generation=? "
            f"AND document_id IN ({placeholders})",
            (generation, *chunk),
        ))
    return bodies
