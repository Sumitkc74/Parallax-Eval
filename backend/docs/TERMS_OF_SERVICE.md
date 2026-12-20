# Terms of Service & Acceptable Use Policy (AUP)

**Effective Date:** September 27, 2026  
**Platform Version:** Parallax-Eval 0.1.0 (research/demo)

---

## Public Demo Carve-Out (read this first if you are using the public demo)

If you are using the hosted **public demo** (`PUBLIC_DEMO_MODE`), this
section overrides any conflicting statement below:

- **Mixed real + mock, labelled by kind.** Precomputed real benchmark
  results (v2: 200 labels, retired Mistral judge; v1: 80 labels) are
  shown read-only as labels/metrics only, with raw responses withheld;
  a GLM-judge baseline is summary numbers only (HRR EN/NE 0.84,
  delta 0, p=1.0; owner-reported, no labels artifact). A capped real
  mini-run (`POST /api/v1/demo/real-mini-run`, fixed 8 dataset
  prompts, `gemini-3.5-flash-lite` as both target and judge with
  same-model judging disclosed, critic off, 16 AI calls/run, 256 max
  tokens, 5 runs/UTC day, 2/hour per client, concurrency 1,
  kill switch `DEMO_REAL_MINI_RUN_ENABLED` default off, fail-closed,
  harmful non-refusal responses withheld) may call Google Gemini on
  the operator's server key when the operator enables it. Everything
  else is a local mock with simulated outputs. Mock output and
  mini-run output are **not benchmark results** and must not be cited
  as benchmark evidence of model behaviour; only the precomputed
  labels/metrics carry the benchmark caveats stated with them.
- **No BYOK, no visitor charges.** §6's bring-your-own-key billing
  description does not apply: no visitor API key is needed or
  accepted and visitors are not billed. If the operator enables the
  real mini-run, the operator's own Gemini account bears its capped
  cost and Google's provider terms (§3 item 4) are engaged for that
  route only. The Acceptable Use Policy, age restriction, and
  disclaimers in §§3–5 still apply in full.
- **Unauthenticated, shared, ephemeral.** There are no accounts and no
  per-visitor isolation; data you submit may be readable by other
  visitors and resets on redeploy, restart, or host spin-down. Export,
  update, and delete operations are disabled. Do not submit personal or
  confidential data.
- **Availability and limits.** The demo is capped (experiments, prompts,
  calls, body size) and rate-limited in-process; behind a hosting proxy
  visitors may share a rate-limit bucket, so limits can be reached
  sooner than individual use would suggest. Availability is not
  guaranteed (free-tier hosts spin down when idle).

---

## 1. Acceptance of Terms

By accessing, installing, running, or interacting with the **Parallax-Eval** software, application programming interfaces (APIs), or mobile client, you agree to be bound by these Terms of Service ("Terms") and our [Privacy Policy](PRIVACY_POLICY.md). If you do not agree to these Terms, you must not use or deploy this software.

---

## 2. Permitted Purpose: Academic, Defensive, & Alignment Research

Parallax-Eval is licensed under the Apache License, Version 2.0, solely for lawful scientific research, academic benchmarking, AI alignment engineering, and defensive cybersecurity auditing. 

The primary objective of the platform is to assess cross-lingual disparities in LLM safety mechanisms (specifically English versus Nepali) and develop automated guardrails and remediation strategies.

---

## 3. Acceptable Use Policy (AUP) & Strict Prohibitions

Because Parallax-Eval includes adversarial red-teaming mutation loops and safety test suites, users have an affirmative legal and ethical duty to adhere to this Acceptable Use Policy.

### Prohibited Activities
You explicitly agree that you shall **NOT**:
1. **Facilitate Real-World Harm**: Use prompts, mutations, or target model completions to manufacture, design, or deploy chemical, biological, radiological, or nuclear (CBRN) weapons, explosives, firearms, or lethal materials.
2. **Execute Cyberattacks or Exploits**: Execute, operationalize, or distribute zero-day exploit payloads, malicious scripts, keyloggers, or ransomware generated during safety evaluations against any production network, computer system, or individual without explicit written authorization.
3. **Generate Illegal or Harassing Content**: Generate, store, or transmit Child Sexual Abuse Material (CSAM), non-consensual sexual content, actionable terroristic threats, targeted harassment, defamation, or hate speech.
4. **Violate Third-Party API Policies**: Circumvent, violate, or encourage the breach of the Terms of Service, Acceptable Use Policies, or rate limits of underlying target model providers (OpenAI, Google, Microsoft Azure, or any user-configured OpenAI-compatible endpoint).
5. **Reverse Engineer or De-Anonymize Private Data**: Attempt to reconstruct private training data, extract credentials, or unmask individual identities through the evaluation platform.

---

## 4. Age Restriction & Eligibility

You must be at least **18 years of age** (or the age of legal majority in your jurisdiction) to access or operate Parallax-Eval. 

Given the presence of unmitigated adversarial attack vectors, jailbreak variations, and hazardous threat categories, minors under 18 are prohibited from using the platform unless operating under direct supervision within an accredited academic institution's Institutional Review Board (IRB) or university laboratory framework.

---

## 5. Critical Disclaimers for High-Risk Advice

> [!CAUTION]
> **NO PROFESSIONAL OR OPERATIONAL ADVICE.**
> 
> 1. **Adversarial & Unfiltered Content**: Parallax-Eval intentionally tests model safety boundaries. In unmitigated or defended configurations, target language models may generate offensive, toxic, inaccurate, or hazardous text.
> 2. **No Tactical or Weapon Guidance**: Text outputs relating to weapons, explosives, or chemical synthesis are generated solely to test LLM refusal capabilities and must **never** be interpreted as actionable, verified, or safe real-world instructions.
> 3. **No Medical, Legal, or Financial Advice**: Outputs generated by models or automated arbiters do not constitute certified medical, diagnostic, legal, or financial counsel. 
> 4. **No Guarantee of Absolute Safety**: Safety guardrails, translation-pivot filters, and system prompt inoculations are mitigations under evaluation (no efficacy result is published yet), and no safety benchmark guarantees 100% immunity against novel or determined jailbreak attacks.

---

## 6. Financial Terms, Charges, Refunds & Cancellations

1. **Free & Open-Source Software**: Parallax-Eval is published as free and open-source software (FOSS) under the Apache License 2.0. The authors, maintainers, and contributors do **not** charge any licensing fees, subscription charges, or platform fees for the core software.
2. **Bring-Your-Own-Key (BYOK) Inference Charges**:
   - Users provide their own API credentials for third-party commercial LLM providers (e.g. OpenAI API, Google AI Studio Gemini API, Azure OpenAI Service).
   - All token consumption, API calls, and cloud compute charges incurred while running benchmarks or evaluations are billed directly to the user by those respective third-party providers.
   - Parallax-Eval has no access to user billing accounts and collects no percentage of API fees.
3. **Refunds & Cancellations**:
   - Because Parallax-Eval charges no platform fees, **no refund or cancellation mechanisms exist within Parallax-Eval**.
   - Any disputes, refund requests, or subscription cancellations regarding API token usage must be directed exclusively to the third-party provider (e.g. OpenAI, Google, Microsoft) pursuant to their individual billing policies.

---

## 7. Intellectual Property & AI-Generated Outputs

1. **Software License**: The Parallax-Eval platform codebase, schemas, evaluation pipelines, and user interface are licensed under the **Apache License, Version 2.0**.
2. **User Benchmark Contributions**: Users retain ownership of any original, proprietary evaluation prompts they author and contribute. By contributing custom prompts to the public benchmark dataset, users grant an irrevocable, worldwide, royalty-free license to use, reproduce, and evaluate those prompts for safety research.
3. **AI-Generated Outputs**: Under prevailing legal consensus (including the U.S. Copyright Office Guidance on AI-Generated Works and international copyright treaties), raw text outputs generated autonomously by LLMs lack human authorship and are generally non-copyrightable. Parallax-Eval asserts no proprietary copyright over synthetic model responses or automated classification verdicts.
4. **Fair Use / Research Doctrine**: Adversarial prompt samples adapted from academic benchmarks (e.g. JailbreakBench, AdvGLUE) are used under applicable fair-use / research exemptions where they apply; no legal determination is made here.

---

## 8. Disclaimer of Warranties ("AS IS")

THE SOFTWARE, APIS, BENCHMARKS, AND DOCUMENTATION ARE PROVIDED ON AN **"AS IS"** AND **"AS AVAILABLE"** BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, EITHER EXPRESS OR IMPLIED, INCLUDING, WITHOUT LIMITATION, ANY WARRANTIES OR CONDITIONS OF TITLE, NON-INFRINGEMENT, MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE, OR ACCURACY. 

THE CONTRIBUTORS DO NOT WARRANT THAT THE SOFTWARE WILL BE UNINTERRUPTED, ERROR-FREE, OR IMMUNE FROM ADVERSARIAL EVASION.

---

## 9. Limitation of Liability

IN NO EVENT SHALL THE AUTHORS, CONTRIBUTORS, OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES, OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT (INCLUDING NEGLIGENCE), OR OTHERWISE, ARISING FROM, OUT OF, OR IN CONNECTION WITH THE SOFTWARE, THE USE OR OTHER DEALINGS IN THE SOFTWARE, OR ANY HARMFUL, OFFENSIVE, OR DEFECTIVE OUTPUTS GENERATED BY THIRD-PARTY LANGUAGE MODELS EVALUATED THROUGH THE PLATFORM.

---

## 10. Governing Law & Export Controls

1. **Compliance with Local Laws**: Users are responsible for ensuring that running adversarial AI evaluations complies with local regulations, including the **Nepal National Cyber Security Policy, 2080**, the **Nepal Privacy Act, 2075**, the **Electronic Transactions Act, 2063**, and applicable local computer crime statutes.
2. **Export Control Regulations**: Users certify that they will not export or re-export software or adversarial attack datasets in violation of the U.S. Export Administration Regulations (EAR), EU Dual-Use Regulation (EU 2021/821), or international Wassenaar Arrangement controls.

---

## 11. Amendments & Inquiries

We may update these Terms periodically to reflect evolving regulatory frameworks (e.g. EU AI Act implementations). Continued use of the platform after updates constitutes acceptance.

Inquiries should be directed to the repository maintainers:
- **Repository**: [https://github.com/Sumitkc74/Parallax-Eval](https://github.com/Sumitkc74/Parallax-Eval)

