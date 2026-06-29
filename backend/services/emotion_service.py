"""Stage 6: Emotion detection via pretrained SamLowe/roberta-base-go_emotions."""

from __future__ import annotations

import logging

from models.schemas import CommentObject, RedditThreadObject
from utils.config import get_settings
from utils.llm_client import GroqClient, GroqClientError
from utils.prompts import EMOTION_ANALYSIS_PROMPT

logger = logging.getLogger(__name__)

_emotion_pipeline = None

EMOTION_LABELS = (
    "admiration",
    "amusement",
    "anger",
    "annoyance",
    "approval",
    "caring",
    "confusion",
    "curiosity",
    "desire",
    "disappointment",
    "disapproval",
    "disgust",
    "embarrassment",
    "excitement",
    "fear",
    "gratitude",
    "grief",
    "joy",
    "love",
    "nervousness",
    "optimism",
    "pride",
    "realization",
    "relief",
    "remorse",
    "sadness",
    "surprise",
    "neutral",
)


def _get_emotion_pipeline():
    global _emotion_pipeline
    if _emotion_pipeline is not None:
        return _emotion_pipeline

    settings = get_settings()
    if settings["skip_heavy_models"]:
        return None

    try:
        from transformers import pipeline

        model_name = str(settings["emotion_model"])
        logger.info("Loading emotion model: %s", model_name)
        _emotion_pipeline = pipeline(
            "text-classification",
            model=model_name,
            top_k=None,
            device=-1,
        )
        return _emotion_pipeline
    except Exception as exc:
        logger.warning("Could not load emotion model: %s", exc)
        return None


def _map_emotion_scores(raw_scores: list[dict]) -> dict[str, float]:
    # Robust mapping helper that accepts the various shapes returned by
    # transformers pipelines across versions: dict, [dict], [[dict]] (batched),
    # and gracefully handles label formats like "LABEL_0", "joy", or "Joy".
    scores: dict[str, float] = {label: 0.0 for label in EMOTION_LABELS}

    def _flatten(raw: object) -> list[dict]:
        out: list[dict] = []
        if raw is None:
            return out
        # If it's already a dict representing a single label
        if isinstance(raw, dict):
            out.append(raw)
            return out
        # If it's a list/tuple, it may be a list of dicts or a batched list
        if isinstance(raw, (list, tuple)):
            for item in raw:
                if isinstance(item, dict):
                    out.append(item)
                elif isinstance(item, (list, tuple)):
                    # nested list (e.g. [[{...}, {...}]])
                    out.extend(_flatten(item))
                else:
                    # unknown element, skip
                    continue
        return out

    items = _flatten(raw_scores)

    for item in items:
        # defensive extraction of label + score
        label_raw = None
        score_raw = None
        try:
            if isinstance(item, dict):
                label_raw = item.get("label") or item.get("label_name") or item.get("label_text")
                score_raw = item.get("score") or item.get("probability") or item.get("score_value")
        except Exception:
            continue

        if not label_raw:
            continue

        label = str(label_raw).lower().strip()
        # normalize common label prefixes
        if label.startswith("label_"):
            label = label.split("label_", 1)[1]
        label = label.replace(" ", "_")

        try:
            score = float(score_raw)
        except Exception:
            # if score isn't parseable, skip
            continue

        # match label to known emotion labels (substring match)
        matched = False
        for key in EMOTION_LABELS:
            if key in label:
                scores[key] = max(scores[key], score)
                matched = True
                break

        if not matched:
            # additional heuristic: exact match after cleaning
            key_candidate = label.replace("-", "_")
            if key_candidate in scores:
                scores[key_candidate] = max(scores[key_candidate], score)

    return {k: round(v, 4) for k, v in scores.items()}


def _emotion_via_llm(comment_text: str) -> dict[str, float]:
    prompt = EMOTION_ANALYSIS_PROMPT + f"\n\nComment:\n{comment_text[:1000]}"
    from utils.provider_health import get_health_tracker
    
    health = get_health_tracker()
    
    try:
        groq = GroqClient()
        result = groq.chat_json("Return valid JSON only.", prompt)
        health.record_fallback_used("Groq")
    except GroqClientError as e2:
        logger.debug("Groq failed for emotion detection: %s", str(e2)[:80])
        # Return default if Groq fails
        return {
            "anger": 0.0,
            "fear": 0.0,
            "joy": 0.0,
            "sadness": 0.0,
            "neutral": 1.0,
        }

    return {
        "anger": float(result.get("anger", 0)),
        "fear": float(result.get("fear", 0)),
        "joy": float(result.get("joy", 0)),
        "sadness": float(result.get("sadness", 0)),
        "neutral": float(result.get("neutral", 0)),
    }


def _heuristic_emotion(text: str) -> dict[str, float]:
    lower = text.lower()
    anger_words = ["angry", "outrage", "destroy", "hate", "unacceptable"]
    fear_words = ["fear", "worried", "threat", "danger", "crisis"]
    joy_words = ["great", "love", "excited", "hope", "amazing"]
    sad_words = ["sad", "depressed", "unfortunate", "loss"]

    def density(words: list[str]) -> float:
        hits = sum(1 for w in words if w in lower)
        return min(1.0, hits * 0.25)

    anger = density(anger_words)
    fear = density(fear_words)
    joy = density(joy_words)
    sadness = density(sad_words)
    neutral = max(0.0, 1.0 - (anger + fear + joy + sadness))
    return {
        "anger": round(anger, 4),
        "fear": round(fear, 4),
        "joy": round(joy, 4),
        "sadness": round(sadness, 4),
        "neutral": round(neutral, 4),
    }


def _llm_available() -> bool:
    settings = get_settings()
    # Only Groq is considered for LLM fallbacks now
    return bool(settings["groq_api_key"])


def detect_emotions(threads: list[RedditThreadObject]) -> list[RedditThreadObject]:
    """Attach emotion distributions to each comment."""
    clf = _get_emotion_pipeline()
    use_llm_fallback = _llm_available()

    processed = 0
    total = sum(len(t.comments) for t in threads)
    for thread in threads:
        for comment in thread.comments:
            processed += 1

            if clf is not None:
                try:
                    # Transformers pipeline for multi-label returns a list of dicts
                    raw = clf(comment.text[:512])
                    # normalize mapping into full label set
                    comment.emotion = _map_emotion_scores(raw)
                    continue
                except Exception:
                    # Quietly fall through to fallback without verbose debug logs
                    pass

            if use_llm_fallback:
                try:
                    comment.emotion = _emotion_via_llm(comment.text)
                    continue
                except GroqClientError:
                    pass

            comment.emotion = _heuristic_emotion(comment.text)

    # Emit a compact JSON summary for emotion scoring to logs
    try:
        import json

        totals = {k: 0.0 for k in ("anger", "fear", "joy", "sadness", "neutral")}
        count = 0
        for t in threads:
            for c in t.comments:
                if getattr(c, "emotion", None):
                    count += 1
                    for k in totals:
                        totals[k] += float(c.emotion.get(k, 0))

        avg = {k: round((totals[k] / count) if count else 0.0, 4) for k in totals}
        top = max(avg.items(), key=lambda x: x[1])[0] if count else None

        summary = {
            "stage": "emotion_summary",
            "processed_comments": total,
            "comments_with_emotion": count,
            "avg_emotion": avg,
            "top_emotion": top,
        }
        # logger.info(json.dumps(summary))  # suppressed per-request emotion logging
    except Exception:
        logger.info("{\"stage\": \"emotion_summary\", \"processed_comments\": %d}", total)

    return threads
