"""Stage 9: PCI scoring engine — deterministic sub-score computation."""

from __future__ import annotations

from models.schemas import PCISubScores, SensitivityResult
from backend.services.aggregation_service import CrossThreadAnalysis

SENSITIVITY_SCORES = {"LOW": 3.0, "MEDIUM": 8.0, "HIGH": 14.0}


def compute_pci_scores(
    historical_raw: float,
    audience_raw: float,
    sensitivity_raw: float,
    emotional_raw: float,
) -> PCISubScores:
    """
    Compute PCI sub-scores with V2 calibration (0-100 total):
    - Historical Conflict: 0–40 (calibrated via raw ** 0.7)
    - Audience Divergence: 0–30 (calibrated via raw ** 0.7)
    - Topic Sensitivity: 0–15 (calibrated via raw ** 0.7)
    - Emotional Intensity: 0–15 (calibrated via raw ** 0.7)
    """
    # Ensure inputs are numeric and clamped to [0,1]
    def _clamp01(x: float) -> float:
        try:
            v = float(x)
        except Exception:
            v = 0.0
        return max(0.0, min(1.0, v))

    # Power curve calibration (raw ** 0.7) to resolve score compression
    cal = lambda raw: _clamp01(raw) ** 0.7

    historical = round(cal(historical_raw) * 40.0, 2)
    audience = round(cal(audience_raw) * 30.0, 2)
    sensitivity = round(cal(sensitivity_raw) * 15.0, 2)
    emotional = round(cal(emotional_raw) * 15.0, 2)

    return PCISubScores(
        historical_conflict=historical,
        audience_divergence=audience,
        topic_sensitivity=sensitivity,
        emotional_intensity=emotional,
    )


def total_pci(sub_scores: PCISubScores) -> float:
    total = (
        sub_scores.historical_conflict
        + sub_scores.audience_divergence
        + sub_scores.topic_sensitivity
        + sub_scores.emotional_intensity
    )
    return round(min(100.0, total), 2)


def jensen_shannon_divergence(p: list[float], q: list[float]) -> float:
    """Compute Jensen-Shannon divergence between two discrete distributions p and q.

    Returns a value in [0,1], where 0 means identical and 1 is maximally different.
    """
    import math

    def _normalize(vec: list[float]) -> list[float]:
        s = sum(vec)
        if s <= 0:
            # fallback to uniform
            n = len(vec)
            return [1.0 / n] * n
        return [max(0.0, v) / s for v in vec]

    p_norm = _normalize(p)
    q_norm = _normalize(q)
    m = [(pi + qi) / 2.0 for pi, qi in zip(p_norm, q_norm)]

    def _kl(a, b):
        s = 0.0
        for ai, bi in zip(a, b):
            if ai <= 0:
                continue
            if bi <= 0:
                # avoid div-by-zero; treat as large divergence
                s += ai * math.log(ai / (1e-12))
            else:
                s += ai * math.log(ai / bi)
        return s

    js = 0.5 * _kl(p_norm, m) + 0.5 * _kl(q_norm, m)
    # Normalize by log(2) so result is in [0,1]
    return float(js / math.log(2.0))

