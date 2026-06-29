"""Step 0: Claim → semantically diverse Reddit search queries."""

from __future__ import annotations

import logging

from models.schemas import ClaimObject
from utils.config import get_settings
from utils.llm_client import GroqClient, GroqClientError
from utils.prompts import QUERY_EXPANSION_PROMPT

logger = logging.getLogger(__name__)

_DEBATE_SUFFIXES = [
    "reddit discussion",
    "reddit debate",
    "opinions reddit",
    "unpopular opinion reddit",
    "pros and cons reddit",
    "will this happen reddit",
    "future impact reddit",
    "community thoughts reddit",
]


def _llm_available() -> bool:
    settings = get_settings()
    return bool(settings["groq_api_key"])


def _heuristic_queries(claim: ClaimObject) -> list[str]:
    """Deterministic fallback when LLM is unavailable."""
    base = claim.claim.strip()
    topic = claim.topic.strip() if claim.topic else ""
    keywords = claim.keywords[:4]

    queries: list[str] = []
    seen_normalized: set[str] = set()

    def add(q: str) -> None:
        q = q.strip()
        norm = " ".join(sorted(q.lower().split()))
        if not q or norm in seen_normalized:
            return
        seen_normalized.add(norm)
        queries.append(q)

    add(f"{base} reddit discussion")
    add(f"will {base} debate reddit")
    add(f"is it true that {base} reddit")
    if topic:
        add(f"{topic} controversy reddit")
    for kw in keywords:
        add(f"{kw} impact reddit opinions")
    for suffix in _DEBATE_SUFFIXES:
        if len(queries) >= 8:
            break
        add(f"{base} {suffix}")

    return queries[:8]


def expand_claim_to_queries(claim: ClaimObject) -> list[str]:
    """
    Convert ClaimObject into 5–8 semantically diverse Reddit search queries.
    All downstream discovery MUST use these queries, not the raw claim.
    """
    if not _llm_available():
        queries = _heuristic_queries(claim)
        logger.info("Query expansion (heuristic): %d queries", len(queries))
        return queries

    prompt = QUERY_EXPANSION_PROMPT.format(
        claim=claim.claim,
        topic=claim.topic or "general",
        keywords=", ".join(claim.keywords) if claim.keywords else "none",
    )

    try:
        groq = GroqClient()
        result = groq.chat_json("Return valid JSON only.", prompt)
    except GroqClientError as exc:
        logger.warning("Query expansion LLM failed: %s", exc)
        return _heuristic_queries(claim)

    raw_queries = result.get("queries", [])
    queries: list[str] = []
    seen_normalized: set[str] = set()

    for q in raw_queries:
        if not isinstance(q, str):
            continue
        q = q.strip()
        norm = " ".join(sorted(q.lower().split()))
        if not q or norm in seen_normalized:
            continue
        seen_normalized.add(norm)
        queries.append(q)

    if len(queries) < 5:
        for hq in _heuristic_queries(claim):
            norm = " ".join(sorted(hq.lower().split()))
            if norm not in seen_normalized:
                seen_normalized.add(norm)
                queries.append(hq)
            if len(queries) >= 8:
                break

    queries = queries[:8]
    logger.info("Query expansion: %d queries for claim", len(queries))
    return queries
