"""Public category clues used to keep category-only queries pure.

The search contract only knows the five canonical ``CATEGORIES`` keys, but
passengers type the Chinese public item types (and English synonyms) in a full
sentence.  A query that unambiguously names one category is constrained to that
category so that, for example, ``背包`` never returns an umbrella and
``雨伞`` never returns a bag.  Ambiguous queries (clues for several categories
of equal strength) are left unconstrained.
"""
from functools import lru_cache
from re import escape, search
from unicodedata import normalize

# Clue phrases are matched longest-first.  Single-character generic words are
# listed as fallbacks so short queries like ``包`` or ``伞`` still resolve.
CATEGORY_CLUES = {
    "bag": [
        "双肩背包", "双肩包", "通勤背包", "电脑双肩包", "运动健身包", "健身包",
        "帆布托特包", "托特包", "帆布包", "通勤包", "公文包", "手提公文包",
        "手提包", "手提袋", "斜挎小包", "斜挎包", "挎包", "腰包", "钱包",
        "手包", "购物袋", "布袋", "行李包", "旅行包", "拉杆旅行包", "拉杆箱",
        "行李箱", "背包", "书包", "袋子", "包",
        "backpack", "rucksack", "handbag", "briefcase", "holdall", "tote",
        "satchel", "luggage", "suitcase", "bag",
    ],
    "umbrella": [
        "折叠雨伞", "折叠伞", "长柄雨伞", "长柄伞", "自动开合伞", "自动伞",
        "遮阳伞", "太阳伞", "自动伞", "雨伞", "阳伞", "伞",
        "umbrella", "parasol",
    ],
    "clothing": [
        "防风外套", "长款风衣", "牛仔夹克", "针织毛衣", "针织衫", "羽绒服",
        "外套", "夹克", "风衣", "毛衣", "卫衣", "衬衫", "t恤", "牛仔裤",
        "裤子", "围巾", "手套", "帽子", "衣服", "服装",
        "clothing", "jacket", "coat", "sweater", "shirt", "scarf", "glove",
        "hat",
    ],
    "electronics": [
        "蓝牙耳机盒", "蓝牙耳机", "无线耳机", "有线耳机", "耳机", "充电宝",
        "移动电源", "平板电脑", "平板", "笔记本电脑", "笔记本", "电脑",
        "充电器", "充电线", "数据线", "相机", "智能手表", "手表", "手机",
        "电子设备", "电子产品",
        "electronics", "earbuds", "headphones", "phone", "mobile", "laptop",
        "tablet", "charger", "camera", "watch",
    ],
    "book": [
        "教材课本", "教科书", "课本", "教材", "笔记本", "记事本", "画册",
        "绘本", "工具书", "小说", "书籍", "图书", "书",
        "book", "notebook", "textbook", "magazine", "novel",
    ],
}

_ASCII_PATTERNS = {
    clue: r"(?<![a-z0-9])" + escape(clue) + r"(?![a-z0-9])"
    for clues in CATEGORY_CLUES.values() for clue in clues if clue.isascii()
}


@lru_cache(maxsize=4096)
def normalized(value):
    return normalize("NFKC", value).casefold()


@lru_cache(maxsize=4096)
def compact_text(value):
    """NFKC/casefold and remove whitespace so CJK substring clues survive spaces."""
    return "".join(normalized(value).split())


def detect_category(text):
    """Return the canonical category hinted by ``text`` or ``None``.

    The strongest clue is the longest matched phrase.  If two categories tie at
    the same maximum clue length the query is ambiguous and no filter is added.
    """
    if not isinstance(text, str) or not text.strip():
        return None
    norm = normalized(text)
    compact = compact_text(text)
    best_length = 0
    winners = set()
    for category, clues in CATEGORY_CLUES.items():
        for clue in clues:
            if clue.isascii():
                matched = search(_ASCII_PATTERNS[clue], norm) is not None
            else:
                matched = clue in compact
            if not matched:
                continue
            length = len(clue)
            if length > best_length:
                best_length = length
                winners = {category}
            elif length == best_length:
                winners.add(category)
    if len(winners) == 1:
        return next(iter(winners))
    return None
