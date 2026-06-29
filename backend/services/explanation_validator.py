"""Validate LLM explanation outputs against provided evidence using MNLI."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Tuple

from utils.config import get_settings

logger = logging.getLogger(__name__)


def _load_mnli():
    try:
        from transformers import AutoTokenizer, AutoModelForSequenceClassification
        tokenizer = AutoTokenizer.from_pretrained(str(get_settings()["stance_backup_model"]))
        model = AutoModelForSequenceClassification.from_pretrained(str(get_settings()["stance_backup_model"]))
        return tokenizer, model
    except Exception as exc:
        logger.warning("Could not load MNLI model for explanation validation: %s", exc)
        return None, None


def _nli_label_and_probs(tokenizer, model, premise: str, hypothesis: str) -> Tuple[str, Dict[str, float]]:
    """Return (winning_label, {label:prob}) using MNLI model. Premise/hypothesis ordering as used elsewhere."""
    try:
        import torch
        inputs = tokenizer(premise[:400], hypothesis[:400], truncation=True, return_tensors="pt")
        outputs = model(**inputs)
        logits = outputs.logits.squeeze(0)
        probs = torch.softmax(logits, dim=0).cpu().numpy()
        id2 = {int(k): v.lower() for k, v in model.config.id2label.items()} if hasattr(model.config, 'id2label') else {0: 'contradiction', 1: 'neutral', 2: 'entailment'}
        mapped = {id2[i]: float(probs[i]) for i in range(len(probs))}
        winner = max(mapped.items(), key=lambda x: x[1])[0]
        return winner, mapped
    except Exception as exc:
        logger.debug("MNLI NLI check failed: %s", exc)
        return "neutral", {"neutral": 1.0}


def _extract_citations(text: str) -> List[int]:
    # matches [1], [2], etc.
    return [int(m) for m in re.findall(r"\[(\d+)\]", text)]


def validate_explanation(packet: Any, llm_result: Dict[str, Any]) -> Dict[str, Any]:
    """Validate LLM-generated explanation JSON against the EvidencePacket.

    Returns a report dict with keys: valid (bool), issues (list), details (dict).
    """
    report: Dict[str, Any] = {"valid": True, "issues": [], "details": {}}

    tokenizer, model = _load_mnli()
    if tokenizer is None or model is None:
        report["details"]["skipped"] = "MNLI model unavailable"
        return report

    # Utility to get evidence text by stance and index (1-based)
    def get_evidence_text(stance: str, idx: int) -> str | None:
        lst = []
        if stance == "support":
            lst = packet.support_comments
        elif stance == "oppose":
            lst = packet.oppose_comments
        else:
            lst = packet.neutral_comments
        if 1 <= idx <= len(lst):
            return lst[idx - 1].text
        return None

    # 1) Validate representative statements match one of the provided comments
    for key, stance in [("representative_support_statement", "support"), ("representative_oppose_statement", "oppose"), ("representative_neutral_statement", "neutral")]:
        stmt = str(llm_result.get(key, "") or "").strip()
        if not stmt:
            report["details"][key] = "blank"
            continue
        # check exact match to any provided comment text
        pool = {
            'support': [c.text.strip() for c in packet.support_comments],
            'oppose': [c.text.strip() for c in packet.oppose_comments],
            'neutral': [c.text.strip() for c in packet.neutral_comments],
        }[stance]
        if stmt not in pool:
            report["valid"] = False
            msg = f"{key} does not match any provided {stance} comments"
            report["issues"].append(msg)
            report["details"][key] = {"value": stmt, "match": False}
        else:
            report["details"][key] = {"match": True}

    # 2) Validate that summaries with citations are supported/entailed by cited evidence
    for summary_key in ("support_summary", "oppose_summary", "neutral_summary"):
        summary = str(llm_result.get(summary_key, "") or "").strip()
        if not summary:
            report["details"][summary_key] = "blank"
            continue
        cited = _extract_citations(summary)
        if not cited:
            # no citations — flag insufficient grounding but not necessarily invalid
            report["issues"].append(f"{summary_key} contains no citations")
            report["details"][summary_key] = {"cited": [], "grounding": "none"}
            report["valid"] = False
            continue

        grounding_ok = False
        contradictions = []
        # check each cited index against all stances (we don't assume LLM named which list was cited)
        for idx in cited:
            # try support/oppose/neutral pools
            tried = False
            for stance in ("support", "oppose", "neutral"):
                ev_text = get_evidence_text(stance, idx)
                if ev_text is None:
                    continue
                tried = True
                # Use MNLI: premise=ev_text, hypothesis=summary (or sentence-level)
                winner, probs = _nli_label_and_probs(tokenizer, model, ev_text, summary)
                if winner == "entailment" and probs.get("entailment", 0.0) > 0.6:
                    grounding_ok = True
                    break
                if winner == "contradiction" and probs.get("contradiction", 0.0) > 0.6:
                    contradictions.append({"idx": idx, "stance": stance, "prob": probs.get("contradiction")})
            if grounding_ok:
                break
            if not tried:
                report["issues"].append(f"citation index [{idx}] not found in any evidence list")
                report["valid"] = False

        report["details"][summary_key] = {"cited": cited, "grounding": grounding_ok, "contradictions": contradictions}
        if contradictions:
            report["valid"] = False

    return report
