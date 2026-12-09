from dataclasses import dataclass
from hmac import compare_digest
import math
import re
from unicodedata import normalize


TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
PROOF_FIELDS = ("decoration", "inside")
CATEGORIES = {"bag", "umbrella", "clothing", "electronics", "book"}
STATUSES = {"listed", "redeemed", "withdrawn"}


def phrase(value, limit=150):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("invalid bulletin text")
    return " ".join(TOKEN.findall(normalize("NFKC", value).casefold()))


def minute(value, name):
    if type(value) is not int or not 0 <= value <= 60_000_000:
        raise ValueError(f"{name} must be a nonnegative service minute")
    return value


def checked_policy(policy):
    for name in ("retention_minutes", "claim_age_minutes", "max_location_gap", "as_of"):
        minute(policy.get(name), name)
    stations = policy.get("stations")
    if not isinstance(stations, list) or not stations or any(not isinstance(station, str) or not station for station in stations):
        raise ValueError("station policy must list valid stations")
    floor = policy.get("term_floor")
    if type(floor) not in (int, float) or not math.isfinite(floor) or not 0 < floor <= 1:
        raise ValueError("term floor must be between zero and one")
    return policy


@dataclass(frozen=True)
class Bulletin:
    key: str
    title: str
    tags: tuple
    category: str
    station: str
    desk: str
    opening: int
    revision: int
    status: str

    @classmethod
    def parse(cls, row, policy):
        title = row.get("title")
        tags = row.get("keywords")
        if not phrase(title) or not isinstance(tags, list) or len(tags) > 15 or any(not phrase(tag) for tag in tags):
            raise ValueError("invalid public title or keywords")
        category = row.get("category")
        station = row.get("station")
        status = row.get("status")
        desk = row.get("desk")
        revision = row.get("revision")
        if not isinstance(category, str) or category not in CATEGORIES or station not in policy["stations"]:
            raise ValueError("invalid station or category")
        if not isinstance(status, str) or status not in STATUSES or type(revision) is not int or revision < 1:
            raise ValueError("invalid bulletin state or revision")
        if not isinstance(desk, str) or not re.fullmatch(r"[A-Z]-[0-9]{2}", desk):
            raise ValueError("invalid service desk")
        opening = minute(row.get("found_minute"), "found_minute")
        return cls(row["id"], title, tuple(tags), category, station, desk, opening, revision, status)

    def visible(self, now, policy):
        return self.status == "listed" and self.opening <= now < self.opening + policy["retention_minutes"]

    def public(self):
        return {"id": self.key, "title": self.title, "station": self.station, "category": self.category,
                "desk": self.desk, "found_minute": self.opening, "bulletin_revision": self.revision}


def proof_match(expected, provided):
    if not isinstance(expected, dict) or set(expected) != set(PROOF_FIELDS):
        return False
    if not isinstance(provided, dict) or set(provided) != set(PROOF_FIELDS):
        raise ValueError("enter both ownership answers")
    correct = []
    for field in PROOF_FIELDS:
        answer = phrase(provided[field], 80).encode()
        truth = phrase(expected[field], 80).encode()
        correct.append(compare_digest(answer, truth))
    return all(correct)
