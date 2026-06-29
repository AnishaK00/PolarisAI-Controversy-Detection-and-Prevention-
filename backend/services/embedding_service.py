"""Stage 4: Embedding-based relevance filtering (no LLM)."""

from __future__ import annotations

import logging
from functools import lru_cache

import numpy as np

from models.schemas import ClaimObject, CommentObject, RedditThreadObject
from utils.config import get_settings

logger = logging.getLogger(__name__)

_encoder = None


def _get_encoder():
    global _encoder
    if _encoder is not None:
        return _encoder

    settings = get_settings()
    if settings["skip_heavy_models"]:
        return None

    try:
        from sentence_transformers import SentenceTransformer

        model_name = str(settings["embedding_model"])
        logger.info("Loading embedding model: %s", model_name)
        _encoder = SentenceTransformer(model_name)
        return _encoder
    except Exception as exc:
        logger.warning("Could not load sentence-transformers: %s", exc)
        return None


@lru_cache(maxsize=1)
def _keyword_set(claim_text: str, keywords_tuple: tuple[str, ...]) -> set[str]:
    words = set(claim_text.lower().split())
    for kw in keywords_tuple:
        words.update(kw.lower().split())
    return words


def _keyword_overlap_score(claim: ClaimObject, comment_text: str) -> float:
    """Fallback relevance when embeddings unavailable."""
    claim_words = _keyword_set(claim.claim, tuple(claim.keywords))
    comment_words = set(comment_text.lower().split())
    if not claim_words:
        return 0.5
    overlap = len(claim_words & comment_words) / len(claim_words)
    return min(1.0, overlap + 0.2)


def _cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    denom = np.linalg.norm(a) * np.linalg.norm(b)
    if denom == 0:
        return 0.0
    return float(np.dot(a, b) / denom)


def filter_by_embedding(
    claim: ClaimObject,
    threads: list[RedditThreadObject],
) -> list[RedditThreadObject]:
    """
    Score each comment by semantic similarity to claim; drop below threshold.
    """
    settings = get_settings()
    threshold = float(settings["embedding_threshold"])
    encoder = _get_encoder()

    query_text = f"{claim.claim}. Topic: {claim.topic}. Keywords: {', '.join(claim.keywords)}"

    if encoder is None:
        for thread in threads:
            for comment in thread.comments:
                comment.embedding_score = _keyword_overlap_score(claim, comment.text)
            thread.comments = [c for c in thread.comments if c.embedding_score >= threshold * 0.5]
        return [t for t in threads if t.comments]

    query_vec = encoder.encode(query_text, convert_to_numpy=True)

    filtered_threads: list[RedditThreadObject] = []
    for thread in threads:
        if not thread.comments:
            continue
        texts = [c.text for c in thread.comments]
        comment_vecs = encoder.encode(texts, convert_to_numpy=True)

        kept: list[CommentObject] = []
        for comment, vec in zip(thread.comments, comment_vecs):
            score = _cosine_similarity(query_vec, vec)
            comment.embedding_score = round(score, 4)
            if score >= threshold:
                kept.append(comment)

        thread.comments = kept
        if thread.comments:
            filtered_threads.append(thread)

    logger.info(
        "Embedding filter kept %d threads (threshold=%.2f)",
        len(filtered_threads),
        threshold,
    )
    return filtered_threads
