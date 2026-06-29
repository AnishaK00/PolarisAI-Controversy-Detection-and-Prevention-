"""Stage 2: Reddit ingestion orchestrator (query expansion → discovery → JSON extraction)."""

from __future__ import annotations

import logging

from backend.services.reddit.discovery import (
    discover_reddit_threads,
    merge_and_deduplicate_urls,
    select_top_k_results,
)
from backend.services.reddit.extraction import extract_threads_from_discovery
from backend.services.reddit.query_expansion import expand_claim_to_queries
from models.schemas import (
    ClaimObject,
    CommentObject,
    IngestionThreadStatus,
    RedditIngestionResult,
    RedditThreadObject,
)
from utils.config import get_settings

logger = logging.getLogger(__name__)


def retrieve_threads(claim: ClaimObject) -> RedditIngestionResult:
    """
    High-precision Reddit ingestion with per-URL JSON debug log.
    Returns threads + ingestion_log (json_provided true/false per URL).
    """
    settings = get_settings()

    if settings["use_mock_reddit"]:
        logger.warning("USE_MOCK_REDDIT=true — mock data enabled")
        threads = _mock_threads(claim)[:2]
        log = [
            IngestionThreadStatus(
                url=t.url,
                json_url=f"{t.url}.json",
                json_provided=True,
                extraction_source="json",
                http_status=200,
                content_type="application/json",
                comments_extracted=len(t.comments),
                thread_title=t.title,
                subreddit=t.subreddit,
                error="",
            )
            for t in threads
        ]
        return RedditIngestionResult(threads=threads, ingestion_log=log)

    expanded_queries = expand_claim_to_queries(claim)
    if not expanded_queries:
        logger.error("Query expansion returned no queries")
        return RedditIngestionResult()

    raw_discovery = discover_reddit_threads(expanded_queries)
    merged = merge_and_deduplicate_urls(raw_discovery)
    selected = select_top_k_results(merged, k_max=2, k_min=0)

    if not selected:
        logger.error("Discovery found no Reddit URLs")
        return RedditIngestionResult()

    threads, ingestion_log = extract_threads_from_discovery(selected)

    if not threads:
        logger.error("JSON ext        uvicorn backend.main:app --reload --port 8000        uvicorn backend.main:app --reload --port 8000        uvicorn backend.main:app --reload --port 8000raction: 0/%d threads succeeded", len(selected))

    return RedditIngestionResult(threads=threads, ingestion_log=ingestion_log)


def _mock_threads(claim: ClaimObject) -> list[RedditThreadObject]:
    claim_text = claim.claim
    templates = [
        ("technology", f"I strongly agree that {claim_text} — we're already seeing this happen."),
        ("programming", f"Completely disagree. {claim_text} is overblown fear-mongering."),
    ]
    threads: list[RedditThreadObject] = []
    for i, (sub, body) in enumerate(templates):
        thread_url = f"https://www.reddit.com/r/{sub}/comments/mock{i}/discussion"
        threads.append(
            RedditThreadObject(
                thread_id=f"mock_{i}",
                subreddit=sub,
                title=f"Discussion: {claim_text[:60]}",
                url=thread_url,
                comments=[
                    CommentObject(text=body, upvotes=127, subreddit=sub, url=thread_url),
                ],
            )
        )
    return threads
