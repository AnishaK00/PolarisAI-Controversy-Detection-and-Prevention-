"""Redesigned Stage 8: Historical discussion scoring engine."""

from __future__ import annotations

import datetime
import json
import logging
import math
from dataclasses import dataclass
from typing import Any

from models.schemas import ClaimObject, RedditThreadObject
from utils.config import get_settings
from utils.llm_client import GroqClient, GroqClientError

logger = logging.getLogger(__name__)


@dataclass
class HistoricalScoreResult:
    score: float
    volume_saturation: float
    temporal_span: float
    temporal_recurrence: float
    temporal_distribution: float
    community_breadth: float
    reasoning: str = ""


def compute_temporal_distribution(timestamps: list[float]) -> float:
    if not timestamps or len(timestamps) < 2:
        return 0.0
    t_min, t_max = min(timestamps), max(timestamps)
    if t_min == t_max:
        return 0.0
    
    num_bins = 5
    bins = [0] * num_bins
    bin_width = (t_max - t_min) / num_bins
    for ts in timestamps:
        idx = int((ts - t_min) / bin_width)
        if idx >= num_bins:
            idx = num_bins - 1
        bins[idx] += 1
        
    total = len(timestamps)
    entropy = 0.0
    for count in bins:
        if count > 0:
            p = count / total
            entropy -= p * math.log(p)
            
    max_entropy = math.log(num_bins)
    return entropy / max_entropy


def compute_historical_score(
    threads: list[RedditThreadObject],
    claim: ClaimObject | None = None,
) -> HistoricalScoreResult:
    """
    Compute Historical Discussion score.
    Combines:
    - Volume Saturation (25%)
    - Community Breadth (15%)
    - Longevity (30%) - via Groq / Fallback
    - Recurrence (30%) - via Groq / Fallback
    """
    if not threads:
        return HistoricalScoreResult(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, "No threads found.")

    claim_text = claim.claim if claim else ""
    if not claim_text and threads:
        # Backward compatibility: extract from thread titles
        claim_text = threads[0].title or "Controversial claim"

    # 1. Volume
    total_comments = sum(len(t.comments) for t in threads)
    volume_saturation = min(1.0, total_comments / 50.0)

    # 2. Breadth
    unique_subreddits = {t.subreddit for t in threads if t.subreddit} | {
        c.subreddit for t in threads for c in t.comments if c.subreddit
    }
    community_breadth = min(1.0, len(unique_subreddits) / 5.0)

    # 3. Timestamps & Raw temporal metrics
    timestamps: list[float] = []
    for t in threads:
        if t.created_utc:
            timestamps.append(t.created_utc)
        for c in t.comments:
            if c.created_utc:
                timestamps.append(c.created_utc)

    earliest_str = "unknown"
    latest_str = "unknown"
    raw_span = 0.0
    raw_recurrence = 0.0
    temporal_dist = 0.0

    if timestamps:
        t_min = min(timestamps)
        t_max = max(timestamps)
        try:
            earliest_str = datetime.datetime.fromtimestamp(t_min, tz=datetime.timezone.utc).isoformat()
            latest_str = datetime.datetime.fromtimestamp(t_max, tz=datetime.timezone.utc).isoformat()
        except Exception:
            pass
        
        span_days = (t_max - t_min) / 86400.0
        raw_span = min(1.0, span_days / 365.0)
        
        weeks = {int(ts / (86400 * 7)) for ts in timestamps}
        raw_recurrence = min(1.0, len(weeks) / 12.0)
        
        temporal_dist = compute_temporal_distribution(timestamps)

    # 4. Groq / OpenAI LLM for Longevity and Recurrence
    longevity = raw_span
    recurrence = raw_recurrence
    reasoning = "Using raw timestamp/volume heuristics (LLM bypassed)."

    settings = get_settings()
    has_groq = bool(settings.get("groq_api_key"))

    if has_groq or has_openai:
        system_prompt = (
            "You are an expert controversy analysis assistant. Your task is to evaluate the longevity "
            "and recurrence of the public discussion surrounding a claim based on the provided retrieved Reddit evidence.\n"
            "Return a JSON object matching this structure EXACTLY:\n"
            "{\n"
            "  \"longevity\": 0.0-1.0,\n"
            "  \"recurrence\": 0.0-1.0,\n"
            "  \"reasoning\": \"short explanation of why you assigned these scores\"\n"
            "}\n"
            "Longevity (0.0-1.0): How long-standing, historic, or persistent is this topic? "
            "Is it a multi-year/decade long philosophical, technological, or political issue (high score), "
            "or a transient news cycle event / recent viral topic (low score)?\n"
            "Recurrence (0.0-1.0): Does discussion of this topic repeatedly reappear over months and years, "
            "or is it concentrated in a single burst of event-driven interest?"
        )

        user_prompt_data = {
            "claim": claim_text,
            "thread_titles": [t.title for t in threads if t.title],
            "subreddits": list(unique_subreddits),
            "earliest_timestamp": earliest_str,
            "latest_timestamp": latest_str,
            "total_comments": total_comments,
        }
        user_prompt = json.dumps(user_prompt_data, indent=2)

        llm_success = False

        # Try Groq first
        if has_groq:
            try:
                groq_client = GroqClient()
                response = groq_client.chat_json(system_prompt, user_prompt)
                longevity = min(1.0, max(0.0, float(response.get("longevity", raw_span))))
                recurrence = min(1.0, max(0.0, float(response.get("recurrence", raw_recurrence))))
                reasoning = "[Groq LLM] " + str(response.get("reasoning", ""))
                llm_success = True
                logger.info("Historical V2: Longevity and Recurrence computed via Groq")
            except (GroqClientError, ValueError, TypeError) as exc:
                logger.warning("Groq historical analysis failed: %s. Falling back to OpenAI...", exc)

        # No OpenAI fallback — rely on Groq only for LLM enrichment

        if not llm_success:
            reasoning = "LLM calls failed, fallback to raw timestamp heuristics."

    score = 0.25 * volume_saturation + 0.15 * community_breadth + 0.3 * longevity + 0.3 * recurrence
    
    return HistoricalScoreResult(
        score=round(score, 4),
        volume_saturation=round(volume_saturation, 4),
        temporal_span=round(longevity, 4),
        temporal_recurrence=round(recurrence, 4),
        temporal_distribution=round(temporal_dist, 4),
        community_breadth=round(community_breadth, 4),
        reasoning=reasoning,
    )
