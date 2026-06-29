"""Exact LLM prompt templates for POLARIS AI (structured inputs only)."""

# 2.1 Claim extraction
CLAIM_EXTRACTION_PROMPT = """Extract structured information from this input.

Return JSON ONLY.

Input:
{text}

Output format:
{{
  "claim": "...",
  "keywords": ["..."],
  "topic": "..."
}}"""

# Step 0 — Reddit query expansion
QUERY_EXPANSION_PROMPT = """Convert this claim into 5-8 semantically diverse Reddit search queries.

Rules:
- Preserve the meaning of the claim
- Include debate-style variations (pro/con phrasing)
- Use phrasing typical of Reddit discussions
- Do NOT repeat identical keyword sets across queries
- Each query should be suitable for web search with site:reddit.com

Claim: {claim}
Topic: {topic}
Keywords: {keywords}

Return JSON ONLY:
{{
  "queries": [
    "query 1",
    "query 2"
  ]
}}"""

# 2.2 Stance detection
STANCE_DETECTION_PROMPT = """You are a stance classification system.

Given:

CLAIM:
{claim}

COMMENT:
{comment}

Classify stance:

- SUPPORT (agrees with claim)
- OPPOSE (disagrees with claim)
- NEUTRAL (unclear or irrelevant)

Return JSON ONLY:
{{
  "stance": "",
  "confidence": 0-1
}}"""

# 2.3 Emotion analysis (optional LLM fallback)
EMOTION_ANALYSIS_PROMPT = """Analyze emotional tone of this comment.

Return JSON:
{{
  "anger": 0-1,
  "fear": 0-1,
  "joy": 0-1,
  "sadness": 0-1,
  "neutral": 0-1
}}"""

# 2.4 Sensitivity classification
SENSITIVITY_CLASSIFICATION_PROMPT = """Analyze the sensitivity of the subject matter implicated by this claim.

Discover the semantic domains involved, and rate sensitivity across dimensions:
- identity
- belief_system
- social_conflict
- rights
- ethics

Output valid JSON exactly matching:
{{
  "domains": ["domain1", "domain2"],
  "dimensions": {{
    "identity": <float 0.0 to 1.0>,
    "belief_system": <float 0.0 to 1.0>,
    "social_conflict": <float 0.0 to 1.0>,
    "rights": <float 0.0 to 1.0>,
    "ethics": <float 0.0 to 1.0>
  }}
}}

Claim:
{claim}"""

# 2.5 Explanation (grounded in evidence packet only)
EXPLANATION_PROMPT = """You are a controversy analysis explanation engine.

RULES:
- ONLY use provided evidence (comments, metrics, and emotion distribution).
- DO NOT hallucinate. Do not quote or refer to any comments or facts not explicitly provided in the input.
- DO NOT add external knowledge.
 - When summarizing support/oppose/neutral arguments, cite evidence by its numbered index from the provided lists (e.g., "[1]", "[2]").
 - If the evidence is insufficient to support a claim or summary, state exactly "insufficient evidence" for that section.

TASK:
Generate a structured JSON output with the following narrative fields:
1. "headline": A short, catchy headline summarizing the controversy or topic.
2. "executive_summary": A concise high-level overview of the controversy.
3. "key_drivers": Main factors driving the controversy.
4. "support_summary": Summary of supporting views.
5. "oppose_summary": Summary of opposing views.
6. "neutral_summary": Summary of neutral/undecided views.
7. "representative_support_statement": Select a representative comment supporting the claim from the SUPPORT COMMENTS. It must be human-readable, NOT the longest and NOT the shortest comment, and avoid profanity-only comments. Return the exact comment text. If none, return "".
8. "representative_oppose_statement": Select a representative comment opposing the claim from the OPPOSE COMMENTS. It must be human-readable, NOT the longest and NOT the shortest comment, and avoid profanity-only comments. Return the exact comment text. If none, return "".
9. "representative_neutral_statement": Select a representative comment showing a neutral/moderate view from the NEUTRAL COMMENTS. It must be human-readable, NOT the longest and NOT the shortest comment, and avoid profanity-only comments. Return the exact comment text. If none, return "".
10. "historical_analysis": Explanation of the historical aspect based on the historical metrics.
11. "audience_analysis": Explanation of the audience/divergence aspect based on the audience metrics.
12. "sensitivity_analysis": Explanation of the topic sensitivity aspect based on the sensitivity metrics.
13. "emotional_analysis": Explanation of the emotional intensity aspect based on emotional metrics.
14. "emotion_interpretation": Human-readable interpretation of the emotion distribution.
15. "why_not_more_controversial": Explanation of why the topic is not more controversial (always generate this).
16. "low_controversy_reason": If PCI_SCORE is less than 35, provide a concise one-sentence explanation of why this topic is not highly controversial. If PCI_SCORE >= 35, return "".

INPUT:

CLAIM:
{claim}

PCI_SCORE:
{pci_score}

EMOTION_DISTRIBUTION:
{emotion_distribution}

SUPPORT COMMENTS:
{support_comments}

OPPOSE COMMENTS:
{oppose_comments}

NEUTRAL COMMENTS:
{neutral_comments}

METRICS:
{metrics}

OUTPUT JSON:
{{
  "headline": "",
  "executive_summary": "",
  "key_drivers": "",
  "support_summary": "",
  "oppose_summary": "",
  "neutral_summary": "",
  "representative_support_statement": "",
  "representative_oppose_statement": "",
  "representative_neutral_statement": "",
  "historical_analysis": "",
  "audience_analysis": "",
  "sensitivity_analysis": "",
  "emotional_analysis": "",
  "emotion_interpretation": "",
  "why_not_more_controversial": "",
  "low_controversy_reason": "",
  "suggested_less_controversial_statement": "",
  "suggestion_headline": ""
}}"""


# 2.6 Content Coaching (user text vs metrics and evidence)
CONTENT_COACHING_PROMPT = """You are a professional content coach and editor.

Your task is to analyze the user's written text against the computed controversy metrics and Reddit discussion evidence. Provide constructive feedback to make the text more balanced, nuanced, and less polarizing.

User Text:
{user_text}

Claim identified:
{claim}

Computed controversy metrics:
- PCI Score: {pci_score}/100 (Level: {pci_level})
- Historical Conflict: {historical_conflict}/40
- Audience Divergence: {audience_divergence}/30
- Topic Sensitivity: {topic_sensitivity}/15
- Emotional Intensity: {emotional_intensity}/15
- Stance Distribution: Support: {support_pct}%, Oppose: {oppose_pct}%, Neutral: {neutral_pct}%

Disagreement Reason:
{disagreement_reason}

Reddit Evidence Comments:
Top evidence comments:
{top_evidence}

Supporting comments:
{support_instances}

Opposing comments:
{oppose_instances}

Return a valid JSON object ONLY containing:
{{
  "controversial_segments": [
    {{
      "text": "exact substring from user text",
      "reason": "why this segment is controversial/polarizing based on the metrics/evidence",
      "severity": "low/medium/high",
      "evidence_reference": "brief summary of opposing Reddit evidence"
    }}
  ],
  "recommendations": [
    {{
      "issue": "specific wording/framing issue",
      "suggestion": "how to reframe or qualify it",
      "example_rewrite": "rewritten segment example"
    }}
  ],
  "emotional_reduction_factor": <float 0.0 to 0.9 representing how much emotional charge can be reduced by applying the recommendations>,
  "improved_text": "the complete improved version of user_text, using qualified language, acknowledging opposing views, and maintaining a neutral tone",
  "overall_assessment": "overall assessment of the text and how it aligns with the controversy evidence",
  "presentation_summary": "one or two sentence summary of key recommendations"
  ,
  "suggested_less_controversial_statement": "",
  "suggestion_headline": ""
}}

Finally, on a NEW LINE output JSON ONLY with the exact format below (no extra text or explanation):
{{"revised_claim": ""}}

The value of `revised_claim` MUST follow these rules exactly:
1. Preserve the core meaning and intent of the original statement.
2. Preserve the claim type (statement stays a statement, question stays a question).
3. Keep the rewritten claim approximately the same length as the original (maximum ±30% length difference).
4. Do NOT generate explanations, essays, arguments, or supporting context — output only the single concise claim.
5. Do NOT introduce new information or claims.
6. Reduce absolutist, emotionally charged, speculative, or polarizing language.
7. Prefer rewording, hedging, qualification, or neutral phrasing.
8. The output must be a single concise claim (one sentence preferred).
9. The revised claim should be semantically similar enough to replace the original in the same discussion.

Return the single JSON object on one line and nothing else.
"""

# 2.7 Dedicated less-controversial rewrite prompt (strict output)
LESS_CONTROVERSIAL_PROMPT = """You are a controversy-reduction editor.

INPUT:
Original claim: {claim}

TASK:
Produce a single, concise, less-controversial rewrite of the `Original claim` that preserves its meaning and type while reducing polarizing language.

REQUIREMENTS:
- Preserve core meaning and intent.
- Keep the same claim type (statement/question).
- Length must be within ±30% of original.
- Do NOT add explanations or new information.
- Reduce absolutist/emotional/speculative language; prefer hedging and neutral phrasing.
- Output must be a single concise claim (one sentence preferred).

OUTPUT FORMAT (JSON ONLY):
{{
  "revised_claim": ""
}}
"""
