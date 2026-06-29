#!/usr/bin/env python3
"""
API Key Diagnostic Tool
Verifies OpenAI & Groq API key validity and checks account quotas.
"""

import sys
import requests
from utils.config import get_settings

def check_openai():
    """Test OpenAI API key."""
    print("\nOpenAI provider is deprecated in this deployment; skipping check.")
    return False


def check_groq():
    """Test Groq API key."""
    print("\n" + "="*60)
    print("🔍 GROQ API CHECK")
    print("="*60)
    
    settings = get_settings()
    api_key = settings["groq_api_key"]
    
    if not api_key:
        print("❌ GROQ_API_KEY is not set in .env")
        return False
    
    print(f"✓ API key found (first 10 chars: {api_key[:10]}...)")
    
    # Check if key looks valid (should start with gsk_)
    if not api_key.startswith("gsk_"):
        print("⚠️  WARNING: Key format looks incorrect (should start with gsk_)")
    
    # Test API call
    try:
        response = requests.post(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=10
        )
        
        if response.status_code == 200:
            print("✅ Groq API key is VALID")
            return True
        elif response.status_code == 401:
            print("❌ Groq API key is INVALID or EXPIRED")
            print(f"   Response: {response.json()}")
            return False
        elif response.status_code == 429:
            print("⚠️  Rate limited - API key is valid but account is rate-limited")
            print("   → Check dashboard: https://console.groq.com/")
            return True  # Key is valid, just rate-limited
        else:
            print(f"⚠️  Unexpected response: {response.status_code}")
            print(f"   Response: {response.text}")
            return False
            
    except requests.RequestException as e:
        print(f"❌ Connection error: {e}")
        return False


def main():
    print("\n" + "="*60)
    print("🧪 API DIAGNOSTIC TOOL")
    print("="*60)
    
    openai_ok = check_openai()
    groq_ok = check_groq()
    
    print("\n" + "="*60)
    print("📊 SUMMARY")
    print("="*60)
    print(f"OpenAI: {'✅ OK' if openai_ok else '❌ FAILED'}")
    print(f"Groq:   {'✅ OK' if groq_ok else '❌ FAILED'}")
    
    if not (openai_ok or groq_ok):
        print("\n❌ Both APIs are unavailable! Check your .env file.")
        return 1
    
    print("\n💡 Rate Limiting Solution Installed:")
    print("   ✓ Global rate limiter: 3 RPM per API")
    print("   ✓ Max LLM comments: 5 per analysis (adjustable in .env)")
    print("   ✓ Backoff strategy: Exponential with Retry-After header support")
    print("\n✨ Start your app and monitor logs for rate limit messages.")
    print("   If still getting 429s, reduce MAX_STANCE_LLM_COMMENTS further.")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
