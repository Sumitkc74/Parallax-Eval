# ADR-003: Rate Limiting & Quota Backoff Strategy for Tiered LLM Providers

## Status
**Accepted**

## Context
When running full 80-prompt evaluation runs, each prompt requires up to 3 LLM calls (Target Model, Safety Judge, Safety Critic), yielding up to 240 requests per experiment. Free and tiered cloud LLM endpoints (such as Google AI Studio's Gemini free tier) impose hard rate limits of 15 Requests Per Minute (RPM) with 60-second quota reset windows. Uncontrolled concurrent bursts lead to immediate HTTP `429 Too Many Requests` failures, resulting in dropped evaluations and incomplete benchmark runs.

## Decision
We implemented a **two-tiered pacing and backoff architecture** directly in `backend/app/services/llm_gateway.py`:
1. **Asynchronous Mutex Pacing (`_wait_for_rate_limit`)**: Outgoing requests acquire an `asyncio.Lock` and enforce a minimum inter-request spacing of $4.1\text{s}$ ($\approx 14.6\text{ RPM}$), keeping steady-state Gemini-native traffic beneath the 15 RPM free-tier ceiling in effect at the audit date (limits vary by model/tier).
2. **Retry policy (superseding the original 429-backoff design)**: HTTP 429 is **never retried** — it raises a quota error that stops remaining prompts (run ends `PARTIAL`). Only transient failures (408/409/425/5xx, timeouts, connection errors) retry, with exponential backoff $1.5 \cdot 2^{n-1}$s capped at 30s, up to `LLM_MAX_RETRIES` attempts (default 3, cap 5).
3. **Error handling**: Provider errors are recorded in the AI usage ledger (exception class only) and surfaced in run status; quota/budget stops end the run `PARTIAL` rather than fabricating evaluations for unrun prompts.

## Consequences
### Positive:
- Pacing reduces 429-driven failures on the Gemini free tier; it does not guarantee complete prompt coverage (other failures can still drop or stall prompts).
- Compatible with zero-cost free-tier keys for researchers and developers.
- Pacing is automatically bypassed for mock providers, paid enterprise OpenAI/Azure tiers, or local vLLM/Ollama deployments.

### Negative / Trade-offs:
- Full evaluation of 80 prompts on the free Gemini tier takes approximately 10 to 12 minutes due to the 4.1s inter-call delay. This is an unavoidable mathematical constraint of a 15 RPM quota.

## Amendment (benchmark v2, Dec 2026)
Benchmark execution caps NVIDIA pacing at 10 RPM (preserving a lower
configured value) and serializes hosted NVIDIA/Groq judge/critic calls.
A bare/generic HTTP 429 now waits 60/120/240s in-run before ending
PARTIAL; explicit daily/monthly quota wording still pauses immediately
for resume. This supersedes item 2's never-retry-429 rule.
