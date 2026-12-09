"""Deterministic 20,000-bulletin scale fixture for the three stations.

The generator mirrors the operational shape from the task: three stations,
five public categories, and public clue fields carrying item type, colour and
damage location.  One bulletin carries a deliberately unique clue combination
(``雾蓝色菱格双肩包`` / ``侧袋撕裂``) so a full-sentence passenger query must
surface it in the first twelve results.
"""
import random

from app.access import Actor

SCALE_RECORDS = 20_000
SEED = 20261209
SCALE_PUBLISHER = Actor("scale-publisher", "publisher")
SCALE_VIEWER = Actor("scale-viewer", "viewer")

STATIONS = ("north", "central", "east")
DESKS = {
    "north": ("N-01", "N-02", "N-03"),
    "central": ("C-10", "C-11"),
    "east": ("E-02", "E-03"),
}

POOLS = {
    "bag": {
        "cat_word": "背包",
        "types": ["双肩背包", "通勤背包", "帆布托特包", "手提公文包", "斜挎小包",
                  "拉杆旅行包", "电脑双肩包", "运动健身包"],
        "colors": ["藏蓝色", "黑色", "酒红色", "米白色", "卡其色", "深灰色", "墨绿色"],
        "damages": ["侧面有破洞", "拉链头损坏", "肩带开线", "底部磨损起毛",
                    "包身划痕", "提手断裂"],
    },
    "umbrella": {
        "cat_word": "雨伞",
        "types": ["折叠雨伞", "长柄雨伞", "遮阳伞", "自动开合伞"],
        "colors": ["天蓝色", "墨绿色", "深红色", "米黄色", "藏青色"],
        "damages": ["伞骨断裂", "伞面有破洞", "手柄松动", "伞套遗失", "伞尖磨损"],
    },
    "clothing": {
        "cat_word": "外套",
        "types": ["防风外套", "针织毛衣", "牛仔夹克", "长款风衣"],
        "colors": ["黑色", "卡其色", "灰色", "藏蓝色"],
        "damages": ["袖口磨损", "纽扣脱落", "拉链损坏", "衬里开裂"],
    },
    "electronics": {
        "cat_word": "耳机",
        "types": ["蓝牙耳机盒", "充电宝", "平板电脑", "有线耳机", "智能手表"],
        "colors": ["白色", "黑色", "银色", "深空灰"],
        "damages": ["外壳划痕", "充电口松动", "屏幕裂纹", "按键失灵"],
    },
    "book": {
        "cat_word": "书",
        "types": ["教材课本", "笔记本", "画册", "工具书", "小说"],
        "colors": ["蓝色", "绿色", "红色", "黄色"],
        "damages": ["封面折角", "页边破损", "书脊开裂", "扉页涂鸦"],
    },
}
CATEGORIES = tuple(POOLS)

TARGET_ID = "BP-SCALE-TARGET-001"
TARGET_RECORD = {
    "id": TARGET_ID,
    "kind": "bulletin",
    "title": "雾蓝色菱格双肩包",
    "keywords": ["背包", "双肩包", "雾蓝色", "菱格纹", "侧袋撕裂"],
    "category": "bag",
    "station": "north",
    "found_minute": 482,
    "desk": "N-03",
    "revision": 1,
    "status": "listed",
    # Privileged owner-only proof must never be indexed or returned.
    "proof": {"decoration": "sewn copper moon", "inside": "pocket timetable"},
}

# A natural full sentence that reuses every public clue of TARGET_RECORD.
SENTENCE_QUERY = {
    "text": "我今天在北门站捡到一只雾蓝色菱格双肩包，它的侧袋有一处撕裂，请问是谁遗失的",
    "now": 540,
}
SENTENCE_QUERY_WITH_TIME = {
    "text": "北门站捡到的雾蓝色菱格双肩包，侧袋撕裂",
    "station": "north",
    "lost_minute": 480,
    "now": 540,
}
BAG_CATEGORY_QUERY = {"text": "背包", "now": 540}
UMBRELLA_CATEGORY_QUERY = {"text": "雨伞", "now": 540}
SECRET_PROOF_QUERY = {"text": "sewn copper moon", "station": "north", "now": 540}


def scale_events(count=SCALE_RECORDS, seed=SEED, include_target=True):
    """Return ingest events for ``count`` noise bulletins plus the target."""
    rng = random.Random(seed)
    events = []
    for i in range(1, count + 1):
        category = CATEGORIES[i % len(CATEGORIES)]
        pool = POOLS[category]
        station = STATIONS[rng.randrange(len(STATIONS))]
        item_type = rng.choice(pool["types"])
        color = rng.choice(pool["colors"])
        damage = rng.choice(pool["damages"])
        record = {
            "id": f"CN-{i:05d}",
            "kind": "bulletin",
            "title": f"{color}{item_type}",
            "keywords": [pool["cat_word"], item_type, color, damage],
            "category": category,
            "station": station,
            "found_minute": rng.randint(300, 530),
            "desk": rng.choice(DESKS[station]),
            "revision": 1,
            "status": "listed",
            "proof": {"decoration": f"private decoration {i}",
                      "inside": f"private inside {i}"},
        }
        events.append({"id": record["id"], "sequence": 1, "record": record})
    if include_target:
        events.append({"id": TARGET_ID, "sequence": 1, "record": dict(TARGET_RECORD)})
    return events


def load_scale_catalog(service, count=SCALE_RECORDS, batch_size=2000, seed=SEED):
    """Seed the demo policy, ingest the scale events in batches and publish."""
    seeded = service.seed()
    generation = seeded["generation"]
    events = scale_events(count=count, seed=seed)
    ingested = 0
    for start in range(0, len(events), batch_size):
        batch = events[start:start + batch_size]
        output = service.edit(SCALE_PUBLISHER, "ingest", {"events": batch},
                              f"scale-ingest-{seed}-{start // batch_size}")
        ingested += len(output["accepted"])
    published = service.edit(
        SCALE_PUBLISHER, "publish",
        {"revision": seeded["revision"], "expected_generation": generation},
        f"scale-publish-{seed}",
    )
    return {"records": count + 1, "ingested": ingested,
            "generation": published["generation"], "revision": published["revision"]}
