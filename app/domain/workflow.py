import re

from .bulletin import Bulletin, checked_policy, minute, phrase, proof_match


def row_for(records, key, kind):
    row = next((row for row in records if row["id"] == key and row.get("kind") == kind), None)
    if row is None:
        raise ValueError(f"unknown {kind}")
    return row


def verify_revision(row, payload, field):
    revision = payload.get(field)
    if type(revision) is not int or revision != row.get("revision"):
        raise ValueError(f"stale {field}; reload the latest record")


def claim(payload, records, policy, context):
    row = row_for(records, payload.get("bulletin_id"), "bulletin")
    verify_revision(row, payload, "bulletin_revision")
    item = Bulletin.parse(row, policy)
    now = minute(payload.get("minute"), "minute")
    key = payload.get("claim_id")
    if not isinstance(key, str) or not re.fullmatch(r"RK-[0-9]{3,10}", key):
        raise ValueError("invalid claim identifier")
    if any(record["id"] == key for record in records):
        raise ValueError("claim identifier already exists")
    if not item.visible(now, policy):
        raise ValueError("bulletin is no longer open")
    for active in records:
        if active.get("kind") != "claim" or active.get("bulletin_id") != item.key:
            continue
        if active.get("bulletin_revision") != item.revision or active.get("state") != "verified":
            continue
        deadline = minute(active.get("opened_minute"), "opened_minute") + policy["claim_age_minutes"]
        if now < deadline:
            raise ValueError("a verified claim is awaiting desk handover")
    if not proof_match(row.get("proof"), payload.get("proof")):
        return {"response": {"status": "not_verified", "claim_id": key}}
    verified = {"id": key, "kind": "claim", "bulletin_id": item.key, "bulletin_revision": item.revision,
                "claimant": context["actor"], "state": "verified", "revision": 1, "checked": ["decoration", "inside"],
                "opened_minute": now, "history": []}
    return {"changes": [verified], "response": {"status": "verified", "claim_id": key, "desk": item.desk}}


def handover(command, payload, records, policy, context):
    if context["role"] != "publisher":
        raise ValueError("desk handover requires a publisher")
    review = row_for(records, payload.get("claim_id"), "claim")
    row = row_for(records, review["bulletin_id"], "bulletin")
    verify_revision(row, payload, "bulletin_revision")
    verify_revision(review, payload, "claim_revision")
    item = Bulletin.parse(row, policy)
    now = minute(payload.get("minute"), "minute")
    if payload.get("desk") != item.desk:
        raise ValueError("claim receipt belongs to a different service desk")
    if command == "complete_handover":
        if review["state"] != "verified" or item.revision != review["bulletin_revision"]:
            raise ValueError("claim is no longer valid for the published notice")
        if not item.visible(now, policy) or not review["opened_minute"] <= now < review["opened_minute"] + policy["claim_age_minutes"]:
            raise ValueError("claim or bulletin expired")
        bulletin_state, claim_state = "redeemed", "released"
    else:
        if review["state"] != "released" or item.status != "redeemed" or row.get("claim_id") != review["id"]:
            raise ValueError("only a completed current handover can be undone")
        if not row["handover_minute"] <= now < item.opening + policy["retention_minutes"]:
            raise ValueError("reopening is outside retention time")
        if payload.get("inventory_confirmed") is not True:
            raise ValueError("confirm that the item remains at the desk")
        bulletin_state, claim_state = "listed", "retracted"
    receipt = phrase(payload.get("desk_note"), 160)
    if len(receipt) < 8:
        raise ValueError("desk note must identify the physical check")
    entry = {"actor": context["actor"], "minute": now, "event": claim_state, "desk_note": receipt}
    bulletin = {**row, "status": bulletin_state, "revision": item.revision + 1,
                "claim_id": review["id"], "handover_minute": now}
    updated_claim = {**review, "state": claim_state, "revision": review["revision"] + 1,
                     "history": [*review["history"], entry]}
    return {"changes": [bulletin, updated_claim], "response": {"claim_id": review["id"], "bulletin_id": item.key,
                                                             "status": claim_state, "desk": item.desk}}


def revise(payload, records, policy):
    row = row_for(records, payload.get("bulletin_id"), "bulletin")
    verify_revision(row, payload, "bulletin_revision")
    if row.get("status") != "listed":
        raise ValueError("withdrawn or redeemed notices cannot be edited")
    revision = row["revision"] + 1
    replacement = {**row, "title": payload.get("title"), "desk": payload.get("desk"), "revision": revision}
    bulletin = Bulletin.parse(replacement, policy)
    return {"changes": [replacement], "response": bulletin.public()}


def apply(command, payload, records, policy, context):
    checked_policy(policy)
    if command == "submit_claim":
        return claim(payload, records, policy, context)
    if command in {"complete_handover", "reopen_bulletin"}:
        return handover(command, payload, records, policy, context)
    if command == "revise_public_notice":
        return revise(payload, records, policy)
    raise ValueError("unknown bulletin desk command")
