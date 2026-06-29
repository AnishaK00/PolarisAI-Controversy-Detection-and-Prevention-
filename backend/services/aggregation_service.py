"""Stages 7–8: Thread-level aggregation and cross-thread analysis."""

from __future__ import annotations

import math
from collections import defaultdict

from models.schemas import CommentObject, RedditThreadObject, StanceDistribution


class ThreadStats:
    def __init__(self) -> None:
        self.support = 0
        self.oppose = 0
        self.neutral = 0
        self.total = 0
        self.emotion_sum: dict[str, float] = defaultdict(float)
        self.subreddit_stances: dict[str, dict[str, int]] = defaultdict(
            lambda: {"SUPPORT": 0, "OPPOSE": 0, "NEUTRAL": 0}
        )


class CrossThreadAnalysis:
    def __init__(
        self,
        historical_conflict_raw: float,
        audience_divergence_raw: float,
        stance_distribution: StanceDistribution,
        thread_stats: list[ThreadStats],
        subreddit_entropy: float,
    ) -> None:
        self.historical_conflict_raw = historical_conflict_raw
        self.audience_divergence_raw = audience_divergence_raw
        self.stance_distribution = stance_distribution
        self.thread_stats = thread_stats
        self.subreddit_entropy = subreddit_entropy


def _thread_stats(thread: RedditThreadObject) -> ThreadStats:
    stats = ThreadStats()
    for comment in thread.comments:
        stance = comment.stance or "NEUTRAL"
        stats.total += 1
        if stance == "SUPPORT":
            stats.support += 1
        elif stance == "OPPOSE":
            stats.oppose += 1
        else:
            stats.neutral += 1

        stats.subreddit_stances[comment.subreddit][stance] += 1
        for label, value in comment.emotion.items():
            stats.emotion_sum[label] += float(value)

    return stats


def aggregate_threads(threads: list[RedditThreadObject]) -> list[ThreadStats]:
    """Stage 7: Per-thread stance and emotion aggregation."""
    return [_thread_stats(t) for t in threads]


def _entropy(probs: list[float]) -> float:
    valid = [p for p in probs if p > 0]
    if len(valid) <= 1:
        return 0.0
    return -sum(p * math.log(p) for p in valid)


def _stance_distribution(all_comments: list[CommentObject]) -> StanceDistribution:
    counts = {"SUPPORT": 0, "OPPOSE": 0, "NEUTRAL": 0}
    for c in all_comments:
        stance = c.stance or "NEUTRAL"
        counts[stance] = counts.get(stance, 0) + 1

    total = max(1, sum(counts.values()))
    return StanceDistribution(
        support=round(counts["SUPPORT"] / total, 4),
        oppose=round(counts["OPPOSE"] / total, 4),
        neutral=round(counts["NEUTRAL"] / total, 4),
    )


def cross_thread_analysis(
    threads: list[RedditThreadObject],
    thread_stats: list[ThreadStats],
) -> CrossThreadAnalysis:
    """
    Stage 8: Historical conflict (temporal + volume) and
    audience divergence (subreddit-level stance entropy).
    """
    all_comments: list[CommentObject] = []
    for thread in threads:
        all_comments.extend(thread.comments)

    stance_dist = _stance_distribution(all_comments)

    # Historical Discussion: Structural + Temporal Signals
    timestamps: list[float] = []
    for thread in threads:
        if thread.created_utc:
            timestamps.append(thread.created_utc)
        for c in thread.comments:
            if c.created_utc:
                timestamps.append(c.created_utc)
                
    if timestamps:
        earliest = min(timestamps)
        latest = max(timestamps)
        span_days = (latest - earliest) / 86400.0
        weeks = {int(ts / (86400 * 7)) for ts in timestamps}
        recurrence = len(weeks)
    else:
        span_days = 0.0
        recurrence = 0

    thread_volume = min(1.0, len(threads) / 10.0)
    comment_volume = min(1.0, len(all_comments) / 100.0)
    volume_score = (thread_volume * 0.6) + (comment_volume * 0.4)
    
    span_score = min(1.0, span_days / 365.0)
    recurrence_score = min(1.0, recurrence / 12.0)
    
    historical_raw = (volume_score * 0.4) + (span_score * 0.3) + (recurrence_score * 0.3)

    # Audience divergence: entropy across subreddits' dominant stances
    subreddit_dominant: list[str] = []
    sub_counts: dict[str, dict[str, int]] = defaultdict(
        lambda: {"SUPPORT": 0, "OPPOSE": 0, "NEUTRAL": 0}
    )
    for comment in all_comments:
        sub_counts[comment.subreddit][comment.stance or "NEUTRAL"] += 1

    for sub, counts in sub_counts.items():
        dominant = max(counts, key=counts.get)
        subreddit_dominant.append(dominant)

    stance_type_counts: dict[str, int] = defaultdict(int)
    for s in subreddit_dominant:
        stance_type_counts[s] += 1

    n_subs = max(1, len(stance_type_counts))
    probs = [c / len(subreddit_dominant) for c in stance_type_counts.values()]
    sub_entropy = _entropy(probs) / math.log(max(2, len(probs))) if len(probs) > 1 else 0.0

    # Penalize uniform communities, reward split audiences
    split_bonus = stance_dist.support * stance_dist.oppose * 4.0
    divergence_raw = sub_entropy * 0.65 + split_bonus * 0.35

    return CrossThreadAnalysis(
        historical_conflict_raw=min(1.0, historical_raw),
        audience_divergence_raw=min(1.0, divergence_raw),
        stance_distribution=stance_dist,
        thread_stats=thread_stats,
        subreddit_entropy=round(sub_entropy, 4),
    )


def average_emotion_intensity(threads: list[RedditThreadObject]) -> float:
    """Stage 8b: Stance-Aware Emotional Charge.
    Measures emotional activation (1 - neutral) for SUPPORT/OPPOSE comments.
    """
    activation_scores: list[float] = []
    for t in threads:
        for c in t.comments:
            stance = c.stance or "NEUTRAL"
            if stance in ("SUPPORT", "OPPOSE"):
                neutral_prob = float(c.emotion.get("neutral", 1.0))
                activation = max(0.0, 1.0 - neutral_prob)
                activation_scores.append(activation)
                
    if not activation_scores:
        return 0.0
        
    return sum(activation_scores) / len(activation_scores)
