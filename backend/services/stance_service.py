"""Stage 5: Stance detection — GPT-4o-mini primary, BART-MNLI backup."""

from __future__ import annotations

import logging
from functools import lru_cache

from models.schemas import ClaimObject, CommentObject, RedditThreadObject
from utils.config import get_settings
from utils.provider_manager import ProviderManager
from utils.llm_client import GroqClientError
from utils.prompts import STANCE_DETECTION_PROMPT

logger = logging.getLogger(__name__)

_stance_pipeline = None
_mnli_model = None
_mnli_tokenizer = None


def _llm_available() -> bool:
    settings = get_settings()
    # Only consider Groq as the LLM backend now; OpenAI usage removed.
    return bool(settings["groq_api_key"])


def _normalize_stance(raw: str) -> str:
    upper = raw.strip().upper()
    if "SUPPORT" in upper:
        return "SUPPORT"
    if "OPPOSE" in upper or "OPPOS" in upper:
        return "OPPOSE"
    return "NEUTRAL"


@lru_cache(maxsize=1)
def _get_mnli_pipeline():
    global _stance_pipeline
    if _stance_pipeline is not None:
        return _stance_pipeline

    settings = get_settings()
    if settings["skip_heavy_models"]:
        return None

    try:
        from transformers import pipeline

        model_name = str(settings["stance_backup_model"])
        logger.info("Loading stance backup model: %s", model_name)
        _stance_pipeline = pipeline(
            "zero-shot-classification",
            model=model_name,
            device=-1,
        )
        return _stance_pipeline
    except Exception as exc:
        logger.warning("Could not load BART-MNLI stance model: %s", exc)
        return None


def _load_mnli_model():
    """Load and cache the MNLI tokenizer+model for direct NLI inference."""
    global _mnli_model, _mnli_tokenizer
    if _mnli_model is not None and _mnli_tokenizer is not None:
        return _mnli_tokenizer, _mnli_model

    settings = get_settings()
    model_name = str(settings["stance_backup_model"])
    try:
        from transformers import AutoTokenizer, AutoModelForSequenceClassification
        import torch

        logger.info("Loading MNLI model directly for robust stance inference: %s", model_name)
        tokenizer = AutoTokenizer.from_pretrained(model_name)
        model = AutoModelForSequenceClassification.from_pretrained(model_name)
        _mnli_model = model
        _mnli_tokenizer = tokenizer
        return _mnli_tokenizer, _mnli_model
    except Exception as exc:
        logger.warning("Failed to load MNLI model/tokenizer: %s", exc)
        return None, None


def _stance_via_llm(claim: str, comment: str) -> tuple[str, float]:
    prompt = STANCE_DETECTION_PROMPT.format(claim=claim, comment=comment[:1500])
    from utils.provider_health import get_health_tracker
    
    health = get_health_tracker()
    
    try:
        manager = ProviderManager()
        result = manager.request(
            system_prompt="Return valid JSON only.",
            user_prompt=prompt,
            json=True,
        )
        # health tracking is handled inside ProviderManager
        return _normalize_stance(str(result.get("stance", "NEUTRAL"))), float(result.get("confidence", 0.7))
    except GroqClientError as e:
        logger.debug("Groq failed for stance detection, falling back to MNLI: %s", str(e)[:80])
    
    # Fall through to model-based detection
    health.record_fallback_used("BART-MNLI")
    stance, confidence = _stance_via_mnli(claim, comment)
    return stance, confidence


def _stance_via_mnli(claim: str, comment: str) -> tuple[str, float]:
    # Prefer direct MNLI model inference with explicit id2label mapping for robustness
    tokenizer, model = _load_mnli_model()
    if tokenizer is not None and model is not None:
        try:
            import torch
            from math import inf

            # Build hypothesis as a neutral statement; model trained on (premise, hypothesis)
            # We'll place the comment as premise and the claim as hypothesis to test entailment.
            inputs = tokenizer(comment[:400], claim, truncation=True, max_length=512, return_tensors="pt")
            outputs = model(**inputs)
            logits = outputs.logits.squeeze(0)
            probs = torch.softmax(logits, dim=0).cpu().numpy()

            # Map model id2label robustly to NLI labels
            id2label = {int(k): v.lower() for k, v in model.config.id2label.items()} if hasattr(model.config, 'id2label') else {0: 'contradiction', 1: 'neutral', 2: 'entailment'}
            nli_probs = { id2label[i]: float(probs[i]) for i in range(len(probs)) }

            # Map NLI to stance
            nli_to_stance = {'entailment': 'SUPPORT', 'contradiction': 'OPPOSE', 'neutral': 'NEUTRAL'}
            stance_probs = { nli_to_stance.get(k, 'NEUTRAL'): v for k,v in nli_probs.items() }

            # Configurable thresholds
            settings = get_settings()
            top_p_thresh = float(settings.get('stance_top_prob_threshold', 0.45))
            margin_thresh = float(settings.get('stance_margin_threshold', 0.15))

            # Decide final label with margin logic
            sorted_probs = sorted(stance_probs.items(), key=lambda x: x[1], reverse=True)
            top_label, top_prob = sorted_probs[0]
            second_prob = sorted_probs[1][1] if len(sorted_probs) > 1 else 0.0
            if top_prob < top_p_thresh or (top_prob - second_prob) < margin_thresh:
                return 'NEUTRAL', float(top_prob)
            return top_label, float(top_prob)
        except Exception as exc:
            logger.warning("Direct MNLI inference failed, falling back to pipeline: %s", exc)

    # Fallback: use zero-shot pipeline (existing behavior)
    clf = _get_mnli_pipeline()
    if clf is None:
        return _heuristic_stance(claim, comment)

    labels = ["supports the claim", "opposes the claim", "neutral or unclear"]
    result = clf(comment[:512], candidate_labels=labels, hypothesis_template="This comment {}.")
    label = result["labels"][0]
    score = float(result["scores"][0])

    if "supports" in label:
        return "SUPPORT", score
    if "opposes" in label:
        return "OPPOSE", score
    return "NEUTRAL", score


def _heuristic_stance(claim: str, comment: str) -> tuple[str, float]:
    lower = comment.lower()
    support_markers = ["agree", "true", "correct", "yes", "support", "absolutely", "definitely"]
    oppose_markers = ["disagree", "wrong", "false", "no", "never", "overblown", "fear", "angry", "destroy"]
    claim_words = set(claim.lower().split())

    support_hits = sum(1 for m in support_markers if m in lower)
    oppose_hits = sum(1 for m in oppose_markers if m in lower)
    overlap = len(claim_words & set(lower.split())) / max(len(claim_words), 1)

    if oppose_hits > support_hits:
        return "OPPOSE", min(0.9, 0.5 + oppose_hits * 0.1)
    if support_hits > oppose_hits:
        return "SUPPORT", min(0.9, 0.5 + support_hits * 0.1)
    if overlap > 0.3:
        return "NEUTRAL", 0.5 + overlap * 0.2
    return "NEUTRAL", 0.4


def detect_stances(
    claim: ClaimObject,
    threads: list[RedditThreadObject],
) -> list[RedditThreadObject]:
    """Classify stance for each comment; LLM only sees claim + single comment."""
    settings = get_settings()
    max_llm = int(settings["max_stance_llm_comments"]) if _llm_available() else 0

    all_comments: list[CommentObject] = []
    for thread in threads:
        all_comments.extend(thread.comments)

    all_comments.sort(
        key=lambda c: (c.embedding_score, c.upvotes is not None, c.upvotes or 0),
        reverse=True,
    )
    llm_eligible = {id(c) for c in all_comments[:max_llm]}

    processed = 0
    total = len(all_comments)
    for thread in threads:
        for comment in thread.comments:
            processed += 1
            if processed % 10 == 0:
                logger.info("Stance detection progress: %d/%d comments...", processed, total)
                
            if id(comment) in llm_eligible and max_llm > 0:
                try:
                    stance, confidence = _stance_via_llm(claim.claim, comment.text)
                except GroqClientError as e:
                    if processed % 10 == 1:  # don't spam errors
                        logger.warning("LLM API failed (rate limit/error), falling back to MNLI/heuristic: %s", e)
                    stance, confidence = _stance_via_mnli(claim.claim, comment.text)
            else:
                stance, confidence = _heuristic_stance(claim.claim, comment.text)

            comment.stance = stance
            comment.confidence = round(confidence, 3)

    return threads
