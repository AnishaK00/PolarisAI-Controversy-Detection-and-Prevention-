"""Stage 12: Content coaching — user text vs PCI metrics and Reddit evidence."""

from __future__ import annotations

import logging

from backend.core.constraints import DESIGN_CONSTRAINT
from backend.services.pci_engine import total_pci
from models.schemas import (
    ContentAnalysisOutput,
    ContentRecommendation,
    ControversialSegment,
    EvidenceComment,
    ExplanationOutput,
    PCISubScores,
    StanceDistribution,
)
from utils.llm_client import GroqClient, GroqClientError
from utils.prompts import CONTENT_COACHING_PROMPT, LESS_CONTROVERSIAL_PROMPT

logger = logging.getLogger(__name__)

_SEVERITY_REDUCTION = {"high": 0.08, "medium": 0.04, "low": 0.02}


def _pci_level(score: float) -> str:
    if score >= 75:
        return "Extremely Polarized"
    if score >= 50:
        return "Highly Controversial"
    if score >= 25:
        return "Moderately Controversial"
    return "Low Controversy"


def _format_instances(comments: list[EvidenceComment], label: str) -> str:
    if not comments:
        return f"(no {label} instances)"
    lines = []
    for i, c in enumerate(comments, 1):
        up = c.upvotes if c.upvotes is not None else "?"
        lines.append(
            f'{i}. [{c.stance or "—"}, r/{c.subreddit}, ↑{up}] "{c.text[:280]}"'
        )
    return "\n".join(lines)


def _compute_corrected_sub_scores(
    sub_scores: PCISubScores,
    emotional_reduction_factor: float,
    segments: list[ControversialSegment],
) -> PCISubScores:
    """
    Historical conflict and audience divergence reflect Reddit history — unchanged.
    Topic sensitivity and emotional intensity are reduced based on coaching output.
    """
    emo_factor = max(0.0, min(0.9, float(emotional_reduction_factor)))
    segment_reduction = sum(
        _SEVERITY_REDUCTION.get((s.severity or "medium").lower(), 0.04)
        for s in segments
    )
    sens_factor = max(0.0, min(0.8, emo_factor * 0.6 + min(0.4, segment_reduction)))

    return PCISubScores(
        historical_conflict=sub_scores.historical_conflict,
        audience_divergence=sub_scores.audience_divergence,
        topic_sensitivity=round(sub_scores.topic_sensitivity * (1.0 - sens_factor), 2),
        emotional_intensity=round(sub_scores.emotional_intensity * (1.0 - emo_factor), 2),
    )


def _parse_segments(raw: list) -> list[ControversialSegment]:
    segments: list[ControversialSegment] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        severity = str(item.get("severity", "medium")).lower()
        if severity not in ("low", "medium", "high"):
            severity = "medium"
        segments.append(
            ControversialSegment(
                text=str(item.get("text", "")),
                reason=str(item.get("reason", "")),
                severity=severity,  # type: ignore[arg-type]
                evidence_reference=str(item.get("evidence_reference", "")),
            )
        )
    return segments


def _parse_recommendations(raw: list) -> list[ContentRecommendation]:
    recs: list[ContentRecommendation] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        recs.append(
            ContentRecommendation(
                issue=str(item.get("issue", "")),
                suggestion=str(item.get("suggestion", "")),
                example_rewrite=str(item.get("example_rewrite", "")),
            )
        )
    return recs


def _fallback_content_analysis(
    user_text: str,
    claim: str,
    pci_score: float,
    sub_scores: PCISubScores,
    explanation: ExplanationOutput,
    top_evidence: list[EvidenceComment],
    oppose_instances: list[EvidenceComment],
) -> ContentAnalysisOutput:
    """Deterministic coaching when LLM is unavailable."""
    oppose_snippet = (
        oppose_instances[0].text[:120] if oppose_instances else "opposing comments in evidence"
    )
    segments = [
        ControversialSegment(
            text=user_text[: min(80, len(user_text))],
            reason=explanation.disagreement_reason or "Wording may amplify polarized reactions.",
            severity="medium",
            evidence_reference=f"Opposing instance pattern: \"{oppose_snippet}...\"",
        )
    ]
    recommendations = [
        ContentRecommendation(
            issue="Absolute or inflammatory phrasing",
            suggestion="Use qualified language and acknowledge trade-offs.",
            example_rewrite=claim or user_text,
        )
    ]
    emotional_factor = 0.25 if top_evidence else 0.15
    corrected_sub = _compute_corrected_sub_scores(sub_scores, emotional_factor, segments)
    corrected_pci = total_pci(corrected_sub)

    return ContentAnalysisOutput(
        original_pci_score=pci_score,
        corrected_pci_score=corrected_pci,
        pci_reduction=round(max(0.0, pci_score - corrected_pci), 2),
        corrected_sub_scores=corrected_sub,
        controversial_segments=segments,
        recommendations=recommendations,
        improved_text=claim or user_text,
        overall_assessment=(
            f"Your text scores {pci_score:.0f}/100 ({_pci_level(pci_score)}). "
            f"Reddit evidence shows mixed stances with notable opposition."
        ),
        presentation_summary=(
            "Frame the claim with nuance, cite specific contexts, and avoid "
            "language that dismisses opposing viewpoints."
        ),
    )


def generate_content_analysis(
    user_text: str,
    claim: str,
    pci_score: float,
    sub_scores: PCISubScores,
    stance_distribution: StanceDistribution,
    explanation: ExplanationOutput,
    top_evidence: list[EvidenceComment],
    oppose_instances: list[EvidenceComment],
    support_instances: list[EvidenceComment],
) -> ContentAnalysisOutput:
    """
    Analyze user-written content against PCI metrics and Reddit evidence instances.
    Enforces DESIGN_CONSTRAINT: only structured pipeline outputs are passed to the LLM.
    """
    logger.debug("Content coaching constraint: %s", DESIGN_CONSTRAINT)

    prompt = CONTENT_COACHING_PROMPT.format(
        user_text=user_text,
        claim=claim,
        pci_score=f"{pci_score:.1f}",
        pci_level=_pci_level(pci_score),
        historical_conflict=f"{sub_scores.historical_conflict:.1f}",
        audience_divergence=f"{sub_scores.audience_divergence:.1f}",
        topic_sensitivity=f"{sub_scores.topic_sensitivity:.1f}",
        emotional_intensity=f"{sub_scores.emotional_intensity:.1f}",
        support_pct=f"{stance_distribution.support * 100:.1f}",
        oppose_pct=f"{stance_distribution.oppose * 100:.1f}",
        neutral_pct=f"{stance_distribution.neutral * 100:.1f}",
        disagreement_reason=explanation.disagreement_reason or "(not available)",
        top_evidence=_format_instances(top_evidence, "top evidence"),
        oppose_instances=_format_instances(oppose_instances, "opposing"),
        support_instances=_format_instances(support_instances, "supporting"),
    )

    try:
        groq = GroqClient()
        result = groq.chat_json(
            "Return valid JSON only. Use ONLY the evidence and metrics provided.",
            prompt,
        )
    except GroqClientError as exc:
        logger.warning("Content coaching LLM failed, using fallback: %s", exc)
        return _fallback_content_analysis(
            user_text,
            claim,
            pci_score,
            sub_scores,
            explanation,
            top_evidence,
            oppose_instances,
        )

    segments = _parse_segments(result.get("controversial_segments", []))
    recommendations = _parse_recommendations(result.get("recommendations", []))
    emotional_factor = float(result.get("emotional_reduction_factor", 0.0) or 0.0)
    corrected_sub = _compute_corrected_sub_scores(sub_scores, emotional_factor, segments)
    corrected_pci = total_pci(corrected_sub)
    # Ensure `improved_text` is a concise rewrite of the original user_text.
    def _is_question(s: str) -> bool:
        return s.strip().endswith("?")

    def _validate_rewrite(orig: str, cand: str) -> bool:
        if not cand or not isinstance(cand, str):
            return False
        o = orig.strip()
        c = cand.strip()
        # single-line, not an explanation (no newlines)
        if "\n" in c:
            return False
        # preserve claim type (question vs statement)
        if _is_question(o) != _is_question(c):
            return False
        # length ratio between 0.7 and 1.3 (70%-130%)
        if len(o) == 0:
            return False
        ratio = len(c) / max(1, len(o))
        if ratio < 0.7 or ratio > 1.3:
            return False
        # simple semantic overlap: at least one non-trivial token in common
        import re

        def tokens(s: str):
            return {t.lower() for t in re.findall(r"\b\w{4,}\b", s)}

        o_t = tokens(o)
        c_t = tokens(c)
        if not o_t:
            return True
        overlap = o_t.intersection(c_t)
        if len(overlap) >= max(1, int(len(o_t) * 0.2)):
            return True
        return False

    improved = str(result.get("improved_text", "") or "").strip()

    if not _validate_rewrite(user_text, improved):
        # Fallback: ask the strict less-controversial prompt for a concise rewrite
        try:
            strict_prompt = LESS_CONTROVERSIAL_PROMPT.format(claim=claim or user_text)
            groq = GroqClient()
            strict_res = groq.chat_json(
                "Return valid JSON only. Produce only the revised claim.",
                strict_prompt,
            )
            revised = strict_res.get("revised_claim") if isinstance(strict_res, dict) else None
            if revised and _validate_rewrite(user_text, str(revised)):
                improved = str(revised).strip()
        except GroqClientError:
            # keep whatever improved_text we have or fallback to original claim/user_text
            if not improved:
                improved = claim or user_text

    return ContentAnalysisOutput(
        original_pci_score=pci_score,
        corrected_pci_score=corrected_pci,
        pci_reduction=round(max(0.0, pci_score - corrected_pci), 2),
        corrected_sub_scores=corrected_sub,
        controversial_segments=segments,
        recommendations=recommendations,
        improved_text=improved,
        overall_assessment=str(result.get("overall_assessment", "")),
        presentation_summary=str(result.get("presentation_summary", "")),
    )
