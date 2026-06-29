"""Layer 1: Multi-query Reddit thread discovery via Tavily or Google fallback."""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import requests

from utils.config import get_settings

logger = logging.getLogger(__name__)

TAVILY_API_URL = "https://api.tavily.com/search"
REDDIT_POST_PATTERN = re.compile(
    r"https?://(?:www\.|old\.)?reddit\.com/r/([^/]+)/comments/([a-z0-9]+)",
    re.IGNORECASE,
)

# Stable per-query discovery cache (session lifetime)
_DISCOVERY_CACHE: dict[str, list[dict[str, str]]] = {}


def _request_headers() -> dict[str, str]:
    settings = get_settings()
    return {
        "User-Agent": str(settings["request_user_agent"]),
        "Accept": "application/json,text/html",
        "Accept-Language": "en-US,en;q=0.9",
    }


def _normalize_reddit_url(url: str) -> str | None:
    url = url.strip().split("?")[0].rstrip("/")
    match = REDDIT_POST_PATTERN.search(url)
    if not match:
        return None
    subreddit, post_id = match.group(1), match.group(2)
    return f"https://www.reddit.com/r/{subreddit}/comments/{post_id}"


def _parse_subreddit(url: str) -> str:
    match = REDDIT_POST_PATTERN.search(url)
    return match.group(1) if match else "unknown"


def _post_id(url: str) -> str:
    match = REDDIT_POST_PATTERN.search(url)
    return match.group(2) if match else url


def _search_tavily(query: str) -> list[dict[str, str]]:
    settings = get_settings()
    api_key = str(settings["tavily_api_key"])
    if not api_key:
        return []

    payload = {
        "api_key": api_key,
        "query": f"site:reddit.com {query}",
        "search_depth": "basic",
        "max_results": 5,
        "include_domains": ["reddit.com", "www.reddit.com", "old.reddit.com"],
    }

    try:
        response = requests.post(
            TAVILY_API_URL,
            json=payload,
            headers=_request_headers(),
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
    except requests.RequestException as exc:
        logger.warning("Tavily search failed for '%s': %s", query[:60], exc)
        return []

    results: list[dict[str, str]] = []
    for rank, item in enumerate(data.get("results", [])):
        url = _normalize_reddit_url(str(item.get("url", "")))
        if not url:
            continue
        snippet = str(item.get("content", "") or item.get("snippet", "") or "")
        results.append({
            "url": url,
            "tavily_snippet": snippet,
            "source_query": query,
            "search_rank": str(rank),
        })
    return results


def _search_google_fallback(query: str) -> list[dict[str, str]]:
    """HTML Google search fallback when Tavily is unavailable."""
    search_q = f"site:reddit.com {query}"
    params = {"q": search_q, "num": 5, "hl": "en"}
    results: list[dict[str, str]] = []

    try:
        response = requests.get(
            "https://www.google.com/search",
            params=params,
            headers=_request_headers(),
            timeout=20,
        )
        response.raise_for_status()
        html = response.text
    except requests.RequestException as exc:
        logger.warning("Google fallback search failed for '%s': %s", query[:60], exc)
        return results

    url_matches = re.findall(r"https?://(?:www\.|old\.)?reddit\.com/r/[^\"'\s<>]+", html)
    seen: set[str] = set()
    for rank, raw_url in enumerate(url_matches):
        url = _normalize_reddit_url(raw_url)
        if not url or url in seen:
            continue
        seen.add(url)
        results.append({
            "url": url,
            "tavily_snippet": "",
            "source_query": query,
            "search_rank": str(rank),
        })
        if len(results) >= 5:
            break

    return results


def _cached_search(query: str) -> list[dict[str, str]]:
    """Return cached Tavily/Google results for stable repeated runs."""
    cache_key = query.strip().lower()
    if cache_key in _DISCOVERY_CACHE:
        logger.debug("Discovery cache hit for '%s'", query[:50])
        return _DISCOVERY_CACHE[cache_key]

    batch = _search_tavily(query)
    if not batch:
        batch = _search_google_fallback(query)

    _DISCOVERY_CACHE[cache_key] = batch
    return batch


def discover_reddit_threads(expanded_queries: list[str]) -> list[dict[str, str]]:
    """
    Run discovery for EACH expanded query; merge raw results.
    Results are cached per query string for stability.
    """
    settings = get_settings()
    delay_min = float(settings["reddit_request_delay_min"])
    all_results: list[dict[str, str]] = []

    for i, query in enumerate(expanded_queries):
        if i > 0:
            time.sleep(delay_min)

        batch = _cached_search(query)
        all_results.extend(batch)
        logger.debug("Discovery query '%s' → %d URLs", query[:50], len(batch))

    logger.info(
        "Discovery collected %d raw URLs from %d queries (cached)",
        len(all_results),
        len(expanded_queries),
    )
    return all_results


def merge_and_deduplicate_urls(results: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Deduplicate by post ID; preserve best relevance rank."""
    by_post: dict[str, dict[str, Any]] = {}

    for item in results:
        url = _normalize_reddit_url(str(item.get("url", "")))
        if not url:
            continue

        post_id = _post_id(url)
        snippet = str(item.get("tavily_snippet", "") or "")
        subreddit = _parse_subreddit(url)
        source_query = str(item.get("source_query", ""))
        search_rank = int(item.get("search_rank", 99) or 99)

        if post_id not in by_post:
            by_post[post_id] = {
                "url": url,
                "tavily_snippet": snippet,
                "subreddit": subreddit,
                "post_id": post_id,
                "source_queries": [source_query] if source_query else [],
                "best_rank": search_rank,
                "hit_count": 1,
            }
        else:
            existing = by_post[post_id]
            existing["hit_count"] += 1
            existing["best_rank"] = min(existing["best_rank"], search_rank)
            if source_query and source_query not in existing["source_queries"]:
                existing["source_queries"].append(source_query)
            if snippet and len(snippet) > len(existing.get("tavily_snippet", "")):
                existing["tavily_snippet"] = snippet

    merged = list(by_post.values())
    logger.info("After dedup: %d unique Reddit posts", len(merged))
    return merged


def _relevance_score(item: dict[str, Any]) -> float:
    """
    Deterministic relevance ranking (never random).
    Lower search rank + more cross-query hits = higher score.
    """
    rank = int(item.get("best_rank", 99))
    hits = int(item.get("hit_count", 1))
    return (100 - rank) + (hits * 5)


def select_top_k_results(
    results: list[dict[str, Any]],
    k_min: int | None = None,
    k_max: int | None = None,
) -> list[dict[str, str]]:
    """
    Select TOP K Reddit URLs by relevance (high-precision test mode: K=2).
    Does NOT pad with lower-quality URLs to meet a minimum.
    """
    settings = get_settings()
    k_max = k_max if k_max is not None else int(settings["discovery_max_threads"])

    if not results:
        return []

    for item in results:
        item["_score"] = _relevance_score(item)

    ranked = sorted(
        results,
        key=lambda x: (-x.get("_score", 0), x.get("post_id", "")),
    )

    selected: list[dict[str, str]] = []
    for item in ranked[:k_max]:
        selected.append({
            "url": str(item["url"]),
            "tavily_snippet": str(item.get("tavily_snippet", "")),
        })

    logger.info("Selected %d threads for JSON extraction (max %d)", len(selected), k_max)
    return selected
