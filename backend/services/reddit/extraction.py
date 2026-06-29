"""Layer 2: Reddit thread extraction (JSON primary, RSS/Atom fallback)."""

from __future__ import annotations

import logging
import random
import re
import time
from dataclasses import dataclass
from typing import Any

import requests

from backend.services.reddit.rss_fallback import fetch_reddit_rss_with_status, to_rss_url
from models.schemas import CommentObject, IngestionThreadStatus, RedditThreadObject
from utils.config import get_settings

logger = logging.getLogger(__name__)

REDDIT_POST_PATTERN = re.compile(
    r"https?://(?:www\.|old\.)?reddit\.com/r/([^/]+)/comments/([a-z0-9]+)",
    re.IGNORECASE,
)
REMOVED_MARKERS = frozenset({"[deleted]", "[removed]"})
JSON_RETRY_WAITS = (0, 2, 4)


@dataclass
class JsonFetchResult:
    data: list[Any] | None
    json_url: str
    json_provided: bool
    http_status: int | None
    content_type: str
    error: str


def _request_headers() -> dict[str, str]:
    settings = get_settings()
    return {
        "User-Agent": str(settings["request_user_agent"]),
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
    }


def _parse_score(raw: Any) -> int | None:
    """Return real upvote count or None — never default to 0."""
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _upvote_sort_key(upvotes: int | None) -> tuple[int, int]:
    if upvotes is None:
        return (0, 0)
    return (1, upvotes)


def to_json_url(url: str) -> str:
    clean = url.strip().split("?")[0].rstrip("/")
    if clean.endswith(".json"):
        return clean
    return f"{clean}.json"


def _parse_post_id(url: str) -> str:
    match = REDDIT_POST_PATTERN.search(url)
    return match.group(2) if match else url.rstrip("/").split("/")[-1]


def _parse_subreddit(url: str) -> str:
    match = REDDIT_POST_PATTERN.search(url)
    return match.group(1) if match else "unknown"


def fetch_reddit_json(url: str) -> list[Any] | None:
    """Fetch Reddit JSON; returns parsed data or None."""
    return fetch_reddit_json_with_status(url).data


def fetch_reddit_json_with_status(url: str) -> JsonFetchResult:
    """
    Fetch Reddit JSON with retry policy and full status for debugging.
    json_provided=True only when valid Reddit listing JSON is parsed.
    """
    json_url = to_json_url(url)
    last_status: int | None = None
    last_content_type = ""
    last_error = ""

    for attempt, wait_sec in enumerate(JSON_RETRY_WAITS, start=1):
        if wait_sec > 0:
            time.sleep(wait_sec)

        try:
            response = requests.get(
                json_url,
                headers=_request_headers(),
                timeout=25,
            )
            last_status = response.status_code
            last_content_type = str(response.headers.get("Content-Type", ""))

            if response.status_code == 429:
                last_error = f"Rate limited (429) on attempt {attempt}"
                logger.warning("%s: %s", last_error, url)
                continue

            if "json" not in last_content_type.lower() and response.status_code == 200:
                last_error = f"Response is not JSON (Content-Type: {last_content_type})"
                continue

            response.raise_for_status()
            data = response.json()

            if isinstance(data, list) and len(data) >= 2:
                return JsonFetchResult(
                    data=data,
                    json_url=json_url,
                    json_provided=True,
                    http_status=last_status,
                    content_type=last_content_type,
                    error="",
                )

            last_error = "Invalid Reddit JSON structure (expected 2-element list)"
        except requests.RequestException as exc:
            last_error = str(exc)
            logger.warning("JSON fetch failed (attempt %d) for %s: %s", attempt, url, exc)
        except ValueError as exc:
            last_error = f"JSON parse error: {exc}"

    return JsonFetchResult(
        data=None,
        json_url=json_url,
        json_provided=False,
        http_status=last_status,
        content_type=last_content_type,
        error=last_error or "JSON not provided after all retries",
    )


def extract_post(json_data: list[Any]) -> dict[str, Any]:
    try:
        children = json_data[0]["data"]["children"]
        post = children[0]["data"]
        return {
            "thread_id": str(post.get("id", "")),
            "subreddit": str(post.get("subreddit", "")),
            "title": str(post.get("title", "")),
            "score": _parse_score(post.get("score")),
            "created_utc": float(post.get("created_utc", 0.0)),
        }
    except (KeyError, IndexError, TypeError) as exc:
        logger.debug("extract_post failed: %s", exc)
        return {"thread_id": "", "subreddit": "", "title": "", "score": None, "created_utc": 0.0}


def extract_comments_recursive(
    children: list[Any],
    subreddit: str,
    out: list[dict[str, Any]],
    limit: int = 100,
) -> None:
    for child in children:
        if len(out) >= limit:
            return
        if not isinstance(child, dict) or child.get("kind") != "t1":
            continue

        data = child.get("data", {})
        body = str(data.get("body", "")).strip()
        if not body or body in REMOVED_MARKERS:
            continue

        comment_id = str(data.get("id", "") or "")
        out.append({
            "text": body,
            "upvotes": _parse_score(data.get("score")),
            "subreddit": subreddit,
            "comment_id": comment_id,
            "created_utc": float(data.get("created_utc", 0.0)),
        })

        replies = data.get("replies")
        if isinstance(replies, dict):
            reply_children = replies.get("data", {}).get("children", [])
            extract_comments_recursive(reply_children, subreddit, out, limit)


def _extract_comments_from_json(
    json_data: list[Any],
    subreddit: str,
    limit: int,
) -> list[dict[str, Any]]:
    comments: list[dict[str, Any]] = []
    try:
        children = json_data[1]["data"]["children"]
        extract_comments_recursive(children, subreddit, comments, limit)
    except (KeyError, IndexError, TypeError) as exc:
        logger.debug("Comment JSON parse failed: %s", exc)

    comments.sort(key=lambda c: _upvote_sort_key(c.get("upvotes")), reverse=True)
    return comments[:limit]


def _comment_permalink(thread_url: str, comment_id: str) -> str:
    if not thread_url:
        return ""
    if not comment_id:
        return thread_url
    base = thread_url.split("?")[0].rstrip("/")
    return f"{base}/{comment_id}/"


def build_normalized_thread_object(
    thread_id: str,
    subreddit: str,
    title: str,
    comments: list[dict[str, Any]],
    thread_url: str = "",
    created_utc: float = 0.0,
) -> RedditThreadObject:
    return RedditThreadObject(
        thread_id=thread_id,
        subreddit=subreddit,
        title=title,
        url=thread_url,
        created_utc=created_utc,
        comments=[
            CommentObject(
                text=str(c["text"]),
                upvotes=c.get("upvotes"),
                subreddit=str(c.get("subreddit", subreddit)),
                url=_comment_permalink(thread_url, str(c.get("comment_id", ""))) or thread_url,
                created_utc=float(c.get("created_utc", 0.0)),
            )
            for c in comments
            if c.get("text")
        ],
    )


def _extract_single_thread(
    url: str,
    max_comments: int,
) -> tuple[RedditThreadObject | None, IngestionThreadStatus]:
    """Try JSON first; fall back to RSS/Atom when Reddit blocks .json."""
    subreddit = _parse_subreddit(url)
    fetch_result = fetch_reddit_json_with_status(url)

    status = IngestionThreadStatus(
        url=url,
        json_url=fetch_result.json_url,
        rss_url=to_rss_url(url),
        json_provided=fetch_result.json_provided,
        http_status=fetch_result.http_status,
        content_type=fetch_result.content_type,
        error=fetch_result.error,
        subreddit=subreddit,
    )

    post: dict[str, Any] = {}
    comments: list[dict[str, Any]] = []

    if fetch_result.json_provided and fetch_result.data:
        post = extract_post(fetch_result.data)
        comments = _extract_comments_from_json(
            fetch_result.data,
            post.get("subreddit") or subreddit,
            max_comments,
        )
        status.extraction_source = "json"
    else:
        logger.info("JSON blocked for %s — trying RSS fallback", url)
        rss_result = fetch_reddit_rss_with_status(url, max_comments)
        status.rss_url = rss_result.rss_url
        status.rss_provided = rss_result.rss_provided
        status.http_status = rss_result.http_status or status.http_status
        status.content_type = rss_result.content_type or status.content_type

        if rss_result.rss_provided:
            post = rss_result.post
            comments = rss_result.comments
            status.extraction_source = "rss"
            status.error = ""
        else:
            status.extraction_source = "none"
            status.error = (
                f"JSON: {fetch_result.error or 'not provided'}; "
                f"RSS: {rss_result.error or 'not provided'}"
            )
            return None, status

    status.thread_title = str(post.get("title", ""))
    status.comments_extracted = len(comments)

    if not comments:
        source = status.extraction_source
        status.extraction_source = "none"
        status.error = f"{source} provided but no real comments extracted"
        return None, status

    thread = build_normalized_thread_object(
        thread_id=post.get("thread_id") or _parse_post_id(url),
        subreddit=post.get("subreddit") or subreddit,
        title=post.get("title") or "",
        comments=comments,
        thread_url=url,
        created_utc=float(post.get("created_utc", 0.0)),
    )
    status.error = ""
    return thread, status


def _inter_request_delay() -> None:
    settings = get_settings()
    delay = random.uniform(
        float(settings["reddit_request_delay_min"]),
        float(settings["reddit_request_delay_max"]),
    )
    time.sleep(delay)


def extract_threads_from_discovery(
    discovery_results: list[dict[str, str]],
) -> tuple[list[RedditThreadObject], list[IngestionThreadStatus]]:
    """Extract threads via JSON only; return threads + per-URL ingestion log."""
    settings = get_settings()
    max_comments = min(100, max(50, int(settings["max_comments_per_thread"])))

    threads: list[RedditThreadObject] = []
    ingestion_log: list[IngestionThreadStatus] = []

    for i, item in enumerate(discovery_results):
        if i > 0:
            _inter_request_delay()

        url = str(item.get("url", "")).strip()
        if not url:
            continue

        thread, status = _extract_single_thread(url, max_comments)
        ingestion_log.append(status)

        if thread is not None:
            threads.append(thread)
            logger.info(
                "%s OK: r/%s — %d comments — %s",
                status.extraction_source.upper(),
                thread.subreddit,
                len(thread.comments),
                url,
            )
        else:
            logger.warning(
                "Thread DROPPED: source=%s json=%s rss=%s — %s — %s",
                status.extraction_source,
                status.json_provided,
                status.rss_provided,
                status.error,
                url,
            )

    logger.info(
        "Thread extraction: %d/%d succeeded",
        len(threads),
        len(discovery_results),
    )
    return threads, ingestion_log


def scrape_html_fallback(url: str) -> dict[str, Any]:
    """Deprecated — not used in high-precision mode."""
    return {"title": "", "subreddit": _parse_subreddit(url), "comments": []}
