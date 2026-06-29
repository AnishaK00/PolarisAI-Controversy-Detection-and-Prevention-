"""Stage 11: Grounded explanation generator (Evidence Packet only)."""

from __future__ import annotations

import json
import logging
from typing import Any

from backend.core.constraints import DESIGN_CONSTRAINT
from models.schemas import EvidencePacket, ExplanationOutput, EvidenceComment
from utils.llm_client import GroqClient, GroqClientError
from utils.prompts import EXPLANATION_PROMPT
from backend.services.explanation_validator import validate_explanation

logger = logging.getLogger(__name__)


def _format_comments(comments: list) -> str:
    if not comments:
        return "(none provided)"
    lines = []
    for i, c in enumerate(comments, 1):
        text = c.text if hasattr(c, "text") else str(c)
        sub = getattr(c, "subreddit", "")
        up = getattr(c, "upvotes", 0)
        lines.append(f"{i}. [r/{sub}, ↑{up}] {text}")
    return "\n".join(lines)


def get_controversy_level(pci: float) -> str:
    if pci <= 20:
        return "Very Low Controversy"
    elif pci <= 40:
        return "Low Controversy"
    elif pci <= 60:
        return "Moderate Controversy"
    elif pci <= 80:
        return "High Controversy"
    else:
        return "Extreme Controversy"


def select_representative_statement(comments: list[EvidenceComment]) -> str:
    if not comments:
        return "No representative statement available."
    
    # Filter comments to avoid profanity and extremely short ones
    profanities = {"fuck", "shit", "bitch", "asshole", "cunt", "bastard"}
    
    candidates = []
    for c in comments:
        text = c.text.strip() if hasattr(c, "text") else str(c).strip()
        # check length
        if len(text) < 15:
            continue
        # check profanity
        words = set(text.lower().split())
        if words.intersection(profanities):
            continue
        candidates.append(text)
        
    if not candidates:
        # If all filtered out, relax rules
        candidates = [c.text.strip() if hasattr(c, "text") else str(c).strip() for c in comments]
        candidates = [text for text in candidates if text]
        if not candidates:
            return "No representative statement available."

    # Sort by length
    candidates.sort(key=len)
    
    # If there is only 1 or 2, just pick the first one.
    if len(candidates) <= 2:
        return candidates[0]
    
    # Otherwise, pick the median (not longest, not shortest)
    return candidates[len(candidates) // 2]


def _fallback_explanation(
    packet: EvidencePacket,
    pci_score: float,
    emotion_distribution: dict[str, float],
    debugging_payload: dict[str, Any],
) -> ExplanationOutput:
    """Deterministic summaries when LLM unavailable — only cites provided comments."""
    def summarize(comments: list, prefix: str) -> str:
        if not comments:
            return f"No {prefix} comments in evidence packet."
        snippets = [f'"{c.text[:120]}"' for c in comments[:3]]
        return f"Evidence shows {len(comments)} {prefix} comment(s), e.g. {', '.join(snippets)}."

    metrics = packet.metrics
    level = get_controversy_level(pci_score)

    why_not_more_controversial = (
        "The discussion generated discussion, but audience divergence was weak and emotional activation remained relatively low."
        if pci_score < 35
        else "Although there is significant debate, some consensus prevents this from reaching extreme levels of polarization."
    )

    low_controversy_reason = ""
    if pci_score < 35:
        if metrics.emotional_intensity < 4.0:
            low_controversy_reason = "Emotional intensity remained low across most comments."
        elif metrics.audience_divergence < 10.0:
            low_controversy_reason = "The majority of participants shared similar views."
        else:
            low_controversy_reason = "The discussion showed substantial agreement despite moderate activity."

    rep_support = select_representative_statement(packet.support_comments)
    rep_oppose = select_representative_statement(packet.oppose_comments)
    rep_neutral = select_representative_statement(packet.neutral_comments)

    hist_explanation = (
        f"The discussion generated moderate activity with a historical conflict score of {metrics.historical_conflict:.1f}/40."
    )
    aud_explanation = (
        f"Audience divergence score is {metrics.audience_divergence:.1f}/30, reflecting community stance differences."
    )
    sens_explanation = (
        f"Topic sensitivity score is {metrics.sensitivity:.1f}/15, reflecting societal sensitivity."
    )
    emo_explanation = (
        f"Emotional intensity score is {metrics.emotional_intensity:.1f}/15 based on pipeline emotion detection."
    )

    emotion_interpretation_str = "Neutral language dominated the discussion. Active emotional responses remained limited overall."
    if emotion_distribution:
        dominant_emotions = sorted(emotion_distribution.items(), key=lambda x: x[1], reverse=True)
        active_emotions = [k for k, v in dominant_emotions if k != "neutral" and v > 0.05]
        if active_emotions:
            emotion_interpretation_str = f"Neutral language dominated the discussion. {', '.join(active_emotions[:2])} appeared in some comments, but strong emotional activation remained limited overall."

    top_support = packet.support_comments[:3]
    top_oppose = packet.oppose_comments[:3]

    support_sum = summarize(packet.support_comments, "supporting")
    oppose_sum = summarize(packet.oppose_comments, "opposing")
    neutral_sum = summarize(packet.neutral_comments, "neutral")

    return ExplanationOutput(
        support_summary=support_sum,
        oppose_summary=oppose_sum,
        disagreement_reason=why_not_more_controversial,
        community_divergence=aud_explanation,
        emotional_tone=emo_explanation,
        headline=f"Analysis of Claim: {packet.claim[:50]}...",
        controversy_level=level,
        executive_summary=f"FastAPI controversy analysis audit for '{packet.claim}'.",
        key_drivers="Stance splitting and community stance differences.",
        neutral_summary=neutral_sum,
        representative_support_statement=rep_support,
        representative_oppose_statement=rep_oppose,
        representative_neutral_statement=rep_neutral,
        historical_analysis=hist_explanation,
        audience_analysis=aud_explanation,
        sensitivity_analysis=sens_explanation,
        emotional_analysis=emo_explanation,
        emotion_interpretation=emotion_interpretation_str,
        why_not_more_controversial=why_not_more_controversial,
        low_controversy_reason=low_controversy_reason,
        top_support_examples=top_support,
        top_oppose_examples=top_oppose,
        debugging=debugging_payload,
    )


def generate_explanation(
    packet: EvidencePacket,
    pci_score: float,
    emotion_distribution: dict[str, float],
    debugging_payload: dict[str, Any],
) -> ExplanationOutput:
    """
    Generate grounded explanations from Evidence Packet and calculated metrics.
    Enforces DESIGN_CONSTRAINT: no raw data source access.
    """
    logger.debug("Explanation stage constraint: %s", DESIGN_CONSTRAINT)

    prompt = EXPLANATION_PROMPT.format(
        claim=packet.claim,
        pci_score=f"{pci_score:.2f}",
        emotion_distribution=json.dumps(emotion_distribution, indent=2),
        support_comments=_format_comments(packet.support_comments),
        oppose_comments=_format_comments(packet.oppose_comments),
        neutral_comments=_format_comments(packet.neutral_comments),
        metrics=json.dumps(packet.metrics.model_dump(), indent=2),
    )

    result = {}
    try:
        groq = GroqClient()
        result = groq.chat_json(
            "Return valid JSON only. Use ONLY the evidence provided.",
            prompt,
        )
        # Validate LLM output against provided evidence. If invalid, fallback.
        try:
            validation = validate_explanation(packet, result)
            if not validation.get("valid", True):
                logger.warning("Explanation validation failed: %s", validation.get("issues", []))
                return _fallback_explanation(packet, pci_score, emotion_distribution, debugging_payload)
        except Exception as exc:
            logger.warning("Explanation validation raised error: %s", exc)
    except GroqClientError as exc:
        logger.warning("Explanation LLM failed, using fallback: %s", exc)
        return _fallback_explanation(packet, pci_score, emotion_distribution, debugging_payload)

    # Controversy levels programmatically verified
    level = get_controversy_level(pci_score)

    # Programmatic representative statements selection (use LLM or fallback if blank/invalid)
    rep_support = result.get("representative_support_statement", "")
    if not rep_support or not rep_support.strip() or rep_support == '""':
        rep_support = select_representative_statement(packet.support_comments)
        
    rep_oppose = result.get("representative_oppose_statement", "")
    if not rep_oppose or not rep_oppose.strip() or rep_oppose == '""':
        rep_oppose = select_representative_statement(packet.oppose_comments)
        
    rep_neutral = result.get("representative_neutral_statement", "")
    if not rep_neutral or not rep_neutral.strip() or rep_neutral == '""':
        rep_neutral = select_representative_statement(packet.neutral_comments)

    # Programmatic selection of top 3 examples
    top_support = packet.support_comments[:3]
    top_oppose = packet.oppose_comments[:3]

    # Populate legacy fields for coaching and compatibility
    support_sum = str(result.get("support_summary", ""))
    oppose_sum = str(result.get("oppose_summary", ""))
    neutral_sum = str(result.get("neutral_summary", ""))
    
    why_not_more = str(result.get("why_not_more_controversial", ""))
    audience_analysis = str(result.get("audience_analysis", ""))
    emotional_analysis = str(result.get("emotional_analysis", ""))

    low_controversy_reason = ""
    if pci_score < 35:
        low_controversy_reason = str(result.get("low_controversy_reason", "")).strip()
        if not low_controversy_reason:
            metrics = packet.metrics
            if metrics.emotional_intensity < 4.0:
                low_controversy_reason = "Emotional intensity remained low across most comments."
            elif metrics.audience_divergence < 10.0:
                low_controversy_reason = "The majority of participants shared similar views."
            else:
                low_controversy_reason = "The discussion showed substantial agreement despite moderate activity."

    # Print/Emit debug log
    top_driver = str(result.get("key_drivers", "")).strip()
    if not top_driver:
        top_driver = "Stance divergence and emotional charge."

    # Emit a compact JSON summary for logs instead of verbose debug text
    try:
        summary = {
            "stage": "explanation_summary",
            "pci_score": round(float(pci_score), 2),
            "level": level,
            "top_driver": top_driver,
            "support_count": len(packet.support_comments),
            "oppose_count": len(packet.oppose_comments),
            "emotion_interpretation": str(result.get("emotion_interpretation", "")),
        }
        logger.info(json.dumps(summary))
    except Exception:
        logger.info("{\"stage\": \"explanation_summary\", \"pci_score\": %.2f}", pci_score)

    return ExplanationOutput(
        support_summary=support_sum,
        oppose_summary=oppose_sum,
        disagreement_reason=why_not_more,
        community_divergence=audience_analysis,
        emotional_tone=emotional_analysis,
        headline=str(result.get("headline", f"Analysis of Claim: {packet.claim[:50]}...")),
        controversy_level=level,
        executive_summary=str(result.get("executive_summary", "")),
        key_drivers=top_driver,
        neutral_summary=neutral_sum,
        representative_support_statement=rep_support,
        representative_oppose_statement=rep_oppose,
        representative_neutral_statement=rep_neutral,
        historical_analysis=str(result.get("historical_analysis", "")),
        audience_analysis=audience_analysis,
        sensitivity_analysis=str(result.get("sensitivity_analysis", "")),
        emotional_analysis=emotional_analysis,
        emotion_interpretation=str(result.get("emotion_interpretation", "")),
        why_not_more_controversial=why_not_more,
        low_controversy_reason=low_controversy_reason,
        top_support_examples=top_support,
        top_oppose_examples=top_oppose,
        debugging=debugging_payload,
    )
