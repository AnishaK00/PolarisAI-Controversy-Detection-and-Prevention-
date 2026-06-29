"""Modular Reddit ingestion: query expansion → discovery → extraction."""

from backend.services.reddit.discovery import (
    discover_reddit_threads,
    merge_and_deduplicate_urls,
    select_top_k_results,
)
from backend.services.reddit.extraction import (
    build_normalized_thread_object,
    extract_threads_from_discovery,
    extract_comments_recursive,
    extract_post,
    fetch_reddit_json,
    scrape_html_fallback,
    to_json_url,
)
from backend.services.reddit.query_expansion import expand_claim_to_queries

__all__ = [
    "expand_claim_to_queries",
    "discover_reddit_threads",
    "merge_and_deduplicate_urls",
    "select_top_k_results",
    "to_json_url",
    "fetch_reddit_json",
    "extract_post",
    "extract_comments_recursive",
    "scrape_html_fallback",
    "build_normalized_thread_object",
    "extract_threads_from_discovery",
]
