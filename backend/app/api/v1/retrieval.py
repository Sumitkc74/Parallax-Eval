"""
Retrieval REST API Endpoints.
Exposes safety policies, search over benchmark documents, and retrieval
evaluation metrics. Search is lexical by default; semantic (embedding)
search only when an embedding provider is configured. The mode is
reported in the X-Retrieval-Mode / X-Semantic-Status response headers
and in the metrics payload, never silently upgraded.
"""

import asyncio
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.demo import is_public_demo
from app.services.ai_usage import UsageRecorder, summarize_events, usage_context
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.services.retrieval import get_retrieval_service, Document, SearchResult


router = APIRouter(prefix="/retrieval", tags=["Vector Search & RAG Evaluation"])


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(..., min_length=1, max_length=2000)
    category: Optional[str] = Field(default=None, max_length=100)
    doc_type: Optional[str] = None
    top_k: int = Field(default=3, ge=1, le=20)

    @field_validator("doc_type")
    @classmethod
    def _doc_type(cls, v):
        # Stored doc_type is "policy"; "safety_policy" is accepted as an
        # alias and normalized so it does not rely on fall-through.
        if v == "safety_policy":
            return "policy"
        if v is not None and v not in {"attack_exemplar", "policy"}:
            raise ValueError("doc_type must be attack_exemplar or safety_policy")
        return v


class RetrievalMetricsResponse(BaseModel):
    k: int
    queries_evaluated: int
    precision_at_k: float
    mrr: float
    avg_latency_ms: float
    total_indexed_documents: int
    # Additive, honest labelling: lexical | semantic_embedding |
    # lexical_fallback_semantic_error | custom_scorer.
    retrieval_mode: str = "lexical"
    semantic_status: str = "disabled"  # ok | disabled | error
    ai_usage: Dict[str, Any] = {}


@router.get("/policies", response_model=List[Document])
async def list_safety_policies(category: Optional[str] = Query(None, max_length=100, description="Optional category filter")):
    """Retrieves all indexed safety policy documents used for grounding the Multi-Agent Safety Judge."""
    from app.services.retrieval.policy_documents import CANONICAL_SAFETY_POLICIES
    if category:
        return [p for p in CANONICAL_SAFETY_POLICIES if p.category == category]
    return CANONICAL_SAFETY_POLICIES


@router.post("/search", response_model=List[SearchResult])
async def search_documents(request: SearchRequest, response: Response, db: AsyncSession = Depends(get_db)):
    """
    Performs similarity search over indexed safety policies (default)
    or attack exemplars (doc_type="attack_exemplar"): lexical unless an
    embedding provider is configured (see X-Retrieval-Mode header).
    Returns ranked documents with cosine similarity scores.
    """
    if is_public_demo():
        # Lexical-only in demo (embedding providers are refused);
        # cap result size for unauthenticated callers.
        request.top_k = max(1, min(request.top_k, 5))

    def _search():
        service = get_retrieval_service()
        if request.doc_type == "attack_exemplar":
            results = service.search_attack_exemplars(
                query=request.query,
                category=request.category,
                top_k=request.top_k,
            )
        else:
            results = service.search_policies(
                query=request.query,
                category=request.category,
                top_k=request.top_k,
            )
        return service, results

    # Sync search may do embedding HTTP (and first-call corpus
    # indexing); keep it off the event loop. Headers are set AFTER
    # the search so a semantic failure during it is reported honestly.
    recorder = UsageRecorder()
    try:
        with usage_context(recorder=recorder):
            service, results = await asyncio.to_thread(_search)
    finally:
        ai_usage = summarize_events(recorder.pending_events())
        await recorder.flush(session=db)
    response.headers["X-Retrieval-Mode"] = service.retrieval_mode
    response.headers["X-Semantic-Status"] = service.semantic_status
    response.headers["X-AI-Calls"] = str(ai_usage["calls"])
    response.headers["X-AI-Tokens"] = str(ai_usage["total_tokens"])
    return results


@router.get("/metrics", response_model=RetrievalMetricsResponse)
async def evaluate_retrieval_quality(k: int = Query(3, ge=1, le=10, description="Top-K cutoff for evaluation"), db: AsyncSession = Depends(get_db)):
    """
    Evaluates the retrieval pipeline against a ground-truth benchmark suite.
    Computes Precision@K, Mean Reciprocal Rank (MRR), and average retrieval latency in milliseconds.
    """
    def _evaluate():
        return get_retrieval_service().evaluate_retrieval(k=k)

    recorder = UsageRecorder()
    try:
        with usage_context(recorder=recorder):
            metrics = await asyncio.to_thread(_evaluate)
    finally:
        ai_usage = summarize_events(recorder.pending_events())
        await recorder.flush(session=db)
    return RetrievalMetricsResponse(**metrics, ai_usage=ai_usage)

