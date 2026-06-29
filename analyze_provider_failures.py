#!/usr/bin/env python3
"""
Provider Failure Analysis Report Generator
Produces comprehensive diagnostic report after pipeline run
"""

import json
import sys
from pathlib import Path
from utils.provider_health import get_health_tracker


def generate_report():
    """Generate and display comprehensive provider health report."""
    health = get_health_tracker()

    print("\n" + "=" * 80)
    print("📋 PROVIDER FAILURE ANALYSIS REPORT")
    print("=" * 80)

    print("\n" + "─" * 80)
    print("📊 PROVIDER HEALTH STATUS")
    print("─" * 80)

    groq_stats = health.get_provider("Groq")

    summary = groq_stats.get_summary()
    print(f"\nGroq:")
    print(f"  Status:                {summary['status']}")
    print(f"  Consecutive failures:  {summary['consecutive_failures']}")
    print(f"  Total failures:        {summary['total_failures']}")
    print(f"  Total successes:       {summary['total_successes']}")
    if summary["last_failure_reason"]:
        print(f"  Last failure reason:   {summary['last_failure_reason']}")

    print("\n" + "─" * 80)
    print("🔗 FALLBACK CHAIN EXECUTION")
    print("─" * 80)

    fallback_chain = health.get_fallback_chain()
    if not fallback_chain:
        print("No fallback chain recorded (all providers failed or skipped)")
    else:
        print(f"\nSequence of providers used (in order of first success):")
        for i, provider in enumerate(fallback_chain, 1):
            print(f"  {i}. {provider}")

    print("\n" + "─" * 80)
    print("🔍 ROOT CAUSE ANALYSIS")
    print("─" * 80)

    groq_ok = groq_stats.total_successes > 0

    if not groq_ok:
        print("\n❌ CRITICAL: Both providers failed!")
        print("\nPossible causes:")
        print("  1. API keys are invalid or expired")
        print("  2. Account quotas are exhausted")
        print("  3. Network connectivity issues")
        print("  4. Account suspended or billing problem")
        print("\nNext steps:")
        print("  • Verify API keys in .env file")
        print("  • Check OpenAI billing: https://platform.openai.com/account/billing/overview")
        print("  • Check Groq account: https://console.groq.com/")
        print("  • Run: python diagnose_api_keys.py")

    else:
        print(f"\n✅ Groq is working | Failures: {groq_stats.total_failures} | Successes: {groq_stats.total_successes}")

    print("\n" + "─" * 80)
    print("⏱️  PERFORMANCE IMPACT")
    print("─" * 80)

    if groq_stats.total_failures > 0:
        print(f"\nGroq failures: {groq_stats.total_failures}")

    # No OpenAI provider recommendations; system relies on Groq and local fallbacks

    print("\n" + "─" * 80)
    print("✅ RECOMMENDATIONS")
    print("─" * 80)

    recommendations = [
        "1. Monitor Groq logs and account usage (console.groq.com).",
        "2. Reduce LLM call volume if you see rate limit warnings: MAX_STANCE_LLM_COMMENTS=1",
        "3. Ensure local fallback models are available (EMOTION_MODEL, STANCE_BACKUP_MODEL).",
        "4. Monitor logs for '[rate_limiter]' messages to understand rate limit pressure",
    ]

    for rec in recommendations:
        print(f"\n{rec}")

    print("\n" + "=" * 80)
    print("End of report")
    print("=" * 80 + "\n")


def export_json(filepath: str = "provider_report.json"):
    """Export provider stats to JSON for programmatic analysis."""
    health = get_health_tracker()

    report = {
        "groq": health.get_provider("Groq").get_summary(),
        "fallback_chain": health.get_fallback_chain(),
    }

    with open(filepath, "w") as f:
        json.dump(report, f, indent=2)

    print(f"✅ Report exported to {filepath}")


if __name__ == "__main__":
    generate_report()

    if len(sys.argv) > 1 and sys.argv[1] == "--json":
        export_json()
