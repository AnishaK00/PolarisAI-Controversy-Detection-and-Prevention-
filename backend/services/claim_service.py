"""Stage 1: Claim extraction from user input (LLM, structured output only)."""

from __future__ import annotations

import logging

from models.schemas import ClaimObject
from utils.provider_manager import ProviderManager
from utils.llm_client import GroqClientError
from utils.prompts import CLAIM_EXTRACTION_PROMPT

logger = logging.getLogger(__name__)


def _heuristic_claim(text: str) -> ClaimObject:
    words = [w.strip(".,!?") for w in text.split() if len(w) > 3]
    keywords = list(dict.fromkeys(words[:8]))
    return ClaimObject(
        claim=text.strip(),
        keywords=keywords,
        topic=keywords[0] if keywords else "general",
    )


def extract_claim(text: str) -> ClaimObject:
    """
    Extract structured claim object from raw user text.
    LLM receives only the user text string (no external data fetching).
    """
    prompt = CLAIM_EXTRACTION_PROMPT.format(text=text)

    try:
        manager = ProviderManager()
        result = manager.request(
            system_prompt="Return valid JSON only.",
            user_prompt=prompt,
            json=True,
        )
    except GroqClientError as exc:
        logger.warning("Claim extraction LLM failed, using heuristic: %s", exc)
        return _heuristic_claim(text)

    claim = str(result.get("claim", text)).strip()
    keywords = [str(k) for k in result.get("keywords", []) if k]
    topic = str(result.get("topic", "")).strip() or (keywords[0] if keywords else "general")

    if not claim:
        claim = text.strip()

    logger.info("Claim extracted: %s (topic=%s)", claim[:80], topic)
    return ClaimObject(claim=claim, keywords=keywords, topic=topic)
