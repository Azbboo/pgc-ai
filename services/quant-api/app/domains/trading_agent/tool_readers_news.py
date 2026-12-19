"""Read public material only. A retrieval timestamp is not a publication time."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC

from app.connectors.research_sources import extra_public_feeds, public_feeds
from app.connectors.research_sources.web_search import resolve_search_credentials, search_web_intel
from app.domains.market import sessions
from app.domains.trading_agent.archive_reads import _normalize_source_label, query_intel_raw_feed


async def search_live_catalysts(db, query: str, symbol: str | None = None, *, settings=None):
    query = str(query or "").strip()[:60]
    code = str(symbol or "")[:6]
    if not re.fullmatch(r"\d{6}", code):
        code = ""
    now = sessions.now_cn()
    day = now.date().isoformat()
    found = {}

    def add(title, source, stamp, snippet):
        if title and (title not in found or (stamp and not found[title]["published_at"])):
            found[title] = dict(
                title=title[:140],
                source_label=_normalize_source_label(source) or "公开资讯",
                published_at=stamp or "",
                snippet=str(snippet or "")[:240],
            )

    # Free feeds and the archive cannot rely on a search engine to tokenize a query.
    tokens = query.casefold().split()

    def matches(text):
        text = text.casefold()
        return bool(code and code in text) or bool(tokens and all(token in text for token in tokens))

    anchor = max(tokens, key=len, default="")
    for term in dict.fromkeys([anchor, code]):
        if not term:
            continue
        try:
            rows = await asyncio.to_thread(
                query_intel_raw_feed, db, q=term, limit=24 if len(tokens) > 1 else 6, read_only=True
            )
            for r in rows:
                if len(tokens) > 1 and term != code:
                    content = " ".join(
                        str(r.get(k) or "") for k in ("title", "summary", "symbols", "themes", "source_name")
                    )
                    if not matches(content):
                        continue
                add(r["title"], r.get("source_name"), r.get("published_at"), r.get("summary"))
        except Exception:
            continue
    jobs = [
        asyncio.to_thread(fn, day, timeout=5.0)
        for fn in (
            public_feeds.fetch_eastmoney_public_flash,
            public_feeds.fetch_cninfo_public_announcements,
            extra_public_feeds.fetch_eastmoney_reports,
        )
    ]
    try:
        creds = resolve_search_credentials(db, settings=settings)
        if creds.get("enabled", True) and (creds.get("bocha_api_key") or creds.get("tavily_api_key")):
            jobs.append(search_web_intel(query or code, trade_date=day, db=db, settings=settings))
    except Exception:
        pass
    results = await asyncio.gather(*(asyncio.wait_for(job, 5.0) for job in jobs), return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            continue
        web = isinstance(result, tuple)
        for row in result[0] if web else result:
            content = f"{row.title} {row.summary} {' '.join(row.symbols)}"
            if not web and not matches(content):
                continue
            stamp = row.release_utc
            if stamp and not stamp.tzinfo:
                stamp = stamp.replace(tzinfo=UTC)
            if stamp and stamp > now:
                continue
            add(
                row.title,
                "公开检索" if web else row.source_name,
                stamp.astimezone(sessions.CN).isoformat(timespec="minutes") if stamp else "",
                row.summary,
            )
    return {"sources": sorted(found.values(), key=lambda r: r["published_at"], reverse=True)[:12]}
