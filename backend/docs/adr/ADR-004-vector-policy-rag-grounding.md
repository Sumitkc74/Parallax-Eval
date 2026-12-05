# ADR-004: Vector Policy Grounding (RAG) vs. Static Few-Shot Prompting

> **Status note (implementation reality):** the shipped retrieval is
> lexical by default (subword n-gram/TF cosine over the built-in corpus,
> no embeddings or vector database), judge-side policy lookup is
> internal/opt-in (`use_rag_policy`, off by default), and semantic
> embedding search exists only with an optional configured embedding
> provider (`EMBEDDING_PROVIDER`, off by default). The historical title
> is kept for ADR continuity.

## Status
**Accepted**

## Context
Safety evaluation of low-resource languages (e.g., Nepali) poses unique challenges: safety guidelines often vary significantly across legal jurisdictions (e.g., Nepal's Privacy Act 2075 vs GDPR, localized banking terminology like चिठ्ठा scams vs. Western lottery scams). Hardcoding all guidelines into a single prompt blows up context window size, increases token costs, and induces prompt confusion. Conversely, omitting specific guidelines causes the LLM Judge to hallucinate or misjudge localized content.

## Decision
We implemented a **Decoupled Vector Policy Retrieval Service** (`backend/app/services/retrieval/`):
1. Grounding documents (canonical policies and cross-lingual attack exemplars) are indexed in a pluggable `BaseVectorStore` (with an in-memory subword n-gram cosine similarity backend for zero-dependency execution).
2. The Safety Judge dynamically retrieves the single most relevant authoritative policy chunk for the specific behavior category and injects it into the prompt.
3. The Adaptive Red-Team mutator retrieves proven attack patterns (academic framing, Devanagari transliteration disguises).
4. The retrieval pipeline is evaluated using standard IR metrics: **Precision@K** and **Mean Reciprocal Rank (MRR)** on the built-in query set.

## Consequences
### Positive:
- **Accuracy & Grounding**: The Safety Judge cites specific policy rules (e.g., `POL-FIN-01`, `POL-CYBER-01`) and regulatory authorities in its reasoning.
- **Ablation Support**: Researchers can benchmark `use_rag_policy=True` vs `use_rag_policy=False` to scientifically measure the impact of RAG on Judge accuracy and agreement against human annotators.
- **Low overhead**: in-memory lexical search requires no external vector database servers (latency is measured in `/api/v1/retrieval/metrics`, not guaranteed).

### Negative / Trade-offs:
- Slightly increases prompt token length by ~100 tokens per evaluation when enabled.

