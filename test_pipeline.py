import sys
import os
import json

# Add project root to Python path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from models.schemas import ClaimObject, CommentObject
from backend.services.reddit_service import _mock_threads
from backend.services.historical_service import compute_historical_score
from backend.services.sensitivity_service import classify_sensitivity
from backend.services.emotional_intensity_service import compute_emotional_intensity
from backend.services.audience_divergence_service import compute_audience_divergence

def test_dimensions():
    claim_text = "AI will replace programmers"
    claim = ClaimObject(
        claim=claim_text,
        keywords=["AI", "replace", "programmers"],
        topic="Technology"
    )
    
    print(f"--- ANALYZING CLAIM: '{claim_text}' ---\n")
    
    # 1. Topic Sensitivity (No Reddit data needed)
    print("[1] Computing Topic Sensitivity...")
    sens_result = classify_sensitivity(claim_text)
    print(f"Overall Sensitivity Score: {sens_result.sensitivity_score:.4f}")
    print(f"Discovered Domains: {sens_result.domains}")
    print(f"Dimensions: {json.dumps(sens_result.dimensions, indent=2)}")
    
    # 2. Retrieve mock threads and add fake emotions/stances
    print("\n[2] Retrieving mock Reddit data...")
    threads = _mock_threads(claim)
    print(f"Retrieved {len(threads)} threads.")
    
    # Inject fake stance and emotions since we bypassed the NLP stages for this standalone test
    import random
    for thread in threads:
        for comment in thread.comments:
            # Assign stance based on the template used in mock_threads
            if "agree" in comment.text.lower() or "supports" in comment.text.lower():
                comment.stance = "SUPPORT"
                comment.emotion = {"joy": 0.6, "anger": 0.1, "neutral": 0.3}
            elif "disagree" in comment.text.lower() or "destroy" in comment.text.lower():
                comment.stance = "OPPOSE"
                comment.emotion = {"anger": 0.7, "fear": 0.5, "neutral": 0.1}
            else:
                comment.stance = "NEUTRAL"
                comment.emotion = {"neutral": 0.8, "surprise": 0.2}

    # 3. Historical Discussion
    print("\n[3] Computing Historical Discussion...")
    hist_result = compute_historical_score(threads)
    print(f"Overall Historical Score: {hist_result.score:.4f}")
    print(f"Volume Saturation:   {hist_result.volume_saturation:.4f}")
    print(f"Temporal Span:       {hist_result.temporal_span:.4f}")
    print(f"Temporal Recurrence: {hist_result.temporal_recurrence:.4f}")
    print(f"Temporal Distribution:{hist_result.temporal_distribution:.4f}")
    print(f"Community Breadth:   {hist_result.community_breadth:.4f}")

    # 4. Emotional Intensity
    print("\n[4] Computing Emotional Intensity...")
    emo_result = compute_emotional_intensity(threads)
    print(f"Overall Emotional Score: {emo_result.score:.4f}")
    print(f"Support Charge: {emo_result.support_charge:.4f}")
    print(f"Oppose Charge:  {emo_result.oppose_charge:.4f}")
    print(f"Neutral Charge: {emo_result.neutral_charge:.4f}")

    # 5. Audience Divergence
    print("\n[5] Computing Audience Divergence...")
    div_result = compute_audience_divergence(threads)
    print(f"Overall Divergence Score: {div_result.score:.4f}")
    print(f"Communities Analyzed: {div_result.num_communities_analyzed}")
    print(f"Reason: {div_result.divergence_reason}")

if __name__ == "__main__":
    test_dimensions()
