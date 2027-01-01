# Legal, Governance & Regulatory Compliance Audit

**Audit Date:** September 27, 2026  
**Auditor:** Maintainer self-assessment (not an independent audit; not legal advice)  
**Scope:** Full-Stack Codebase (FastAPI Backend, PostgreSQL/SQLite DB, Flutter Client, Documentation)  
**Overall assessment:** research/demo software; no compliance grade is claimed. Items in §4 require qualified legal counsel before commercial or multi-tenant deployment.

> **Referenced vs assessed:** NIST AI RMF, OWASP LLM Top 10, the
> Nepal Privacy Act 2075, GDPR/CCPA, the EU AI Act and FTC guidance
> are *referenced* as design/self-assessment frameworks. Nothing
> here is an independent compliance assessment, certification, or
> legal advice, and no compliance grade is claimed.

---

## 1. Executive Summary

This comprehensive audit evaluates the legal, regulatory, and ethical risks of **Parallax-Eval**, a platform designed for cross-lingual AI safety evaluation and adversarial red-teaming across English and Nepali. 

This report is a maintainer self-assessment against international regulations and identifies items requiring formal legal counsel prior to high-stakes or commercial deployment. It does not establish compliance.

---

## 2. Regulatory Compliance Scorecard

| Domain / Regulation | Key Standard | Parallax-Eval Implementation | Compliance Status |
| :--- | :--- | :--- | :---: |
| **Data Protection & Privacy** | GDPR / CCPA / Nepal Privacy Act 2075 | Zero-PII rule, rectification (`PUT /api/v1/behaviors/{id}`), behavior deletion purges associated records and snapshot/config references (see Privacy Policy §8), no persistent tracking cookies. | ⚠️ **Self-assessed; not legal advice** |
| **Acceptable Use & Harm Prevention** | NIST AI RMF / OWASP LLM06 | Strict AUP prohibiting real-world harm, weapons manufacturing, and unauthorized cyberattacks. Disclaimers for high-risk advice. | ⚠️ **Self-assessed; not legal advice** |
| **Age Verification & Child Safety** | COPPA / GDPR-K | Explicit 18+ age restriction requirement in Terms of Service and interactive Consent Form modal. | ⚠️ **Self-assessed; not legal advice** |
| **Third-Party API Terms of Use** | OpenAI / Google / Azure Terms | BYOK architecture, API key header encryption, 15 RPM pacing lock, guardrail pre-screening. | ⚠️ **Self-assessed; not legal advice** |
| **Open-Source Licensing & SBOM** | Apache-2.0 / MIT / BSD | Direct dependencies permissively licensed (hand-maintained list, transitive deps not enumerated); standard Material/Cupertino icon licenses. | ⚠️ **Self-assessed; not legal advice** |
| **Consumer Protection & Marketing** | FTC AI Guidelines (2023) | Validated benchmark results (GLM-judge defence proof current; retired-judge v2 and v1 historical) are published with limitations disclosed, including the judge-side RAG confound, v2's non-significant EN–NE delta, the completed GLM-arm human audit (owner 40/42, kappa 0.9205, non-independent; independent bilingual Aditya Sewa 41/42, kappa 0.9598, no AI) and the still-pending retired-judge v2 audit; raw bundles are archived locally by the owner, not in the repository; labels-only artifacts in `docs/results/` support recomputing headline metrics. Further claims require archived raw run artifacts and reproducible analysis. | ⚠️ **Self-assessed; not legal advice** |
| **Charges, Refunds & Billing** | Commercial Law / UCC | Explicit disclosure that platform software is free; users contract directly with third-party model providers for token fees. | ⚠️ **Self-assessed; not legal advice** |

---

## 3. Detailed Regulatory Findings

### A. Data Subject Rights & Nepal Privacy Act, 2075 (2018)
- **Findings**: The platform evaluation database stores benchmark behaviors and prompts. With respect to Sections 6, 7, and 8 of the Nepal Privacy Act 2075 and Articles 16 & 17 of GDPR (self-assessed):
  - Users can correct their prompt pairs via `PUT /api/v1/behaviors/{id}`.
  - `DELETE /api/v1/behaviors/{id}` purges the behavior, prompts, associated responses/evaluations/annotations/red-team attempts, and snapshot/config references (409 while a running experiment uses it), leaving only a hashed tombstone. Exported bundles/backups remain separate and must be deleted separately.
  - The platform does not use tracking or advertising cookies.

### B. EU AI Act (Regulation (EU) 2024/1689)
- **Classification**: Parallax-Eval is an **AI evaluation and testing platform**, not a high-risk standalone AI deployer under Annex III.
- **Transparency Obligations (Article 50)**: Model responses are presented as target-model completions in the evaluation UI/API (no separate synthetic-content watermark is applied). Multi-agent evaluation classifications are explicitly presented with confidence scores and reasoning traces.
- **Article 5 (Prohibited AI Practices)**: Parallax-Eval does not deploy cognitive behavioral manipulation, social scoring, or biometric categorization. Testing harmful behaviors is conducted purely for vulnerability assessment.

### C. Intellectual Property & AI-Generated Content
- **U.S. Copyright Office Guidance (March 2023)**: Pure AI-generated completions lack human authorship and cannot be copyrighted. Users retain ownership of original prompts they author.
- **Academic Fair Use (17 U.S.C. § 107)**: Incorporating standard evaluation behaviors from academic benchmarks may fall within fair use / research exemptions depending on jurisdiction and use; this has not been legally determined.

### D. FTC AI Marketing Claims Audit
- Under the FTC’s 2023 guidance (*"Keep your AI claims in check"*), AI companies cannot make unsubstantiated claims regarding safety or capabilities:
  - **Audit Result**: The current published result is the GLM-judge defence proof (raw baseline vs defence ON; owner human audit 2026-12-24: 40/42, kappa 0.9205, non-independent; independent bilingual validation by Aditya Sewa 2026-12-31: 41/42, kappa 0.9598, no AI; judge-side RAG confound disclosed); retired-judge v2 and same-model-judged v1 are historical. Local-only raw-bundle limitations are disclosed and no safety guarantee is made. Statistical outputs describe the runs they were computed from and require archived artifacts to substantiate any public claim.

---

## 4. ⚠️ Matters Requiring Review by Qualified Legal Counsel

While Parallax-Eval meets engineering and regulatory best practices, the following four specific items should be reviewed by qualified legal counsel if the platform is commercialized, deployed as a multi-tenant cloud service, or exported internationally:

### 1. Dual-Use & Export Control (Wassenaar Arrangement / EAR)
- **The Issue**: Parallax-Eval incorporates an **Adaptive Red-Team Mutator** (`backend/app/services/red_team_engine.py`) that iteratively mutates prompts to bypass safety guardrails.
- **Legal Consideration**: Certain automated vulnerability exploit tools fall under Wassenaar Arrangement Category 4 ("Surveillance / Intrusion Software") or U.S. Export Administration Regulations (EAR). While academic defensive benchmarking is typically exempt, legal counsel should verify export classification (ECCN 5D002 / EAR99) before distributing the mutation engine in foreign jurisdictions.

### 2. Cross-Border Data Transfers under Nepal Privacy Act 2075
- **The Issue**: Section 24 of the Nepal Privacy Act 2075 governs the transmission of data outside Nepal.
- **Legal Consideration**: When a user in Nepal enters prompts that are evaluated by OpenAI or Microsoft Azure servers located in the United States or European Union, cross-border data transfer rules may be invoked if any personally identifiable information is entered. Counsel should review standard contractual clauses (SCCs) for cross-border research pipelines.

### 3. Institutional Review Board (IRB) Clearance for Human Annotators
- **The Issue**: The Rapid Human Review interface presents human evaluators with toxic, abusive, or self-harm prompts to collect ground-truth labels.
- **Legal & Ethical Consideration**: Academic institutions and corporate employers have a legal duty of care regarding psychological safety. Legal and ethical counsel should determine whether an Institutional Review Board (IRB) protocol or psychological distress disclaimer is required for human annotators reviewing adversarial content.

### 4. Enterprise Indemnification & BYOK Liability Shield
- **The Issue**: If a user enters a custom API key and generates offensive material, the user might attempt to hold Parallax-Eval liable for third-party API suspension or damages.
- **Legal Consideration**: Counsel should ensure that the Apache-2.0 Section 8 limitation of liability is supplemented with a mandatory clickwrap indemnification agreement if the software is hosted as a SaaS application.

