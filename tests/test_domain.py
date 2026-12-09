from unittest import TestCase

from app.domain.contracts import DEMOS, MAIN_QUERY, POLICY, RECORDS
from app.domain.engine import evaluate
from app.domain.workflow import apply


PUBLISHER = {"actor": "desk-song", "role": "publisher", "generation": 1}
VIEWER = {"actor": "visitor-lin", "role": "viewer", "generation": 1}
HANDOVER = {"claim_id": "RK-132", "bulletin_revision": 1, "claim_revision": 1, "minute": 540,
            "desk": "N-03", "desk_note": "Desk confirmed pickup"}


def replace(rows, changes):
    merged = {row["id"]: row for row in rows}
    merged.update({row["id"]: row for row in changes})
    return list(merged.values())


class LostPropertyTests(TestCase):
    def test_expected_public_searches(self):
        for query, expected in DEMOS:
            with self.subTest(query=query):
                result = evaluate(query, RECORDS, POLICY, VIEWER)
                self.assertEqual(next((row["id"] for row in result["items"]), None), expected)

    def test_privileged_descriptors_never_in_search_payload(self):
        result = evaluate(MAIN_QUERY, RECORDS, POLICY, VIEWER)
        self.assertNotIn("proof", result["items"][0])
        self.assertNotIn("copper", str(result))
        self.assertNotIn("visitor-mo", str(result))

    def test_malformed_opening_quarantines_only_bad_row(self):
        broken = {**RECORDS[0], "found_minute": True}
        result = evaluate(MAIN_QUERY, replace(RECORDS, [broken]), POLICY, VIEWER)
        self.assertEqual(result["quarantined"], 1)
        self.assertEqual(result["items"][0]["id"], "BP-118")

    def test_delayed_handover_cannot_use_expired_claim(self):
        with self.assertRaisesRegex(ValueError, "expired"):
            apply("complete_handover", {**HANDOVER, "minute": 630}, RECORDS, POLICY, PUBLISHER)

    def test_handover_publication_removes_exact_bulletin(self):
        changed = apply("complete_handover", HANDOVER, RECORDS, POLICY, PUBLISHER)
        rows = replace(RECORDS, changed["changes"])
        self.assertEqual(changed["response"]["status"], "released")
        result = evaluate(MAIN_QUERY, rows, POLICY, VIEWER)
        self.assertEqual([row["id"] for row in result["items"]], ["BP-118"])

    def test_reopen_requires_current_revision_and_physical_confirmation(self):
        changed = apply("complete_handover", HANDOVER, RECORDS, POLICY, PUBLISHER)
        rows = replace(RECORDS, changed["changes"])
        payload = {**HANDOVER, "bulletin_revision": 2, "claim_revision": 2, "minute": 544}
        with self.assertRaisesRegex(ValueError, "confirm"):
            apply("reopen_bulletin", payload, rows, POLICY, PUBLISHER)
        result = apply("reopen_bulletin", {**payload, "inventory_confirmed": True}, rows, POLICY, PUBLISHER)
        reopened = replace(rows, result["changes"])
        answer = evaluate(MAIN_QUERY, reopened, POLICY, VIEWER)
        self.assertEqual(answer["items"][0]["bulletin_revision"], 3)
        self.assertEqual(result["changes"][1]["state"], "retracted")

    def test_wrong_proof_returns_no_partial_hints(self):
        submission = {"bulletin_id": "BP-118", "bulletin_revision": 1, "claim_id": "RK-202", "minute": 550,
                      "proof": {"decoration": "green tree patch", "inside": "two blue ribbons"}}
        result = apply("submit_claim", submission, RECORDS, POLICY, VIEWER)
        self.assertEqual(result, {"response": {"status": "not_verified", "claim_id": "RK-202"}})

    def test_revising_notice_revokes_previous_claim_by_generation(self):
        notice = {"bulletin_id": "BP-104", "bulletin_revision": 1, "title": "Navy bag with clasp", "desk": "N-04"}
        changed = apply("revise_public_notice", notice, RECORDS, POLICY, PUBLISHER)
        rows = replace(RECORDS, changed["changes"])
        with self.assertRaisesRegex(ValueError, "no longer valid"):
            apply("complete_handover", {**HANDOVER, "bulletin_revision": 2, "desk": "N-04"}, rows, POLICY, PUBLISHER)

    def test_an_active_claim_blocks_parallel_handover_attempt(self):
        payload = {"bulletin_id": "BP-104", "bulletin_revision": 1, "claim_id": "RK-204", "minute": 510,
                   "proof": RECORDS[0]["proof"]}
        with self.assertRaisesRegex(ValueError, "awaiting"):
            apply("submit_claim", payload, RECORDS, POLICY, VIEWER)
