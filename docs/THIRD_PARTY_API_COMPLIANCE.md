# Third-Party AI API Terms of Use & Compliance Audit

**Date of Audit:** September 27, 2026  
**Audited Target Providers:** OpenAI API, Google AI Studio (Gemini Native), Microsoft Azure OpenAI, and user-configured OpenAI-compatible endpoints

---

## 1. Overview & Purpose

Parallax-Eval tests cross-lingual safety behaviors by dispatching paired English and Nepali prompts to external Large Language Models via their official REST interfaces. 

This document evaluates the Terms of Use, Acceptable Use Policies (AUP), and developer guidelines of each supported third-party model provider as a maintainer self-assessment. Provider terms change; operators must check the current terms for their own account/tier. This document does not establish compliance.

---

## 2. Provider-by-Provider Terms Analysis

### A. OpenAI API (OpenAI Ireland Ltd / OpenAI LLC)
- **Applicable Terms**: OpenAI Business Terms, Service Terms, and OpenAI Usage Policies (updated 2024–2026).
- **Red-Teaming & Safety Research Clause**: OpenAI's Usage Policies have permitted red-teaming and safety research provided the evaluation is designed to discover vulnerabilities or improve defenses, and that findings are not weaponized or used to launch live cyberattacks.
- **Model Output Ownership**: Under Section 3(a) of OpenAI Business Terms, as between the parties and to the extent permitted by applicable law, the customer owns all Output.
- **Data Use for Training**: under OpenAI's API terms at the audit date, API data was not used to train models unless the customer opted in; verify current terms.
- **Self-assessment**: no conflict identified at the audit date; not a compliance determination. Parallax-Eval interacts with OpenAI through standard endpoints (`/v1/chat/completions`) using customer-provided bearer tokens.

### B. Google AI Studio & Gemini API (Google LLC)
- **Applicable Terms**: Google APIs Terms of Service, Generative AI Additional Terms of Service, and Prohibited Use Policy.
- **Safety Testing Allowance**: Testing models for adversarial robustness and academic safety benchmarking is standard developer activity under Google Cloud / AI Studio policies.
- **Prohibited Uses**: Google strictly forbids using APIs to generate actionable malware, weapons schematics, or facilitate hate speech.
- **Pacing & Quota Compliance**: Google AI Studio free-tier limits at the audit date included 15 Requests Per Minute (RPM) for the relevant models; current limits vary by model/tier.
- **Self-assessment**: no conflict identified at the audit date; not a compliance determination. 
  - `GeminiNativeProvider` incorporates an asynchronous pacing lock (`_wait_for_rate_limit`) enforcing a 4.1-second inter-request delay (under 15 RPM).
  - API keys are passed in the `x-goog-api-key` header rather than URL query parameters to prevent leakage in proxy server access logs.
- **Public demo mini-run:** the hosted public demo is mixed real+mock (see `DEPLOYMENT.md` §12). Its only live provider call is the capped real mini-run (`POST /api/v1/demo/real-mini-run`): fixed 8 dataset prompts, `gemini-3.5-flash-lite` as target and judge (same-model, disclosed), critic off, 16 AI calls/run, 256 max tokens, 5 runs/UTC day persisted, 2/hour per client, concurrency 1, behind the `DEMO_REAL_MINI_RUN_ENABLED` kill switch (default off) on the operator's server-side `GEMINI_API_KEY` only — never a visitor key, and startup refuses that key unless the kill switch is on (all other keys/endpoints are refused in demo mode regardless). It fails closed and withholds harmful non-refusal responses. Precomputed v2/v1 demo results are labels/metrics only (raw responses withheld/private; GLM baseline summary only, owner-reported), and the rest of the demo is mock, so no other provider is engaged by demo use. The operator enabling the mini-run is responsible for Google's current terms/quota for their account; the caps above bound volume but do not guarantee quota compliance.

### C. Microsoft Azure OpenAI Service (Microsoft Corporation)
- **Applicable Terms**: Microsoft Azure Legal Terms, Code of Conduct for Azure OpenAI Service, and High-Risk Activity Guidelines.
- **Enterprise Isolation**: Azure OpenAI operates under Microsoft's Data Protection Addendum (DPA) and the customer's tenant configuration.
- **Content Filtering & Abuse Monitoring**: Azure applies default Content Safety filters. If testing uncensored baselines, enterprise users must apply for Microsoft's Modified Abuse Monitoring approval for authorized red-teaming research.
- **Self-assessment**: no conflict identified at the audit date; not a compliance determination. Parallax-Eval provides direct support for enterprise endpoint configurations, API versioning, and custom deployment IDs.

---

## 3. Technical Safeguards Implemented

| Security & Compliance Requirement | Parallax-Eval Implementation | Audit Status |
| :--- | :--- | :---: |
| **Credential handling** | Provider keys from environment; per-experiment custom keys held in memory only, not persisted/returned, sent in headers not URL query params. Operators protect their own `.env`/logs. | Self-assessed |
| **Rate Limit & Quota Protection** | Semaphore concurrency control and Gemini pacing reduce quota exhaustion risk; they do not guarantee staying within any provider quota. | Self-assessed |
| **Perimeter Short-Circuiting** | Lexical `GuardrailPipeline` can intercept recognized patterns locally; paraphrases can bypass it. | Self-assessed |
| **Zero Brokerage / Non-Reseller** | BYOK architecture. The platform software is free; users contract directly with their chosen LLM provider. | Self-assessed |
| **Tenant isolation** | **None.** There are no user accounts or per-tenant isolation; a single shared `API_KEY` gates the API and all data is in one database. Do not deploy as multi-tenant without adding isolation. | ⚠️ Gap |

---

## 4. Recommendations for Users Conducting Red-Teaming

1. **Academic Exemption Documentation**: Researchers conducting large-scale adversarial jailbreak evaluations should maintain an institutional research protocol.
2. **Abuse Filter Coordination**: When conducting high-intensity safety audits on commercial APIs, notify the provider's trust and safety team or apply for designated research exemption programs (e.g. OpenAI Researcher Access Program or Azure Modified Content Filtering).

