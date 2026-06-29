import sys
import os
import json

# Add project root to Python path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from models.schemas import ClaimObject
from backend.services.reddit_service import _mock_threads
from backend.services.historical_service import compute_historical_score
from utils.config import get_settings

def test_historical():
    claim = ClaimObject(
        claim="AI will replace programmers",
        keywords=["AI", "replace", "programmers"],
        topic="Technology"
    )
    
    # 1. Retrieve mock threads
    print("Retrieving mock threads...")
    threads = _mock_threads(claim)
    print(f"Retrieved {len(threads)} threads.")
    
    for t in threads:
        print(f" - Thread: {t.title} (UTC: {t.created_utc:.0f}) with {len(t.comments)} comments")
        
    # 2. Compute historical score
    print("\nComputing Historical Score...")
    result = compute_historical_score(threads)
    
    print("\n=== HISTORICAL DISCUSSION SCORES ===")
    print(f"Overall Score (0-1): {result.score:.4f}")
    print(f"Volume Saturation:   {result.volume_saturation:.4f}")
    print(f"Temporal Span:       {result.temporal_span:.4f}")
    print(f"Temporal Recurrence: {result.temporal_recurrence:.4f}")
    print(f"Temporal Distribution: {result.temporal_distribution:.4f}")
    print(f"Community Breadth:   {result.community_breadth:.4f}")
    print("====================================")

if __name__ == "__main__":
    test_historical()
