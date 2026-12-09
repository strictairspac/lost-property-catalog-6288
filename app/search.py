from app.domain.contracts import DEMOS
from app.domain.engine import evaluate, prepare_query, run_search
from app.errors import BusinessError, Missing
from app.index_cache import search_generation
from app.jsoncodec import dump, load, object_value
from app.policies import get
from app.postings import candidate_ids, document_bodies
from app.releases import active


def context_for(actor, current, query):
    context = {"actor": actor.name, "role": actor.role,
               "revision": current["revision"], "generation": current["generation"]}
    if "minute" in query:
        context["minute"] = query["minute"]
    return context


def execute(query, rows, policy, context):
    query = object_value(query, "query")
    if sum(len(str(key)) for key in query) > 1500 or len(dump(query).encode("utf-8")) > 16000:
        raise BusinessError("Query exceeds its size limit")
    try:
        result = object_value(evaluate(query, rows, policy, context), "result")
        items = result.get("items")
        if not isinstance(items, list) or any(not isinstance(item, dict) or
             not isinstance(item.get("id"), str) or not item["id"] for item in items):
            raise BusinessError("Invalid item list returned by search")
        dump(result)
    except (ValueError, TypeError, KeyError, OverflowError) as error:
        raise BusinessError(str(error)[:300]) from error
    return result


def _validate_result(result):
    items = result.get("items")
    if not isinstance(items, list) or any(not isinstance(item, dict) or
         not isinstance(item.get("id"), str) or not item["id"] for item in items):
        raise BusinessError("Invalid item list returned by search")
    dump(result)


def live_search(db, query, actor, cache=None):
    query = object_value(query, "query")
    if sum(len(str(key)) for key in query) > 1500 or len(dump(query).encode("utf-8")) > 16000:
        raise BusinessError("Query exceeds its size limit")
    current = active(db)
    if current is None:
        raise Missing("Publish a catalog before searching")
    policy = get(db, current["revision"])
    try:
        # Pin one immutable generation for the whole request: the read
        # transaction's snapshot, the compiled index and the postings terms
        # all belong to ``current``, so a concurrent publish can never mix two
        # clue versions into one response.
        spec = prepare_query(query, policy)
        if not spec.weights and spec.station is None and spec.category is None:
            result = run_search(spec, [], policy)
        elif cache is not None:
            index = cache.get(db, current["generation"], policy)
            result = search_generation(index, spec, policy)
        else:
            document_ids = candidate_ids(db, current["generation"], list(spec.weights))
            records = [load(body) for body in document_bodies(db, current["generation"], document_ids)]
            result = run_search(spec, records, policy)
        _validate_result(result)
    except (ValueError, TypeError, KeyError, OverflowError) as error:
        raise BusinessError(str(error)[:300]) from error
    return {**result, "generation": current["generation"], "revision": current["revision"],
            "snapshot": current["checksum"]}


def validate_examples(rows, policy, actor, examples=None, current=None):
    current = current or {"revision": 0, "generation": 0}
    cases = examples if examples is not None else DEMOS
    if not isinstance(cases, (list, tuple)) or not 1 <= len(cases) <= 100:
        raise BusinessError("Supply 1–100 query examples")
    output = []
    for case in cases:
        if not isinstance(case, (list, tuple)) or len(case) != 2:
            raise BusinessError("Each example is [query, expected_top_id]")
        query, expected = case
        query = object_value(query, "example query")
        if expected is not None and not isinstance(expected, str):
            raise BusinessError("Expected item ID must be a string or null")
        result = execute(query, rows, policy, context_for(actor, current, query))
        actual = result["items"][0]["id"] if result["items"] else None
        output.append({"expected": expected, "actual": actual, "pass": actual == expected})
    return {"matched": sum(row["pass"] for row in output), "total": len(output), "cases": output}
