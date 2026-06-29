"""Stage 3: Comment cleaning and deduplication (deterministic, no LLM)."""

from __future__ import annotations

import hashlib
import re

from models.schemas import CommentObject, RedditThreadObject

_URL_PATTERN = re.compile(r"https?://\S+")
_MENTION_PATTERN = re.compile(r"u/[\w-]+")
_SUBREDDIT_PATTERN = re.compile(r"r/[\w-]+")
_WHITESPACE_PATTERN = re.compile(r"\s+")

_PROFANITY_WORDS = {
    "ass",
    "asshole",
    "bastard",
    "bitch",
    "bollocks",
    "bullshit",
    "crap",
    "damn",
    "dick",
    "dumbass",
    "fuck",
    "fuccck",
    "fucking",
    "shit",
    "shithead",
    "slut",
    "whore",
}
_PROFANITY_PATTERN = re.compile(
    r"\b(?:" + "|".join(re.escape(word) for word in sorted(_PROFANITY_WORDS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)

_IRRELEVANT_PATTERN = re.compile(
    r"^(?:"
    r"(?:i (?:don't|do not) know)\b|"
    r"(?:i have no (?:idea|clue))\b|"
    r"(?:i(?:'m| am) not sure)\b|"
    r"(?:not sure)\b|"
    r"(?:anyone else\??)\b|"
    r"(?:no one cares)\b|"
    r"(?:idk)\b|"
    r"(?:unrelated)\b|"
    r"(?:off topic)\b|"
    r"(?:not relevant)\b"
    r")",
    re.IGNORECASE,
)

_BOT_PATTERN = re.compile(
    r"\b(?:"
    r"automoderator|automod|auto moderator|reddit bot|posted by bot|posted by u/automoderator|"
    r"i am a bot|i'm a bot|this is a bot|automated message|automated notification|auto-generated|generated automatically|"
    r"this action was performed automatically|performed automatically|message was posted automatically|"
    r"removed by bot|removed automatically)\b",
    re.IGNORECASE,
)


def _normalize_text(text: str) -> str:
    text = _URL_PATTERN.sub("", text)
    text = _MENTION_PATTERN.sub("", text)
    text = _SUBREDDIT_PATTERN.sub("", text)
    text = _WHITESPACE_PATTERN.sub(" ", text).strip().lower()
    return text

def _contains_profanity(text: str) -> bool:
    return bool(_PROFANITY_PATTERN.search(text))


def _mask_profanity(text: str) -> str:
    return _PROFANITY_PATTERN.sub(lambda match: "*" * len(match.group(0)), text)


def _is_irrelevant(text: str) -> bool:
    return bool(_IRRELEVANT_PATTERN.search(text.strip().lower()))


def _is_bot_comment(text: str) -> bool:
    return bool(_BOT_PATTERN.search(text.strip().lower()))


def _content_hash(text: str) -> str:
    return hashlib.md5(_normalize_text(text).encode()).hexdigest()


def clean_comment(comment: CommentObject, min_length: int = 20) -> CommentObject | None:
    """Remove noise; drop very short or boilerplate comments."""
    raw = comment.text.strip()
    if not raw or raw in ("[deleted]", "[removed]"):
        return None

    cleaned = _URL_PATTERN.sub("", raw)
    cleaned = _MENTION_PATTERN.sub("", cleaned)
    cleaned = _SUBREDDIT_PATTERN.sub("", cleaned)
    cleaned = _WHITESPACE_PATTERN.sub(" ", cleaned).strip()

    if len(cleaned) < min_length:
        return None

    if _contains_profanity(cleaned):
        cleaned = _mask_profanity(cleaned)

    if _is_irrelevant(cleaned):
        return None

    if _is_bot_comment(cleaned):
        return None

    boilerplate = {"this", "lol", "agreed", "+1", "underrated comment"}
    if cleaned.lower() in boilerplate:
        return None

    comment.text = cleaned
    return comment


def deduplicate_comments(comments: list[CommentObject]) -> list[CommentObject]:
    """Remove bot-like comments and near-duplicates by normalized hash."""
    seen: set[str] = set()
    unique: list[CommentObject] = []
    for comment in comments:
        if _is_bot_comment(comment.text):
            continue

        key = _content_hash(comment.text)
        if key in seen:
            continue
        seen.add(key)
        unique.append(comment)
    return unique


def clean_threads(threads: list[RedditThreadObject]) -> list[RedditThreadObject]:
    """Clean and deduplicate comments within each thread."""
    cleaned_threads: list[RedditThreadObject] = []
    for thread in threads:
        cleaned_comments: list[CommentObject] = []
        for comment in thread.comments:
            result = clean_comment(comment)
            if result is not None:
                cleaned_comments.append(result)
        thread.comments = deduplicate_comments(cleaned_comments)
        if thread.comments:
            cleaned_threads.append(thread)
    return cleaned_threads
