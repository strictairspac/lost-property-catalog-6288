PROFILE = {
    "title": "砾港客运·失物公告增量台",
    "summary": "砾港客运 12 名问询和值班人员每天按站点导入乘客遗失物。过去在共享表登记，已领回的通勤袋晚一班才撤下，普通查询还可能看到用于验明物主的特殊标记。站务需要按公告日龄查找可认领物品，并在交还取消时及时补发。",
    "direction": "失物增量索引、交还撤单与重开",
    "object": "客运站失物公告及经核验的认领回执",
    "outcome": "仅含公开线索的失物检索及随实物交还即时撤发的领回凭证",
    "workflow": [
        "07:40 向站务公布北门与总站的公开线索和接收分钟。",
        "08:05 乘客搜索 navy bag，按站点和遗落时段验证候选。",
        "08:10 乘客提交两项仅物主知晓的凭据，由问询员核对回执。",
        "08:40 柜台复核现场交还，核销 RK-132 后不再返回 BP-104。",
        "09:00 对签领被误录的公告填写复核记录，由值班主管重开。",
        "09:15 索引增量更新后重跑检索，查看同站其他公告是否仍可见。",
    ],
}

RECORDS = [
    {"id": "BP-104", "kind": "bulletin", "title": "Navy commuter bag", "keywords": ["backpack", "navy bag"],
     "category": "bag", "station": "north", "found_minute": 481, "desk": "N-03", "revision": 1,
     "status": "listed", "proof": {"decoration": "sewn copper moon", "inside": "pocket timetable"}},
    {"id": "BP-118", "kind": "bulletin", "title": "Canvas commuter bag", "keywords": ["backpack", "canvas bag"],
     "category": "bag", "station": "north", "found_minute": 469, "desk": "N-03", "revision": 1,
     "status": "listed", "proof": {"decoration": "green tree patch", "inside": "two red ribbons"}},
    {"id": "BP-207", "kind": "bulletin", "title": "Blue foldable umbrella", "keywords": ["rain umbrella", "blue umbrella"],
     "category": "umbrella", "station": "central", "found_minute": 504, "desk": "C-10", "revision": 1,
     "status": "listed", "proof": {"decoration": "round brass handle", "inside": "white seam"}},
    {"id": "BP-212", "kind": "bulletin", "title": "Navy sports bag", "keywords": ["sports bag", "gym holdall"],
     "category": "bag", "station": "east", "found_minute": 507, "desk": "E-02", "revision": 2,
     "status": "withdrawn", "proof": {"decoration": "lilac nick", "inside": "faded patch"}},
    {"id": "RK-132", "kind": "claim", "bulletin_id": "BP-104", "bulletin_revision": 1, "state": "verified",
     "claimant": "visitor-mo", "revision": 1, "checked": ["decoration", "inside"], "opened_minute": 510,
     "history": []},
]

POLICY = {"stations": ["north", "central", "east"], "retention_minutes": 2880, "claim_age_minutes": 120,
          "max_location_gap": 240, "as_of": 540, "term_floor": 0.5}
OTHER_POLICY = {**POLICY, "retention_minutes": 4320}
MAIN_QUERY = {"text": "navy bag", "station": "north", "lost_minute": 460, "now": 540}
DEMOS = [
    (MAIN_QUERY, "BP-104"),
    ({"text": "umbrella", "station": "central", "lost_minute": 504}, "BP-207"),
    ({"text": "sports bag", "station": "east"}, None),
    ({"text": "sewn copper moon", "station": "north"}, None),
    ({"text": "backpack", "station": "north", "now": 3510}, None),
]
COMMANDS = {
    "submit_claim": "提交站务收件时约定的两个物主线索，返回认领状态。",
    "complete_handover": "值班主管确认现场已交还，撤下公告并核销认领单。",
    "reopen_bulletin": "登记误交还复核，失物仍在原柜时重新发布公告。",
    "revise_public_notice": "按公告基准版本更新公开存放台和标题，旧认领须重新核验。",
}
VIEWER_COMMANDS = {"submit_claim"}
PUBLISHER_COMMANDS = {"complete_handover", "reopen_bulletin"}
