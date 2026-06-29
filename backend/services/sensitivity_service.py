"""Topic sensitivity classification for PCI (LLM on claim string only)."""

from __future__ import annotations

import logging

from models.schemas import SensitivityLevel, SensitivityResult
from utils.llm_client import GroqClient, GroqClientError
from utils.prompts import SENSITIVITY_CLASSIFICATION_PROMPT

logger = logging.getLogger(__name__)

SENSITIVE_KEYWORDS: dict[str, SensitivityLevel] = {
    "politics": "HIGH",
    "religion": "HIGH",
    "race": "HIGH",
    "abortion": "HIGH",
    "immigration": "HIGH",
    "gender": "HIGH",
    "war": "HIGH",
    "ai": "MEDIUM",
    "automation": "MEDIUM",
    "jobs": "MEDIUM",
    "privacy": "MEDIUM",
    "health": "MEDIUM",
    "climate": "MEDIUM",
}


def _heuristic_sensitivity(claim: str) -> SensitivityResult:
    lower = claim.lower()
    level: SensitivityLevel = "LOW"
    matched: list[str] = []
    for kw, sens in SENSITIVE_KEYWORDS.items():
        if kw in lower:
            matched.append(kw)
            if sens == "HIGH":
                level = "HIGH"
            elif sens == "MEDIUM" and level != "HIGH":
                level = "MEDIUM"

    reason = f"Matched sensitive keywords: {', '.join(matched)}" if matched else "No high-sensitivity keywords detected"
    score_map = {"HIGH": 0.8, "MEDIUM": 0.5, "LOW": 0.1}
    score = score_map[level]
    return SensitivityResult(
        level=level, 
        reason=reason,
        domains=matched,
        dimensions={"heuristic": score},
        sensitivity_score=score
    )


def classify_sensitivity(claim: str) -> SensitivityResult:
    """Classify topic sensitivity from claim text only."""
    prompt = SENSITIVITY_CLASSIFICATION_PROMPT.format(claim=claim)

    try:
        groq = GroqClient()
        result = groq.chat_json("Return valid JSON only.", prompt)
    except GroqClientError as exc:
        logger.warning("Sensitivity LLM failed: %s", exc)
        return _heuristic_sensitivity(claim)

    domains = result.get("domains", [])
    dimensions = result.get("dimensions", {})
    
    # Calculate sensitivity score as the maximum of dimensions
    scores = []
    for k, v in dimensions.items():
        try:
            scores.append(float(v))
        except (ValueError, TypeError):
            pass
            
    sensitivity_score = max(scores) if scores else 0.0

    level: SensitivityLevel = "LOW"
    if sensitivity_score >= 0.7:
        level = "HIGH"
    elif sensitivity_score >= 0.4:
        level = "MEDIUM"

    return SensitivityResult(
        level=level,
        reason=f"Domains: {', '.join(domains)}",
        domains=domains,
        dimensions=dimensions,
        sensitivity_score=sensitivity_score
    )
