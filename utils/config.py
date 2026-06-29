"""Application configuration loaded from environment variables."""

import os
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()

DEFAULT_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/122.0.0.0 Safari/537.36"
)


@lru_cache
def get_settings() -> dict[str, str | int | float | bool]:
    return {
        # OpenAI removed: rely on Groq and local models instead
        "groq_api_key": os.getenv("GROQ_API_KEY", ""),
        "groq_model": os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
        "tavily_api_key": os.getenv("TAVILY_API_KEY", ""),
        "request_user_agent": os.getenv("REQUEST_USER_AGENT", DEFAULT_BROWSER_UA),
        # High-precision test mode: max 2 threads per analysis
        "discovery_min_threads": int(os.getenv("DISCOVERY_MIN_THREADS", "0")),
        "discovery_max_threads": int(
            os.getenv(
                "DISCOVERY_MAX_THREADS",
                os.getenv("MAX_REDDIT_THREADS", "2"),
            )
        ),
        "reddit_request_delay_min": float(
            os.getenv(
                "REDDIT_REQUEST_DELAY_MIN",
                os.getenv("REDDIT_REQUEST_DELAY_SEC", "1.5"),
            )
        ),
        "reddit_request_delay_max": float(
            os.getenv(
                "REDDIT_REQUEST_DELAY_MAX",
                str(
                    float(os.getenv("REDDIT_REQUEST_DELAY_MIN", os.getenv("REDDIT_REQUEST_DELAY_SEC", "1.5")))
                    * 1.5
                ),
            )
        ),
        "embedding_model": os.getenv(
            "EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
        ),
        "emotion_model": os.getenv(
            "EMOTION_MODEL", "SamLowe/roberta-base-go_emotions"
        ),
        "stance_backup_model": os.getenv(
            "STANCE_BACKUP_MODEL", "facebook/bart-large-mnli"
        ),
        "embedding_threshold": float(os.getenv("EMBEDDING_THRESHOLD", "0.35")),
        "max_comments_per_thread": int(os.getenv("MAX_COMMENTS_PER_THREAD", "100")),
        
        # *** RATE LIMITING: Default to very conservative LLM limits ***
        "max_stance_llm_comments": int(os.getenv("MAX_STANCE_LLM_COMMENTS", "5")),
        "request_delay_between_llm_calls": float(
            os.getenv("REQUEST_DELAY_BETWEEN_LLM_CALLS", "0.5")
        ),
        "use_mock_reddit": os.getenv("USE_MOCK_REDDIT", "false").lower() == "true",
        "use_mock_analysis": os.getenv("USE_MOCK_ANALYSIS", "false").lower() == "true",
        "api_host": os.getenv("API_HOST", "0.0.0.0"),
        "api_port": os.getenv("API_PORT", "8000"),
        "backend_url": os.getenv("BACKEND_URL", "http://localhost:8000"),
        "skip_heavy_models": os.getenv("SKIP_HEAVY_MODELS", "false").lower() == "true",
    }
