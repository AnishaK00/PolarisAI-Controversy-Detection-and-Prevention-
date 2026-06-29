"""POLARIS AI pipeline orchestration — strict stage order."""

from __future__ import annotations

import logging

from backend.core.constraints import DESIGN_CONSTRAINT
from backend.services.aggregation_service import (
    aggregate_threads,
    average_emotion_intensity,
    cross_thread_analysis,
)
from backend.services.claim_service import extract_claim
from backend.services.comment_cleaner import clean_threads
from backend.services.embedding_service import filter_by_embedding
from backend.services.emotion_service import detect_emotions
from backend.services.evidence_service import (
    build_classified_evidence,
    build_evidence_packet,
    top_evidence_comments,
)
from backend.services.explanation_service import generate_explanation
from backend.services.content_analysis_service import generate_content_analysis
from backend.services.pci_engine import compute_pci_scores, total_pci
from backend.services.reddit_service import retrieve_threads
from backend.services.sensitivity_service import classify_sensitivity
from backend.services.stance_service import detect_stances
from backend.services.historical_service import compute_historical_score
from backend.services.emotional_intensity_service import compute_emotional_intensity
from backend.services.audience_divergence_service import compute_audience_divergence
from models.schemas import PCIAnalysisResponse

logger = logging.getLogger(__name__)


class PolarisPipeline:
    """
    Multi-stage controversy intelligence pipeline.

    Design constraint: {constraint}
    """.format(constraint=DESIGN_CONSTRAINT)

    def analyze(self, text: str) -> PCIAnalysisResponse:
        import time
        from utils.config import get_settings

        t_pipeline = time.perf_counter()
        logger.info("POLARIS pipeline started")

        # --- SMART MATCHING AND MOCK RETRIEVAL ---
        settings = get_settings()
        if settings.get("use_mock_analysis"):
            try:
                import json
                import re
                from pathlib import Path

                def normalize_text(val: str) -> str:
                    val = val.lower()
                    # Remove punctuation noise
                    val = re.sub(r'[^\w\s]', '', val)
                    # Collapse multiple spaces and trim
                    val = re.sub(r'\s+', ' ', val).strip()
                    return val

                normalized_input = normalize_text(text)

                mock_file = Path(__file__).resolve().parent / "mock_data" / "analyses.json"
                if mock_file.exists():
                    with open(mock_file, "r", encoding="utf-8") as f:
                        mock_data = json.load(f)

                    matched_entry = None
                    for entry in mock_data:
                        orig_statement = entry.get("original_statement", "")
                        if normalize_text(orig_statement) == normalized_input:
                            matched_entry = entry
                            break

                    if matched_entry:
                        logger.info("Mock analysis mode: Found match for statement: %r", text)
                        response_dict = dict(matched_entry)
                        response_dict.pop("original_statement", None)
                        
                        # Return immediately, bypassing all downstream pipeline operations
                        result = PCIAnalysisResponse.parse_obj(response_dict)
                        # Add a small mock identification flag to metadata for debugging/UI visibility
                        if not result.metadata:
                            result.metadata = {}
                        result.metadata["is_mock_response"] = True
                        return result
                    else:
                        logger.info("Mock analysis mode: No match for statement: %r. Falling back to real pipeline.", text)
                else:
                    logger.warning("USE_MOCK_ANALYSIS=true but mock_data/analyses.json not found at %s. Falling back to real pipeline.", mock_file)
            except Exception as e:
                logger.exception("Failed to process mock matching, falling back to real pipeline")
        # ----------------------------------------

        def _stage(name: str):
            """Log stage start and return a finisher that logs elapsed time."""
            t0 = time.perf_counter()
            logger.info("[STAGE START] %s", name)
            return t0

        def _done(name: str, t0: float, extra: str = ""):
            elapsed = time.perf_counter() - t0
            logger.info("[STAGE DONE ] %s — %.2fs%s", name, elapsed, f" | {extra}" if extra else "")

        # 1. Claim Extraction (LLM)
        t0 = _stage("1. Claim Extraction (LLM)")
        claim = extract_claim(text)
        _done("1. Claim Extraction", t0, f"claim={claim.claim!r}")

        # Log and print extracted claim details for terminal visibility
        try:
            logger.info("Extracted Claim: %s", claim.claim)
            logger.info("Extracted Topic: %s", claim.topic)
            logger.info("Extracted Keywords: %s", claim.keywords)
            print(f"\n[EXTRACTED CLAIM] {claim.claim}\n[TOPIC] {claim.topic}\n[KEYWORDS] {', '.join(claim.keywords or [])}\n")
        except Exception:
            logger.exception("Failed to print claim metadata to terminal")

        # 2. Reddit Multi-thread Retrieval (API)
        t0 = _stage("2. Reddit Multi-thread Retrieval")
        ingestion = retrieve_threads(claim)
        threads = ingestion.threads
        ingestion_log = ingestion.ingestion_log
        _done("2. Reddit Retrieval", t0, f"threads={len(threads)}, log_entries={len(ingestion_log)}")

        # Print retrieved thread information for debug logs
        logger.info("================ RETRIEVAL LOGS ================")
        for t in threads:
            logger.info(
                "Thread ID: %s | Subreddit: r/%s | Created UTC: %.1f | Comments: %d | Title: %s",
                t.thread_id,
                t.subreddit,
                t.created_utc,
                len(t.comments),
                t.title,
            )
        unique_subs = {t.subreddit for t in threads if t.subreddit} | {
            c.subreddit for t in threads for c in t.comments if c.subreddit
        }
        total_comments_extracted = sum(len(t.comments) for t in threads)
        logger.info(
            "Summary: Total Comments: %d | Unique Subreddits: %d",
            total_comments_extracted,
            len(unique_subs),
        )
        logger.info("================================================")

        major_thread_url = ""
        if threads:
            major_thread = max(threads, key=lambda t: len(t.comments))
            major_thread_url = major_thread.url
            logger.info("Major thread URL identified: %s", major_thread_url)
            print(f"\n[RETRIEVED MAJOR THREAD URL]: {major_thread_url}\n")

        # 3. Comment Cleaning + Deduplication
        t0 = _stage("3. Comment Cleaning + Deduplication")
        pre_clean = sum(len(t.comments) for t in threads)
        threads = clean_threads(threads)
        post_clean = sum(len(t.comments) for t in threads)
        _done("3. Comment Cleaning", t0, f"comments {pre_clean} → {post_clean}")

        # 4. Embedding-based Filtering
        t0 = _stage("4. Embedding-based Filtering")
        threads = filter_by_embedding(claim, threads)
        post_embed = sum(len(t.comments) for t in threads)
        _done("4. Embedding Filter", t0, f"comments after filter={post_embed}")

        # 5. Stance Detection (LLM / zero-shot)
        t0 = _stage("5. Stance Detection (LLM)")
        threads = detect_stances(claim, threads)
        _done("5. Stance Detection", t0)

        # Print Stance Logs
        logger.info("================ STANCE LOGS ================")
        support_cnt = sum(1 for t in threads for c in t.comments if c.stance == "SUPPORT")
        oppose_cnt = sum(1 for t in threads for c in t.comments if c.stance == "OPPOSE")
        neutral_cnt = sum(1 for t in threads for c in t.comments if c.stance == "NEUTRAL")
        total_stance_cnt = max(1, support_cnt + oppose_cnt + neutral_cnt)
        logger.info("Support Count: %d | Oppose Count: %d | Neutral Count: %d", support_cnt, oppose_cnt, neutral_cnt)
        logger.info(
            "Support Ratio: %.2f | Oppose Ratio: %.2f | Neutral Ratio: %.2f",
            support_cnt / total_stance_cnt,
            oppose_cnt / total_stance_cnt,
            neutral_cnt / total_stance_cnt,
        )
        logger.info("=============================================")

        # 6. Emotion Detection (pretrained model)
        t0 = _stage("6. Emotion Detection")
        threads = detect_emotions(threads)
        _done("6. Emotion Detection", t0)

        # 7. Thread-level aggregation
        t0 = _stage("7. Thread-level Aggregation")
        thread_stats = aggregate_threads(threads)
        _done("7. Aggregation", t0, f"stats={len(thread_stats)}")

        # 8. Cross-thread analysis
        t0 = _stage("8. Cross-thread Analysis")
        cross = cross_thread_analysis(threads, thread_stats)
        _done("8. Cross-thread", t0)

        # 9. PCI scoring engine (V2 redesign)
        t0 = _stage("9. PCI Scoring Engine")
        sensitivity = classify_sensitivity(claim.claim)
        
        hist_result = compute_historical_score(threads, claim)
        div_result = compute_audience_divergence(threads)
        emo_result = compute_emotional_intensity(threads)
        
        sub_scores = compute_pci_scores(
            historical_raw=hist_result.score,
            audience_raw=div_result.score,
            sensitivity_raw=sensitivity.sensitivity_score,
            emotional_raw=emo_result.score,
        )
        pci = total_pci(sub_scores)
        _done("9. PCI Scoring", t0, f"PCI={pci:.1f}")

        # Print Emotion Logs
        logger.info("================ EMOTION LOGS ================")
        all_emotions = {}
        total_comments = sum(len(t.comments) for t in threads)
        for t in threads:
            for c in t.comments:
                for k, v in c.emotion.items():
                    all_emotions[k] = all_emotions.get(k, 0.0) + float(v)
        avg_emotions = {k: round(v / max(1, total_comments), 4) for k, v in all_emotions.items()}
        logger.info("Emotion Distribution: %s", avg_emotions)
        logger.info("Average Emotion Intensity: %.4f", emo_result.score)
        logger.info("==============================================")

        # Print Historical Logs
        logger.info("================ HISTORICAL LOGS ================")
        logger.info("Volume Component: %.4f", hist_result.volume_saturation)
        logger.info("Breadth Component: %.4f", hist_result.community_breadth)
        logger.info("Longevity Component: %.4f", hist_result.temporal_span)
        logger.info("Recurrence Component: %.4f", hist_result.temporal_recurrence)
        logger.info("Historical Raw: %.4f", hist_result.score)
        logger.info("Historical Final: %.2f / 40", sub_scores.historical_conflict)
        logger.info("Groq Outputs: %s", hist_result.reasoning)
        logger.info("=================================================")

        # Print Audience Logs
        logger.info("================ AUDIENCE LOGS ================")
        from collections import defaultdict
        sub_counts = defaultdict(lambda: {"SUPPORT": 0, "OPPOSE": 0, "NEUTRAL": 0})
        for t in threads:
            for c in t.comments:
                sub_counts[c.subreddit][(c.stance or "NEUTRAL").upper()] += 1
        sub_info = {}
        for sub, counts in sub_counts.items():
            dominant = max(counts, key=counts.get)
            sub_info[sub] = {"total": sum(counts.values()), "dominant": dominant}
        logger.info("Subreddit Counts: %s", sub_info)
        logger.info("Entropy Details: %s", div_result.divergence_reason)
        logger.info("Audience Raw: %.4f", div_result.score)
        logger.info("Audience Final: %.2f / 30", sub_scores.audience_divergence)
        logger.info("===============================================")

        # Print Sensitivity Logs
        logger.info("================ SENSITIVITY LOGS ================")
        logger.info("Sensitivity Category: %s", sensitivity.level)
        logger.info("Sensitivity Raw: %.4f", sensitivity.sensitivity_score)
        logger.info("Sensitivity Final: %.2f / 15", sub_scores.topic_sensitivity)
        logger.info("==================================================")

        # Print PCI Logs
        pci_debug_str = f"""
================ PCI DEBUG ================

Historical:
Volume: {hist_result.volume_saturation:.4f}
Breadth: {hist_result.community_breadth:.4f}
Longevity: {hist_result.temporal_span:.4f}
Recurrence: {hist_result.temporal_recurrence:.4f}
Final: {sub_scores.historical_conflict:.2f} / 40

Audience:
Raw: {div_result.score:.4f}
Final: {sub_scores.audience_divergence:.2f} / 30

Sensitivity:
Raw: {sensitivity.sensitivity_score:.4f}
Final: {sub_scores.topic_sensitivity:.2f} / 15

Emotion:
Raw: {emo_result.score:.4f}
Final: {sub_scores.emotional_intensity:.2f} / 15

TOTAL PCI:
{pci:.2f} / 100

===========================================
"""
        logger.info(pci_debug_str)
        print(pci_debug_str)

        # 10. Evidence packet builder
        t0 = _stage("10. Evidence Packet Builder")
        evidence = build_evidence_packet(claim.claim, threads, sub_scores)
        _done("10. Evidence Packet", t0)

        # 11. Explanation generator (LLM grounded only)
        all_emotions = {}
        total_comments = sum(len(t.comments) for t in threads)
        for t in threads:
            for c in t.comments:
                for k, v in c.emotion.items():
                    all_emotions[k] = all_emotions.get(k, 0.0) + float(v)
        avg_emotions = {k: round(v / max(1, total_comments), 4) for k, v in all_emotions.items()}

        debugging_payload = {
            "pci": round(pci, 2),
            "historical": {
                "volume": round(hist_result.volume_saturation, 4),
                "breadth": round(hist_result.community_breadth, 4),
                "longevity": round(hist_result.temporal_span, 4),
                "recurrence": round(hist_result.temporal_recurrence, 4),
                "final": round(sub_scores.historical_conflict, 2)
            },
            "audience": {
                "support_pct": round(cross.stance_distribution.support * 100, 2),
                "oppose_pct": round(cross.stance_distribution.oppose * 100, 2),
                "neutral_pct": round(cross.stance_distribution.neutral * 100, 2),
                "entropy": round(cross.subreddit_entropy, 4),
                "final": round(sub_scores.audience_divergence, 2)
            },
            "emotion": {
                "support_charge": round(emo_result.support_charge, 4),
                "oppose_charge": round(emo_result.oppose_charge, 4),
                "neutral_charge": round(emo_result.neutral_charge, 4),
                "final": round(sub_scores.emotional_intensity, 2)
            },
            "sensitivity": {
                "category": sensitivity.level.upper(),
                "raw": round(sensitivity.sensitivity_score, 4),
                "final": round(sub_scores.topic_sensitivity, 2)
            }
        }

        explanation = generate_explanation(
            packet=evidence,
            pci_score=pci,
            emotion_distribution=avg_emotions,
            debugging_payload=debugging_payload,
        )

        # 12. Content coaching — user text vs PCI metrics and evidence instances
        classified = build_classified_evidence(threads)
        top_evidence = top_evidence_comments(threads)
        content_analysis = generate_content_analysis(
            user_text=text,
            claim=claim.claim,
            pci_score=pci,
            sub_scores=sub_scores,
            stance_distribution=cross.stance_distribution,
            explanation=explanation,
            top_evidence=top_evidence,
            oppose_instances=classified.oppose[:5],
            support_instances=classified.support[:5],
        )

        comments_count = sum(len(t.comments) for t in threads)

        total_elapsed = time.perf_counter() - t_pipeline
        logger.info("POLARIS pipeline complete — PCI=%.1f — total %.2fs", pci, total_elapsed)

        return PCIAnalysisResponse(
            pci_score=pci,
            sub_scores=sub_scores,
            stance_distribution=cross.stance_distribution,
            claim=claim,
            explanation=explanation,
            top_evidence=top_evidence_comments(threads),
            evidence=classified,
            content_analysis=content_analysis,
            threads_analyzed=len(threads),
            comments_analyzed=comments_count,
            metadata={
                "sensitivity_level": sensitivity.level,
                "sensitivity_reason": sensitivity.reason,
                "subreddit_entropy": cross.subreddit_entropy,
                "design_constraint": DESIGN_CONSTRAINT,
                "ingestion_mode": "json_with_rss_fallback",
                "threads_requested": len(ingestion_log),
                "threads_succeeded": len(threads),
                "json_provided_count": sum(1 for s in ingestion_log if s.json_provided),
                "rss_provided_count": sum(1 for s in ingestion_log if s.rss_provided),
                "rss_fallback_count": sum(
                    1 for s in ingestion_log if s.extraction_source == "rss"
                ),
                "total_pipeline_seconds": round(total_elapsed, 2),
                "major_thread_url": major_thread_url,
            },
        )
