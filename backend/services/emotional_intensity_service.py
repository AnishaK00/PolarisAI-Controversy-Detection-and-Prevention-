"""Redesigned Stage 8b: Emotional Intensity service."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from models.schemas import RedditThreadObject

logger = logging.getLogger(__name__)


@dataclass
class EmotionalIntensityResult:
    score: float
    support_charge: float
    oppose_charge: float
    neutral_charge: float


def compute_emotional_intensity(threads: list[RedditThreadObject]) -> EmotionalIntensityResult:
    """
    Compute stance-aware emotional intensity score.
    
    Emotional activation for a comment: 1.0 - neutral_probability.
    
    Averages are calculated for SUPPORT, OPPOSE, and NEUTRAL stance groups.
    Combined score:
    - 0.45 * support_charge + 0.45 * oppose_charge + 0.10 * neutral_charge (if both SUPPORT and OPPOSE exist)
    - 0.80 * support_charge + 0.20 * neutral_charge (if only SUPPORT exists)
    - 0.80 * oppose_charge + 0.20 * neutral_charge (if only OPPOSE exists)
    - 1.00 * neutral_charge (if only NEUTRAL comments exist)
    """
    all_comments = []
    for t in threads:
        all_comments.extend(t.comments)

    if not all_comments:
        return EmotionalIntensityResult(0.0, 0.0, 0.0, 0.0)

    support_activations = []
    oppose_activations = []
    neutral_activations = []

    # Weights reflect controversy contribution per GoEmotions label (from spec)
    weights: dict[str, float] = {
        # VERY HIGH
        "anger": 1.00,
        "annoyance": 0.95,
        "disapproval": 0.95,
        "disgust": 1.00,
        "fear": 0.90,
        "nervousness": 0.80,
        # MEDIUM
        "sadness": 0.60,
        "grief": 0.70,
        "confusion": 0.50,
        "surprise": 0.40,
        "remorse": 0.50,
        "embarrassment": 0.40,
        "realization": 0.30,
        # LOW
        "curiosity": 0.20,
        "approval": 0.20,
        "admiration": 0.10,
        "optimism": 0.20,
        "joy": 0.20,
        "pride": 0.20,
        "relief": 0.20,
        "gratitude": 0.10,
        "love": 0.10,
        "caring": 0.10,
        "amusement": 0.20,
        # NEUTRALISH
        "desire": 0.30,
        "excitement": 0.40,
        "neutral": 0.0,
        # Fallback for labels not listed will be treated as 0.0
    }
    for c in all_comments:
        stance = (c.stance or "NEUTRAL").upper()
        # Activation: weighted controversy activation across all emotion labels
        activation = 0.0
        for label, prob in c.emotion.items():
            w = float(weights.get(label, 0.0))
            try:
                activation += float(prob) * w
            except Exception:
                continue

        # Clamp to [0.0, 1.0]
        activation = max(0.0, min(1.0, activation))

        # Detailed per-comment logging required by spec
        excerpt = (c.text or "").replace("\n", " ")[:200]
        stance_display = (c.stance or "NEUTRAL").upper()
        logger.info("## LOG:\nCOMMENT: %s\n\nSTANCE:\n%s\n\nGOEMOTIONS:\n%s\n\nACTIVATION:\n%.3f\n-----",
                    excerpt, stance_display, c.emotion, activation)

        if stance == "SUPPORT":
            support_activations.append(activation)
        elif stance == "OPPOSE":
            oppose_activations.append(activation)
        else:
            neutral_activations.append(activation)

    support_charge = sum(support_activations) / len(support_activations) if support_activations else 0.0
    oppose_charge = sum(oppose_activations) / len(oppose_activations) if oppose_activations else 0.0
    neutral_charge = sum(neutral_activations) / len(neutral_activations) if neutral_activations else 0.0

    # Dynamic weights to handle missing classes gracefully and remain in [0.0, 1.0]
    if support_activations and oppose_activations:
        score = 0.45 * support_charge + 0.45 * oppose_charge + 0.10 * neutral_charge
    elif support_activations:
        score = 0.80 * support_charge + 0.20 * neutral_charge
    elif oppose_activations:
        score = 0.80 * oppose_charge + 0.20 * neutral_charge
    else:
        score = neutral_charge

    # Log aggregated charges and final emotional score
    logger.info("## LOG:\nSUPPORT CHARGE:\n%.4f\n\nOPPOSE CHARGE:\n%.4f\n\nNEUTRAL CHARGE:\n%.4f\n\nFINAL EMOTIONAL SCORE:\n%.4f\n-----",
                support_charge, oppose_charge, neutral_charge, score)

    return EmotionalIntensityResult(
        score=round(score, 4),
        support_charge=round(support_charge, 4),
        oppose_charge=round(oppose_charge, 4),
        neutral_charge=round(neutral_charge, 4),
    )
