"""Shared account policy for community ingestion and pre-pagination OLTP reads."""

SYSTEM_AGGREGATOR_AUTHORS = frozenset({
    "淘股吧人气热榜", "股吧高赞帖", "淘股吧精华作者", "社区精华", "公社研选", "公社小助手",
    "东财人气榜", "人气榜", "淘股吧人气榜", "东方财富人气榜",
})
_SUFFIXES = ("资讯", "资讯号", "小秘书", "公告", "快讯", "官方", "早报", "晚报", "人气热榜", "高赞帖")
_MARKERS = ("AI推演",)
# Python whitespace through IDEOGRAPHIC SPACE (U+3000), including control separators.
_TRIM_CHARS = "".join(chr(i) for i in range(0x3001) if chr(i).isspace() and i not in (9, 10, 13))


def is_automated_kol_account(
    author_name: str, platform: str | None = None, author_id: str | None = None,
) -> bool:
    """Names carry the same system labels across feeds. Live IDs are opaque hashes."""
    name = str(author_name or "").strip()
    return (
        not name or name in SYSTEM_AGGREGATOR_AUTHORS or name.endswith(_SUFFIXES)
        or any(marker in name for marker in _MARKERS)
    )


def _human_sql(column: str) -> str:
    # Only module constants enter the SQL. Use the same labels in PostgreSQL and DuckDB.
    # TRIM defaults differ across engines. Match str.strip(), including Unicode spaces.
    name = f"coalesce({column}, '')"
    for char in (9, 10, 13):
        name = f"replace({name}, chr({char}), ' ')"
    name = f"trim({name}, '{_TRIM_CHARS}')"
    exact = ", ".join(f"'{s}'" for s in sorted(SYSTEM_AGGREGATOR_AUTHORS))
    predicates = [f"{name} <> ''", f"{name} NOT IN ({exact})"]
    predicates.extend(f"{name} NOT LIKE '%{s}'" for s in _SUFFIXES)
    predicates.extend(f"{name} NOT LIKE '%{s}%'" for s in _MARKERS)
    return " AND ".join(predicates)


HUMAN_AUTHOR = _human_sql("display_name")
# Check both the historical byline and the linked profile, including renamed accounts.
HUMAN_ID = f"NOT EXISTS (SELECT 1 FROM kol_authors a WHERE a.author_id = stock_kol_reviews.author_id AND NOT ({HUMAN_AUTHOR}))"
HUMAN_REVIEW = f"({_human_sql('author_name')} AND {HUMAN_ID})"
VISIBLE_REVIEW = f"(is_ai_simulated OR {HUMAN_REVIEW})"
