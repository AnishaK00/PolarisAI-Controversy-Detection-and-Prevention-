"""Stage 10: Evidence packet builder for grounded LLM explanation."""

from __future__ import annotations

from models.schemas import (
    CommentObject,
    EvidenceByStance,
    EvidenceComment,
    EvidenceMetrics,
    EvidencePacket,
    PCISubScores,
    RedditThreadObject,
)


def _to_evidence_comment(
    comment: CommentObject,
    thread: RedditThreadObject,
) -> EvidenceComment:
    thread_url = thread.url or ""
    link_url = comment.url or thread_url
    return EvidenceComment(
        text=comment.text[:500],
        upvotes=comment.upvotes,
        subreddit=comment.subreddit or thread.subreddit,
        url=link_url,
        thread_url=thread_url,
        stance=(comment.stance or "NEUTRAL").upper(),
        confidence=round(comment.confidence, 3),
    )


def _group_by_stance(threads: list[RedditThreadObject]) -> dict[str, list[tuple[CommentObject, RedditThreadObject]]]:
    by_stance: dict[str, list[tuple[CommentObject, RedditThreadObject]]] = {
        "SUPPORT": [],
        "OPPOSE": [],
        "NEUTRAL": [],
    }
    for thread in threads:
        for comment in thread.comments:
            stance = (comment.stance or "NEUTRAL").upper()
            if stance not in by_stance:
                stance = "NEUTRAL"
            by_stance[stance].append((comment, thread))
    return by_stance


def _sort_comment_pairs(
    pairs: list[tuple[CommentObject, RedditThreadObject]],
) -> list[tuple[CommentObject, RedditThreadObject]]:
    import math

    def _relevance(pair: tuple[CommentObject, RedditThreadObject]) -> float:
        c = pair[0]
        emb = float(c.embedding_score or 0.0)
        conf = float(c.confidence or 0.0)
        up = float(c.upvotes or 0.0)

        # upvote component: log-scaled so single viral comments matter but don't dominate
        up_comp = min(math.log1p(up) / 4.0, 1.0)  # roughly [0,1]

        # Composite relevance: tuned weights (embeddings and model confidence dominate)
        score = 0.6 * emb + 0.35 * conf + 0.05 * up_comp
        return score

    return sorted(pairs, key=_relevance, reverse=True)


def build_classified_evidence(threads: list[RedditThreadObject]) -> EvidenceByStance:
    """All stance-classified comments for frontend (post-ML filter)."""
    grouped = _group_by_stance(threads)
    return EvidenceByStance(
        support=[
            _to_evidence_comment(c, t)
            for c, t in _sort_comment_pairs(grouped["SUPPORT"])
        ],
        oppose=[
            _to_evidence_comment(c, t)
            for c, t in _sort_comment_pairs(grouped["OPPOSE"])
        ],
        neutral=[
            _to_evidence_comment(c, t)
            for c, t in _sort_comment_pairs(grouped["NEUTRAL"])
        ],
    )


def build_evidence_packet(
    claim: str,
    threads: list[RedditThreadObject],
    sub_scores: PCISubScores,
    top_n: int = 5,
) -> EvidencePacket:
    """Top-N per stance for LLM explanation (grounded only)."""
    grouped = _group_by_stance(threads)

    def top_for_llm(stance: str) -> list[EvidenceComment]:
        pairs = _sort_comment_pairs(grouped[stance])[:top_n]
        return [_to_evidence_comment(c, t) for c, t in pairs]

    return EvidencePacket(
        claim=claim,
        support_comments=top_for_llm("SUPPORT"),
        oppose_comments=top_for_llm("OPPOSE"),
        neutral_comments=top_for_llm("NEUTRAL"),
        metrics=EvidenceMetrics(
            historical_conflict=sub_scores.historical_conflict,
            audience_divergence=sub_scores.audience_divergence,
            sensitivity=sub_scores.topic_sensitivity,
            emotional_intensity=sub_scores.emotional_intensity,
        ),
    )


def evidence_by_stance(packet: EvidencePacket) -> EvidenceByStance:
    return EvidenceByStance(
        support=packet.support_comments,
        oppose=packet.oppose_comments,
        neutral=packet.neutral_comments,
    )


def top_evidence_comments(
    threads: list[RedditThreadObject],
    limit: int = 10,
) -> list[EvidenceComment]:
    pairs: list[tuple[CommentObject, RedditThreadObject]] = []
    for thread in threads:
        for comment in thread.comments:
            pairs.append((comment, thread))

    pairs = _sort_comment_pairs(pairs)
    return [_to_evidence_comment(c, t) for c, t in pairs[:limit]]
