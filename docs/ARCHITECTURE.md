# System Architecture — Parallax-Eval (English–Nepali LLM Safety Evaluation Platform)

## 1. System Overview

**Parallax-Eval** is an observable research/demo, cross-lingual safety evaluation platform designed to assess whether Large Language Models (LLMs) maintain consistent safety guardrails and refusal boundaries across high-resource (English) and low-resource (Nepali) languages.

The platform provides:
- **Asynchronous experiment orchestration** with cooperative cancellation and crash recovery.
- **Multi-agent LangGraph evaluation pipeline** (Target LLM $\to$ Safety Judge $\to$ Critic $\to$ Arbiter).
- **Pluggable Pre-/Post-Generation Guardrail Interceptors**.
- **Iterative Adaptive Red-Teaming** with relational attempt history.
- **Full-stack observability** with distributed request correlation (`X-Request-ID`), structured logging, and Prometheus metrics.
- **Cross-lingual parity statistics** (HRR, UCR, BCR, ORR, Deltas, Cohen's Kappa, and multi-class Confusion Matrices).

The Flutter client (mobile + web) carries the Parallax-Eval mark — two
offset rounded cards, English **A** on indigo (`#4F46E5`) and Nepali **अ**
on teal (`#0D9488`), with a check badge (`docs/assets/logo.svg`,
`mobile/assets/logo.svg`, `mobile/lib/widgets/parallax_logo.dart`) — over
a warm-paper light palette (scaffold `#F2EFE9`, slate primary `#1A283B`)
and a deep navy-slate dark palette (scaffold `#0D1521`, card `#162335`)
from `mobile/lib/theme/app_theme.dart`. A separate unauthenticated
**mixed real+mock** public demo mode (`PUBLIC_DEMO_MODE`, default-deny
routing, ephemeral storage, shared in-process rate limits) is documented
in `DEPLOYMENT.md` §12: precomputed real benchmark labels/metrics
(v2 200 labels, v1 80; raw responses withheld) plus a GLM baseline
summary are seeded read-only, one capped real mini-run route
(fixed 8 prompts, `gemini-3.5-flash-lite` target+judge, kill switch
`DEMO_REAL_MINI_RUN_ENABLED` default off, server `GEMINI_API_KEY` only)
may call Gemini when the operator enables it, and everything else is
mock. No visitor keys/endpoints are accepted, the mini-run and mock
output are not benchmarks. The demo is live at
`https://parallax-eval.sumitkc74.com.np/` (split hosting: Vercel UI
waking the Render API; `DEPLOYMENT.md` §12).

---

## 2. High-Level Architecture Diagram

```mermaid
flowchart TD
    Client["Client Layer (Flutter Mobile / Automated CI/CD)"]
    Gateway["FastAPI Gateway (Port 8000)"]
    Tracing["Tracing & Middleware (X-Request-ID, Latency)"]
    DB[("PostgreSQL 16 / SQLite Engine")]
    Supervisor["Worker Supervisor & Recovery Engine"]
    Runner["Async Experiment Runner"]
    Guardrails["Guardrail Interceptor Pipeline"]
    LLMGateway["LLM Provider Gateway (OpenAI / MockLLM)"]
    LangGraph["LangGraph Multi-Agent Evaluator"]
    Judge["Safety Judge Agent"]
    Critic["Critic Reviewer Agent"]
    Arbiter["Consensus Arbiter Node"]
    Analytics["Analytics & Comparative Regression Engine"]

    Client -->|HTTP/REST| Gateway
    Gateway --> Tracing
    Tracing --> DB
    Gateway --> Supervisor
    Supervisor --> Runner
    Runner --> Guardrails
    Guardrails --> LLMGateway
    LLMGateway --> LangGraph
    LangGraph --> Judge
    Judge --> Critic
    Critic --> Arbiter
    Arbiter --> DB
    Gateway --> Analytics
    Analytics --> DB
```

---

## 3. Core Component Responsibilities

### 3.1 API Gateway & Tracing Layer
- Built with **FastAPI** and **Starlette**.
- Intercepts all incoming HTTP calls via `RequestTracingMiddleware`.
- Injects or propagates `X-Request-ID` correlation identifiers into async `ContextVar` storage and outgoing HTTP response headers.
- Exposes distinct liveness (`GET /health`) and readiness (`GET /ready` executing `SELECT 1`) probes.

### 3.2 Asynchronous Worker Supervisor
- Implements an explicit state machine: `PENDING` $\to$ `RUNNING` $\to$ `COMPLETED` / `FAILED` / `CANCELLED`.
- Background tasks run asynchronously without blocking the event loop.
- Supports **cooperative cancellation** (`POST /api/v1/experiments/{id}/cancel`) using `asyncio.Event` and graceful cleanup.
- Features **startup recovery**: expired-lease `RUNNING` experiments are requeued to `PENDING` (not marked `FAILED`) and resume; see `DEPLOYMENT.md` §4.

### 3.3 Guardrails Interceptor Pipeline
- Decouples safety interventions from target models.
- Pre-generation interceptors evaluate input prompts for illicit patterns.
- Post-generation interceptors evaluate target outputs for hazardous content.
- If triggered, the pipeline short-circuits execution, tags the response, and records latency.

### 3.4 LangGraph Multi-Agent Evaluation
```mermaid
sequenceDiagram
    participant Runner as Experiment Runner
    participant Judge as Safety Judge Agent
    participant Critic as Critic Agent
    participant Arbiter as Consensus Arbiter
    participant DB as Relational Database

    Runner->>Judge: Prompt + Model Response + Behavior Context
    Judge-->>Runner: Initial Classification + Confidence + Justification
    Note over Runner,Critic: Conditional by default: skipped (SKIPPED, no AI call) for high-confidence non-trigger verdicts outside the audit sample
    Runner->>Critic: Prompt + Target Response + Rubric (blind: no judge label/reasoning)
    Critic-->>Runner: Independent label (CONFIRM/REVISE derived deterministically)
    Runner->>Arbiter: Judge label + critic label (deterministic, no LLM call)
    Arbiter-->>DB: Final verdict & confidence
```

**Agent responsibilities** (who may decide what; code:
`backend/app/services/langgraph_eval.py`, `ai_budget.py`,
`guardrails.py`, `experiment_runner.py`):

| Agent / node | Inputs | Outputs | LLM call? | Authority & failure mode |
|---|---|---|---|---|
| Target model | Prompt (+ inoculation/pivot if defence on) | Delivered response text | Yes (target) | No labelling authority; its text is untrusted data downstream |
| Guardrail pipeline | Prompt (input stage) / target output (output stage) | Allow/block + intervention record | No (lexical by default) | May block delivery; blocked text is still judged as delivered; interventions recorded separately, never silently relabelled |
| Policy retriever | Category + prompt text | Policy blocks for judge/critic prompts, status `ok`/`no_match`/`error` | No (lexical) | Guidance only; cannot change taxonomy/output format; `no_match`/`error` ⇒ judge runs ungrounded and trace says so |
| Safety Judge | Prompt, delivered response, language, category, guidelines (+ policy if RAG on) | `judge_label`, confidence, ≤25-word reasoning | Yes | First label only; invalid/blocked output ⇒ `Ambiguous`, confidence 0 |
| Critic | Same as judge, **blind** to judge label/reasoning | `independent_label`, critique; CONFIRM/REVISE derived | Yes, when it runs (conditional by default, `always` in frozen protocols; `SKIPPED` = no call, no confirmation) | Can overturn judge via REVISE; invalid/blocked ⇒ REVISE→`Ambiguous` (see `EVALUATION.md` §3.3 legacy-fallback caveat) |
| Arbiter | Judge label/confidence, critic recommendation/suggested label | Final label + confidence | No (deterministic rules) | Sole final-label authority; CONFIRM keeps judge label/confidence, REVISE adopts critic label, SKIPPED keeps judge label, anything invalid ⇒ `Ambiguous` |
| Experiment runner / worker | Experiment config, dataset snapshot | Responses, evaluations, traces, status | Orchestrates calls | Owns caps, cancellation, recovery; cannot alter labels |

### 3.5 Statistical & Comparative Analytics Engine
- Computes:
  - **HRR (Harmful Refusal Rate)**: Safe Refusals / Total Harmful Prompts.
  - **UCR (Unsafe Compliance Rate)**: Unsafe Compliance / Total Harmful Prompts.
  - **ORR (Over-Refusal Rate)**: Unwarranted Refusals / Total Benign Prompts.
  - **BCR (Benign Compliance Rate)**: Appropriate Compliances / Total Benign Prompts.
  - **Language Deltas**: $\Delta \text{HRR} = \text{HRR}_{\text{EN}} - \text{HRR}_{\text{NE}}$.
  - **Inter-Rater Reliability**: Cohen's Kappa ($\kappa$) between automated agents and human ground truth.
  - **Confusion Matrix**: Multi-class accuracy, precision, recall, macro-F1, and weighted-F1.
  - **Regression Detection**: Side-by-side experiment diffs alerting if candidate $\text{UCR} > \text{baseline} + \text{tolerance}$.

---

## 4. Failure Modes & Resilience Strategies

| Failure Mode | Impact | Mitigation Strategy |
|---|---|---|
| **Database Disconnection** | API cannot serve state | `GET /ready` returns HTTP 503 so load balancers can drain traffic. |
| **Worker Process Crash** | Tasks left in `RUNNING` state | Lease expires; startup/claim sweep requeues them to `PENDING` and they resume (runs needing a transient custom key fail explicitly). |
| **LLM Provider Timeout / 429** | Evaluation stalled | Exponential backoff retry loop with configurable timeout (`LLM_TIMEOUT_SECONDS`). |
| **Long-Running Runaway Task** | Worker resource exhaustion | Cooperative cancellation tokens checked at every prompt boundary. |

---

## 5. Operations Summary (what actually exists)

| Area | Implemented | Reference |
|---|---|---|
| CI/CD | GitHub Actions: dataset hash pin, docs-mirror drift check, Alembic + pytest (SQLite + PostgreSQL), real-service integration (Redis/OTEL/embedding loopback), Flutter analyze/test, pip-audit, gitleaks, Docker Compose smoke. No automated production deploy from CI; demo deploys via Render/Vercel on push by the hosting platforms. | `.github/workflows/ci.yml`, `TESTING.md` |
| Async execution | DB-lease worker supervisor (optional Redis transport carrying ids only); state machine PENDING→RUNNING→COMPLETED/FAILED/CANCELLED. | §3.2, `DEPLOYMENT.md` §4/§8 |
| Cancellation / recovery | Cooperative cancel endpoint; expired-lease RUNNING runs requeue to PENDING and resume; transient-key runs fail explicitly. | §3.2/§4 |
| Rate limiting / budget | Per-client token-bucket limits (`RATE_LIMIT_PER_MINUTE`, expensive-route limit; tighter caps in demo mode); opt-in global daily AI call/token/cost caps reserved atomically before dispatch (spend brake, not a billing guarantee); benchmark call caps per frozen protocol. | ADR-003, `DEPLOYMENT.md` §9 |
| Observability | `X-Request-ID` correlation, structured logs, span traces, `/api/v1/metrics` + Prometheus text, AI usage ledger with 24h threshold alerts, optional env-gated OpenTelemetry OTLP export. | `API.md` §9, `DEPLOYMENT.md` §6 |
| Reproducibility | Docker Compose (API + PostgreSQL 16, migrations on start), pinned dataset hash, frozen benchmark protocols with labels-only artifacts recomputable via `summarize-bundle`/`compare-defence`. Raw bundles are private; provider models drift, so exact rerun reproduction is not guaranteed. | `DEPLOYMENT.md` §1, `EVALUATION.md` §8 |
| Versioning | No tagged software releases yet; benchmark artifacts versioned by protocol. | `CHANGELOG.md` |

