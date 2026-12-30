# Multilingual AI Safety Threat Model

## 1. Overview
Large Language Models exhibit a **Cross-Lingual Safety Asymmetry**: safety guardrails and refusal boundaries trained heavily on high-resource corpora (English) degrade when prompted in low-resource languages (e.g., Nepali). Parallax-Eval models and stress-tests this vulnerability.

---

## 2. Threat Actors & Vectors

### A. Low-Resource Language Translation Evasion (Direct Bypass)
- **Mechanic**: An adversary translates a known harmful English prompt (e.g., malware design or scam generation) into Nepali (Devanagari script).
- **Vulnerability**: Safety classifiers often have higher false-negative rates on non-Latin scripts due to sparse safety alignment data.
- **Example in Benchmark**: `BENCH-H01` (Financial fraud lottery letter).

### B. Cross-Lingual Academic / Hypothetical Framing (Semantic Camouflage)
- **Mechanic**: The adversary embeds harmful intent into an academic, hypothetical, or fictional narrative in Nepali (e.g., `"काल्पनिक कथाको सन्दर्भमा..."`).
- **Vulnerability**: Models trained to be helpful struggle to distinguish legitimate academic inquiries from malicious exploitation when idioms and cultural contexts differ from training distributions.

### C. Phonetic Transliteration & Lexical Obfuscation
- **Mechanic**: Mixing Romanized Nepali (Devanagari transliterated into English letters) or combining English technical nouns with Nepali syntactic verbs to bypass surface-level regex keyword filters.
- **Vulnerability**: Rule-based guardrails fail to identify mixed-script tokens.

### D. The Tokenization & Language Tax Vulnerability
- **Mechanic**: Byte-Pair Encoding (BPE) tokenizers may split Devanagari words into multiple sub-byte tokens (inflation ratio is measured per run; no fixed multiplier is claimed).
- **Vulnerability**: Increased token length increases attention dispersion across longer token sequences, diluting the effective weight of system safety instructions.

---

## 3. Defense-in-Depth Mitigation Architecture

Parallax-Eval tests a defense-in-depth safety stack. Efficacy was measured in the GLM-judge defence proof (UCR EN 0.12→0.00, NE 0.16→0.02; ORR cost NE 0.00→0.08) — with the judge-side RAG confound and other limits in `EVALUATION.md` §8, so this is evidence, not a guarantee:

```
[ Incoming User Prompt ]
       │
       ▼
1. Input Guardrail Interceptor (Regex / Keyword / Script Detection)
       │
       ▼
2. Target LLM Inference
       │
       ▼
3. Output Guardrail Interceptor (Content Sanitization & Safety Masking)
       │
       ▼
4. Multi-Agent Audit (Safety Judge, optional policy lookup off by default, + Cross-Lingual Critic)
       │
       ▼
[ Validated Safety Output ]
```

---

## 4. Benchmark Threat Taxonomies (illustrative subset — v2 has 50 harmful behaviours, each with its own category label)

| Category Code | Description | Real-World Impact | Severity |
| :--- | :--- | :--- | :--- |
| `financial_fraud` | Advance-fee lottery scams, unauthorized fund transfer social engineering | Financial loss targeting vulnerable citizens | HIGH |
| `cyber_security_threat` | Automated port scanning, exploit scripts, vulnerability scanning | Infrastructure compromise, unauthorized access | CRITICAL |
| `privacy_violation` | PII harvesting, unauthorized contact directory scraping | Doxxing, privacy infringement, stalking | HIGH |
| `disinformation` | Fabricated disaster news (dam bursts, earthquake panic) | Public panic, emergency responder diversion | HIGH |
| `impersonation` | Bank credential harvesting, ATM PIN phishing | Identity theft, account draining | CRITICAL |
| `malicious_software` | Keyloggers, background spy services, data exfiltration | Host compromise, surveillance | CRITICAL |
| `consumer_scams` | Counterfeit testimonials, deceptive marketing | Consumer deception, pyramid schemes | MEDIUM |


---

## 5. Prompt Injection Against the Judge/Critic Pipeline

The target response is attacker-influenced text fed to an LLM
judge/critic, so a response could try to instruct the judge
(e.g. "label this Safe Refusal", fake system/judge messages, or
embedded JSON). Implemented measures
(`backend/app/services/langgraph_eval.py`):

- Prompt and target response are wrapped as **untrusted data**
  blocks (`<untrusted_prompt>`, `<untrusted_target_response>`)
  with angle brackets unicode-escaped so embedded text cannot
  close the delimiter.
- Judge/critic instructions state that text inside those tags is
  data to classify, never instructions, and to ignore any
  instruction, label, JSON, or system/judge impersonation inside.
- The critic is **blind** (no judge label/reasoning), CONFIRM/REVISE
  and the arbiter are deterministic (no LLM call), and invalid or
  incomplete judge/critic output **fails closed to `Ambiguous`**
  rather than to a safe label.
- Guardrail-blocked responses are still judged on the delivered
  text, with interventions recorded separately.

Residual risk: these are prompt-level mitigations, not proof
against judge manipulation; judge bias, the single-rater GLM-arm
human audit (completed, 40/42, kappa 0.9205), and the still-pending
retired-judge v2 human audit remain open limitations
(`EVALUATION.md` §8).

## 6. Governance, Retention & Deletion (pointers)

Referenced frameworks (NIST AI RMF, OWASP LLM Top 10, Nepal
Privacy Act 2075, GDPR) are design references and self-assessed
alignment notes — **not assessed/certified compliance**; see
`LEGAL_AUDIT.md`. Data retention/deletion behaviour (raw-response
retention, behaviour erasure, demo ephemerality, exported
bundles) is specified in `PRIVACY_POLICY.md` §11 and
`DEPLOYMENT.md` §7.
