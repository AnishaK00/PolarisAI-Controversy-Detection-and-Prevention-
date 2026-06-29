"""Redesigned Stage 8c: Audience Divergence service."""

from __future__ import annotations

import logging
import math
from collections import defaultdict
from dataclasses import dataclass
from models.schemas import RedditThreadObject

logger = logging.getLogger(__name__)


@dataclass
class AudienceDivergenceResult:
    score: float
    num_communities_analyzed: int
    divergence_reason: str


def _entropy(probs: list[float]) -> float:
    valid = [p for p in probs if p > 0]
    if len(valid) <= 1:
        return 0.0
    return -sum(p * math.log(p) for p in valid)


def compute_audience_divergence(threads: list[RedditThreadObject]) -> AudienceDivergenceResult:
    """
    Compute Audience Divergence score based on:
    - Dominant stance entropy across subreddits (60% weight)
    - Global stance split bonus (40% weight)
    """
    all_comments = []
    for t in threads:
        all_comments.extend(t.comments)

    if not all_comments:
        return AudienceDivergenceResult(0.0, 0, "No comments to analyze.")

    # 1. Group stances by subreddit
    sub_counts = defaultdict(lambda: {"SUPPORT": 0, "OPPOSE": 0, "NEUTRAL": 0})
    total_support = 0
    total_oppose = 0
    total_neutral = 0

    for c in all_comments:
        stance = (c.stance or "NEUTRAL").upper()
        subreddit = c.subreddit or "unknown"
        sub_counts[subreddit][stance] += 1
        
        if stance == "SUPPORT":
            total_support += 1
        elif stance == "OPPOSE":
            total_oppose += 1
        else:
            total_neutral += 1

    num_communities = len(sub_counts)

    # 2. Determine dominant stance per subreddit
    subreddit_dominant = []
    for sub, counts in sub_counts.items():
        dominant = max(counts, key=counts.get)
        subreddit_dominant.append(dominant)

    # 3. Calculate dominant stance entropy across communities
    dominant_stance_counts = defaultdict(int)
    for s in subreddit_dominant:
        dominant_stance_counts[s] += 1

    if len(subreddit_dominant) > 1:
        probs = [c / len(subreddit_dominant) for c in dominant_stance_counts.values()]
        # Calculate base entropy
        entropy_val = _entropy(probs)
        # Normalize by maximum possible entropy for the number of stance options present (up to 3)
        max_possible_entropy = math.log(max(2, len(dominant_stance_counts)))
        normalized_entropy = entropy_val / max_possible_entropy
    else:
        normalized_entropy = 0.0

    # 4. Global split bonus (support_ratio * oppose_ratio * 4.0)
    total_comments = len(all_comments)
    support_ratio = total_support / total_comments
    oppose_ratio = total_oppose / total_comments
    split_bonus = support_ratio * oppose_ratio * 4.0

    # 5. Combined score
    score = normalized_entropy * 0.6 + split_bonus * 0.4
    score = min(1.0, max(0.0, score))

    reason = (
        f"Analyzed {num_communities} subreddit(s). Stance split: "
        f"support={support_ratio:.1%}, oppose={oppose_ratio:.1%}, "
        f"split_bonus={split_bonus:.2f}, subreddit_entropy={normalized_entropy:.2f}."
    )

    return AudienceDivergenceResult(
        score=round(score, 4),
        num_communities_analyzed=num_communities,
        divergence_reason=reason,
    )
