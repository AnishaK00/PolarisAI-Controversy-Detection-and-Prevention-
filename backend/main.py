"""POLARIS AI — Controversy Intelligence System (FastAPI)."""

from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from backend.core.constraints import DESIGN_CONSTRAINT
from pipeline import PolarisPipeline
from models.schemas import AnalyzeRequest, PCIAnalysisResponse
from utils.config import get_settings
from utils.logging_config import setup_logging

setup_logging()
logger = logging.getLogger(__name__)

app = FastAPI(
    title="POLARIS AI",
    description=(
        "Controversy Intelligence System — computes PCI (Polarization & Controversy Index) "
        "from Reddit discussions via retrieval + ML + grounded LLM reasoning."
    ),
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

pipeline = PolarisPipeline()


@app.on_event("startup")
def preload_heavy_models() -> None:
    """Warm up heavy HF models at service startup to avoid blocking the first request.

    This will attempt to instantiate the embedding encoder and emotion pipeline
    so their weights are downloaded/loaded before any incoming /analyze call.
    """
    from time import perf_counter

    logger.info("Preloading heavy models (embedding, emotion) on startup...")
    t0 = perf_counter()
    try:
        # Import lazily to avoid circular imports at module load
        from backend.services.embedding_service import _get_encoder
        from backend.services.emotion_service import _get_emotion_pipeline

        enc = _get_encoder()
        clf = _get_emotion_pipeline()

        # Emit compact JSON summaries for preloaded models to avoid verbose reprs
        import json

        preload_summary: dict = {
            "stage": "preload",
            "embedding_loaded": enc is not None,
            "embedding_class": getattr(enc, "__class__", None).__name__ if enc is not None else None,
            "emotion_loaded": clf is not None,
            "emotion_model": getattr(getattr(clf, "model", None), "__class__", None).__name__ if clf is not None else None,
        }
        logger.info(json.dumps(preload_summary))

        # Also attempt to warm the stance MNLI pipeline (BART-MNLI) so
        # zero-shot stance fallback is ready for requests.
        from backend.services.stance_service import _get_mnli_pipeline

        mnli = _get_mnli_pipeline()
        # Append MNLI info to preload summary
        try:
            preload_summary["mnli_loaded"] = mnli is not None
            preload_summary["mnli_model"] = getattr(getattr(mnli, "model", None), "__class__", None).__name__ if mnli is not None else None
            logger.info(json.dumps(preload_summary))
        except Exception:
            logger.info(json.dumps({"stage": "preload", "mnli_loaded": mnli is not None}))
    except Exception as exc:
        logger.warning("Preload hook: failed to warm models: %s", exc)
    finally:
        logger.info("Preload complete (%.2fs)", perf_counter() - t0)


@app.get("/health")
def health_check() -> dict[str, object]:
    """Basic health check for POLARIS AI service.

    Returns a small JSON blob; boolean flags are returned as native booleans.
    The previous annotation expected all strings which caused ResponseValidationError
    when booleans were returned.
    """
    settings = get_settings()
    return {
        "status": "ok",
        "service": "POLARIS AI",
        "groq_configured": bool(settings.get("groq_api_key")),
        "tavily_configured": bool(settings.get("tavily_api_key")),
        "design_constraint": DESIGN_CONSTRAINT,
    }


@app.post("/analyze", response_model=PCIAnalysisResponse)
def analyze(request: AnalyzeRequest) -> PCIAnalysisResponse:
    """
    Analyze a claim/topic and return structured PCI JSON.

    Pipeline: claim → Reddit → clean → embed → stance → emotion →
    aggregate → cross-thread → PCI → evidence → explanation.
    """
    text = request.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text cannot be empty")

    # Allow analysis to run without external LLM API keys; system will use
    # local models and heuristics as fallbacks when remote LLMs are not available.
    settings = get_settings()

    logger.info("POST /analyze — %d chars", len(text))

    try:
        return pipeline.analyze(text)
    except Exception as exc:
        logger.exception("Analysis failed")
        raise HTTPException(status_code=500, detail=f"Analysis failed: {exc}") from exc


# Legacy route alias
@app.post("/api/analyze", response_model=PCIAnalysisResponse, include_in_schema=False)
def analyze_legacy(request: AnalyzeRequest) -> PCIAnalysisResponse:
    return analyze(request)


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "backend.main:app",
        host=str(settings["api_host"]),
        port=int(settings["api_port"]),
        reload=True,
    )
