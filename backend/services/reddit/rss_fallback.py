"""RSS/Atom fallback when Reddit blocks .json endpoints."""

from __future__ import annotations

import logging
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html import unescape
from typing import Any
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from utils.config import get_settings

logger = logging.getLogger(__name__)

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}
REMOVED_MARKERS = frozenset({"[deleted]", "[removed]"})
RSS_RETRY_WAITS = (0, 2, 4)
REDDIT_POST_PATTERN = re.compile(
    r"https?://(?:www\.|old\.)?reddit\.com/r/([^/]+)/comments/([a-z0-9]+)",
    re.IGNORECASE,
)


@dataclass
class RssFetchResult:
    post: dict[str, Any]
    comments: list[dict[str, Any]]
    rss_url: str
    rss_provided: bool
    http_status: int | None
    content_type: str
    error: str


def _request_headers() -> dict[str, str]:
    settings = get_settings()
    return {
        "User-Agent": str(settings["request_user_agent"]),
        "Accept": "application/atom+xml, application/rss+xml, application/xml, text/xml",
        "Accept-Language": "en-US,en;q=0.9",
    }


def _enhanced_request_headers(thread_url: str) -> dict[str, str]:
    """Return a more browser-like header set to reduce Reddit blocking."""
    h = _request_headers()
    h.update({
        "Referer": thread_url,
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
    })
    return h


def to_rss_url(url: str) -> str:
    """Build Reddit thread Atom feed URL from a post permalink."""
    clean = url.strip().split("?")[0].rstrip("/")
    if clean.endswith(".rss"):
        return clean
    if clean.endswith(".json"):
        clean = clean[: -len(".json")]
    return f"{clean}/.rss"


def _old_reddit_rss_url(url: str) -> str:
    rss_url = to_rss_url(url)
    parsed = urlparse(rss_url)
    return rss_url.replace(f"{parsed.scheme}://{parsed.netloc}", "https://old.reddit.com", 1)


def _strip_html_content(raw: str) -> str:
    if not raw:
        return ""
    text = unescape(raw)
    soup = BeautifulSoup(text, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    cleaned = soup.get_text(separator=" ", strip=True)
    return re.sub(r"\s+", " ", cleaned).strip()


def _entry_id(entry: ET.Element) -> str:
    raw = entry.findtext("atom:id", default="", namespaces=ATOM_NS)
    if not raw:
        return ""
    return raw.rsplit("/", 1)[-1]


def _entry_link(entry: ET.Element) -> str:
    for link in entry.findall("atom:link", ATOM_NS):
        href = link.attrib.get("href", "")
        if href and link.attrib.get("rel", "alternate") in ("alternate", ""):
            return href
    return ""


def _parse_subreddit_from_url(url: str) -> str:
    match = REDDIT_POST_PATTERN.search(url)
    return match.group(1) if match else "unknown"


def _parse_post_id_from_url(url: str) -> str:
    match = REDDIT_POST_PATTERN.search(url)
    return match.group(2) if match else ""


def parse_reddit_atom(
    xml_text: str,
    thread_url: str,
    max_comments: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """
    Parse Reddit comment-thread Atom feed into post metadata + comment dicts.
    Returns ({thread_id, subreddit, title}, comments).
    """
    subreddit = _parse_subreddit_from_url(thread_url)
    post_id = _parse_post_id_from_url(thread_url)
    post: dict[str, Any] = {
        "thread_id": post_id,
        "subreddit": subreddit,
        "title": "",
    }
    comments: list[dict[str, Any]] = []

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid Atom XML: {exc}") from exc

    feed_title = root.findtext("atom:title", default="", namespaces=ATOM_NS)
    if feed_title:
        post["title"] = _strip_html_content(feed_title)

    for category in root.findall("atom:category", ATOM_NS):
        term = category.attrib.get("term", "")
        if term and not term.startswith("t5_"):
            post["subreddit"] = term

    for entry in root.findall("atom:entry", ATOM_NS):
        entry_kind_id = _entry_id(entry)
        content_raw = entry.findtext("atom:content", default="", namespaces=ATOM_NS)
        if not content_raw:
            content_raw = entry.findtext("atom:summary", default="", namespaces=ATOM_NS)
        body = _strip_html_content(content_raw)
        if not body or body in REMOVED_MARKERS:
            continue

        title = _strip_html_content(entry.findtext("atom:title", default="", namespaces=ATOM_NS))
        link = _entry_link(entry) or thread_url

        if entry_kind_id.startswith("t3_"):
            post["thread_id"] = entry_kind_id.removeprefix("t3_") or post_id
            if title:
                post["title"] = title
            # Include OP self-text as a high-signal comment when present.
            comments.append({
                "text": body,
                "upvotes": None,
                "subreddit": post["subreddit"],
                "comment_id": "",
            })
            continue

        if not entry_kind_id.startswith("t1_"):
            continue

        comment_id = entry_kind_id.removeprefix("t1_")
        comments.append({
            "text": body,
            "upvotes": None,
            "subreddit": post["subreddit"],
            "comment_id": comment_id,
        })
        if len(comments) >= max_comments:
            break

    return post, comments


def fetch_reddit_rss_with_status(url: str, max_comments: int) -> RssFetchResult:
    """Fetch and parse Reddit Atom feed; tries www then old.reddit."""
    # Try old.reddit first (more RSS-friendly) then the canonical www URL.
    candidates = [_old_reddit_rss_url(url), to_rss_url(url)]
    last_status: int | None = None
    last_content_type = ""
    last_error = ""
    last_rss_url = candidates[0]

    for rss_url in candidates:
        last_rss_url = rss_url
        for attempt, wait_sec in enumerate(RSS_RETRY_WAITS, start=1):
            if wait_sec > 0:
                time.sleep(wait_sec)

            try:
                # Use enhanced headers (includes Referer, encoding) to look more like a browser.
                response = requests.get(
                    rss_url,
                    headers=_enhanced_request_headers(url),
                    timeout=25,
                )
                last_status = response.status_code
                last_content_type = str(response.headers.get("Content-Type", ""))
                body = response.text.strip()

                if not body.startswith("<?xml") and "<feed" not in body[:500]:
                    last_error = (
                        f"Response is not Atom/XML (HTTP {last_status}, "
                        f"Content-Type: {last_content_type})"
                    )
                    continue

                post, comments = parse_reddit_atom(body, url, max_comments)
                if not comments:
                    last_error = "RSS provided but no comments extracted"
                    continue

                return RssFetchResult(
                    post=post,
                    comments=comments,
                    rss_url=rss_url,
                    rss_provided=True,
                    http_status=last_status,
                    content_type=last_content_type,
                    error="",
                )
            except requests.RequestException as exc:
                last_error = str(exc)
                logger.warning(
                    "RSS fetch failed (attempt %d) for %s: %s",
                    attempt,
                    rss_url,
                    exc,
                )
            except ValueError as exc:
                last_error = str(exc)
                logger.warning("RSS parse failed for %s: %s", rss_url, exc)

        # If RSS wasn't returned from the feed endpoints, attempt an HTML discovery
        # pass: try fetching the thread HTML and look for an <link rel="alternate" type="application/atom+xml">
        try:
            html_resp = requests.get(
                _old_reddit_rss_url(url).rsplit("/", 1)[0] + "/",
                headers=_enhanced_request_headers(url),
                timeout=15,
            )
            last_status = html_resp.status_code
            last_content_type = str(html_resp.headers.get("Content-Type", ""))
            if html_resp.status_code == 200 and html_resp.text:
                soup = BeautifulSoup(html_resp.text, "html.parser")
                link = soup.find("link", attrs={"rel": "alternate", "type": "application/atom+xml"})
                if link and link.get("href"):
                    discovered = link.get("href")
                    # Normalize discovered link to absolute URL when possible
                    if discovered.startswith("/"):
                        parsed = urlparse(_old_reddit_rss_url(url))
                        discovered = f"{parsed.scheme}://{parsed.netloc}{discovered}"

                    try:
                        resp2 = requests.get(discovered, headers=_enhanced_request_headers(url), timeout=20)
                        last_status = resp2.status_code
                        last_content_type = str(resp2.headers.get("Content-Type", ""))
                        body2 = resp2.text.strip()
                        if (body2.startswith("<?xml") or "<feed" in body2[:500]) and body2:
                            post, comments = parse_reddit_atom(body2, url, max_comments)
                            if comments:
                                return RssFetchResult(
                                    post=post,
                                    comments=comments,
                                    rss_url=discovered,
                                    rss_provided=True,
                                    http_status=last_status,
                                    content_type=last_content_type,
                                    error="",
                                )
                    except requests.RequestException as exc:
                        logger.debug("Discovered RSS fetch failed for %s: %s", discovered, exc)
        except requests.RequestException:
            pass

    return RssFetchResult(
        post={},
        comments=[],
        rss_url=last_rss_url,
        rss_provided=False,
        http_status=last_status,
        content_type=last_content_type,
        error=last_error or "RSS not provided after all retries",
    )
