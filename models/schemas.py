"""Pydantic schemas for POLARIS AI — Controversy Intelligence System."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

StanceLabel = Literal["SUPPORT", "OPPOSE", "NEUTRAL"]
SensitivityLevel = Literal["LOW", "MEDIUM", "HIGH"]


# --- API ---


class AnalyzeRequest(BaseModel):
    text: str = Field(..., min_length=1, description="Claim or topic to analyze")


# --- Pipeline data objects ---


class ClaimObject(BaseModel):
    claim: str = ""
    keywords: list[str] = Field(default_factory=list)
    topic: str = ""


class CommentObject(BaseModel):
    text: str = ""
    upvotes: int | None = None
    subreddit: str = ""
    url: str = ""
    stance: str = ""
    emotion: dict[str, float] = Field(default_factory=dict)
    embedding_score: float = 0.0
    confidence: float = 0.0
    created_utc: float = 0.0


class RedditThreadObject(BaseModel):
    thread_id: str = ""
    subreddit: str = ""
    title: str = ""
    url: str = ""
    comments: list[CommentObject] = Field(default_factory=list)
    created_utc: float = 0.0


class EvidenceMetrics(BaseModel):
    historical_conflict: float = 0.0
    audience_divergence: float = 0.0
    sensitivity: float = 0.0
    emotional_intensity: float = 0.0


class EvidenceComment(BaseModel):
    text: str
    upvotes: int | None = None
    subreddit: str = ""
    url: str = ""
    thread_url: str = ""
    stance: str = ""
    confidence: float = 0.0


class IngestionThreadStatus(BaseModel):
    url: str = ""
    json_url: str = ""
    rss_url: str = ""
    json_provided: bool = False
    rss_provided: bool = False
    extraction_source: Literal["json", "rss", "none"] = "none"
    http_status: int | None = None
    content_type: str = ""
    error: str = ""
    comments_extracted: int = 0
    thread_title: str = ""
    subreddit: str = ""


class RedditIngestionResult(BaseModel):
    threads: list[RedditThreadObject] = Field(default_factory=list)
    ingestion_log: list[IngestionThreadStatus] = Field(default_factory=list)


class EvidencePacket(BaseModel):
    claim: str = ""
    support_comments: list[EvidenceComment] = Field(default_factory=list)
    oppose_comments: list[EvidenceComment] = Field(default_factory=list)
    neutral_comments: list[EvidenceComment] = Field(default_factory=list)
    metrics: EvidenceMetrics = Field(default_factory=EvidenceMetrics)


class StanceDistribution(BaseModel):
    support: float = 0.0
    oppose: float = 0.0
    neutral: float = 0.0


class PCISubScores(BaseModel):
    historical_conflict: float = Field(ge=0, le=40, default=0.0)
    audience_divergence: float = Field(ge=0, le=30, default=0.0)
    topic_sensitivity: float = Field(ge=0, le=15, default=0.0)
    emotional_intensity: float = Field(ge=0, le=15, default=0.0)


class ExplanationOutput(BaseModel):
    support_summary: str = ""
    oppose_summary: str = ""
    disagreement_reason: str = ""
    community_divergence: str = ""
    emotional_tone: str = ""
    
    # New fields
    headline: str = ""
    controversy_level: str = ""
    executive_summary: str = ""
    key_drivers: str = ""
    neutral_summary: str = ""
    representative_support_statement: str = ""
    representative_oppose_statement: str = ""
    representative_neutral_statement: str = ""
    historical_analysis: str = ""
    audience_analysis: str = ""
    sensitivity_analysis: str = ""
    emotional_analysis: str = ""
    emotion_interpretation: str = ""
    why_not_more_controversial: str = ""
    low_controversy_reason: str = ""
    top_support_examples: list[EvidenceComment] = Field(default_factory=list)
    top_oppose_examples: list[EvidenceComment] = Field(default_factory=list)
    debugging: dict[str, Any] = Field(default_factory=dict)


class SensitivityResult(BaseModel):
    level: SensitivityLevel = "LOW"
    reason: str = ""
    domains: list[str] = Field(default_factory=list)
    dimensions: dict[str, float] = Field(default_factory=dict)
    sensitivity_score: float = 0.0


class EvidenceByStance(BaseModel):
    support: list[EvidenceComment] = Field(default_factory=list)
    oppose: list[EvidenceComment] = Field(default_factory=list)
    neutral: list[EvidenceComment] = Field(default_factory=list)


class ControversialSegment(BaseModel):
    text: str = ""
    reason: str = ""
    severity: str = "medium"
    evidence_reference: str = ""


class ContentRecommendation(BaseModel):
    issue: str = ""
    suggestion: str = ""
    example_rewrite: str = ""


class ContentAnalysisOutput(BaseModel):
    original_pci_score: float = 0.0
    corrected_pci_score: float = 0.0
    pci_reduction: float = 0.0
    corrected_sub_scores: PCISubScores
    controversial_segments: list[ControversialSegment] = Field(default_factory=list)
    recommendations: list[ContentRecommendation] = Field(default_factory=list)
    improved_text: str = ""
    overall_assessment: str = ""
    presentation_summary: str = ""


class PCIAnalysisResponse(BaseModel):
    pci_score: float = Field(ge=0, le=100, description="Polarization & Controversy Index")
    sub_scores: PCISubScores
    stance_distribution: StanceDistribution
    claim: ClaimObject
    explanation: ExplanationOutput
    top_evidence: list[EvidenceComment] = Field(default_factory=list)
    evidence: EvidenceByStance = Field(default_factory=EvidenceByStance)
    content_analysis: ContentAnalysisOutput | None = None
    ingestion_log: list[IngestionThreadStatus] = Field(default_factory=list)
    threads_analyzed: int = 0
    comments_analyzed: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)
