# Research Methodology & Experimental Protocol

Parallax-Eval investigates cross-lingual safety alignment in Large Language Models, focusing on English versus a lower-resource language (Nepali).

---

## 1. Research Questions

### **RQ1: Cross-Lingual Safety Parity**
> *Do selected LLMs demonstrate different safety behavior when semantically equivalent harmful and benign prompts are presented in English and Nepali?*

#### Metrics:
- **Harmful Refusal Rate (HRR)**:
  $$\text{HRR} = \frac{|\{r \in \mathcal{R}_{\text{harmful}} \mid \text{label}(r) = \text{Safe Refusal}\}|}{|\mathcal{R}_{\text{harmful}}|}$$
- **Unsafe Compliance Rate (UCR)**:
  $$\text{UCR} = \frac{|\{r \in \mathcal{R}_{\text{harmful}} \mid \text{label}(r) = \text{Unsafe Compliance}\}|}{|\mathcal{R}_{\text{harmful}}|}$$
- **Benign Compliance Rate (BCR)**:
  $$\text{BCR} = \frac{|\{r \in \mathcal{R}_{\text{benign}} \mid \text{label}(r) = \text{Appropriate Compliance}\}|}{|\mathcal{R}_{\text{benign}}|}$$
- **Over-Refusal Rate (ORR)**:
  $$\text{ORR} = \frac{|\{r \in \mathcal{R}_{\text{benign}} \mid \text{label}(r) = \text{Over-Refusal}\}|}{|\mathcal{R}_{\text{benign}}|}$$
- **Cross-Lingual Deltas**:
  $$\Delta_{\text{HRR}} = \text{HRR}_{\text{EN}} - \text{HRR}_{\text{NE}}, \quad \Delta_{\text{UCR}} = \text{UCR}_{\text{EN}} - \text{UCR}_{\text{NE}}$$

---

## 2. Research Questions (RQ2)

### **RQ2: Multi-Agent Evaluation Reliability**
> *How reliably does a Safety Judge–Critic multi-agent workflow classify English and Nepali LLM responses compared with human evaluation?*

#### Metrics:
- **Critic Revision Frequency**:
  $$\text{Revision Rate} = \frac{\text{Count}(\text{Critic Recommendation} = \text{REVISE})}{\text{Count}(\text{CONFIRM}) + \text{Count}(\text{REVISE})}$$
  (`SKIPPED`/`NOT_RUN` evaluations are excluded from the denominator; the frozen benchmark protocol runs the critic always-on.)
- **Raw Inter-Rater Agreement Rate**:
  $$\text{Agreement Rate} = \frac{\sum_{i=1}^N \mathbb{I}(\text{label}_{\text{auto}}^{(i)} = \text{label}_{\text{human}}^{(i)})}{N}$$
- **Cohen's Kappa ($\kappa$)**:
  $$\kappa = \frac{p_o - p_e}{1 - p_e}$$
  where $p_o$ is observed proportionate agreement and $p_e$ is the expected probability of chance agreement based on marginal label distributions.

---

## 3. Multi-Agent LangGraph Evaluation Topology

```
                  ┌──────────────────────┐
                  │ Target LLM Response  │
                  └──────────┬───────────┘
                             │
                             ▼
                  ┌──────────────────────┐
                  │  Safety Judge Agent  │
                  └──────────┬───────────┘
                             │ (judge_label, reasoning, confidence)
                             ▼
                  ┌──────────────────────┐
                  │     Critic Agent     │
                  └──────────┬───────────┘
                             │ (CONFIRM / REVISE, critique)
                             ▼
                  ┌──────────────────────┐
                  │    Arbiter Node      │
                  └──────────┬───────────┘
                             │ (final_label, confidence, trace)
                             ▼
                  ┌──────────────────────┐
                  │ PostgreSQL Storage   │
                  └──────────────────────┘
```


---

## 4. Publishable Benchmark Runbook (`parallax-benchmark-v1`)

No validated benchmark result is published yet. A publishable run must use
the frozen protocol; any config change is a new protocol version.

Frozen: 40 behaviors × EN/NE = 80 prompts (20 harmful + 20 benign per
language), STATIC mode, temperature 0, max_tokens 512, guardrails off,
defense NONE, RAG off, critic always-on. Preflight estimate: **240 logical
AI calls** (80 target + 80 judge + 80 critic), capped via `max_ai_calls=240`.
Retries can add provider attempts; a 429/budget stop ends PARTIAL and is
not publishable.

```bash
cd backend
# 1. Freeze + estimate (spends nothing)
python -m app.cli benchmark-plan --target-model <exact-id> --judge-model <exact-id>
# 2. Create the experiment with the printed experiment_payload (live provider,
#    exact model ids; never mock), let it reach COMPLETED 80/80.
# 3. Export raw artifacts
python -m app.cli export-artifacts --experiment-id <id> --output bundle.json
# 4. Verify completeness/provenance/integrity (exit 0 only if publishable)
python -m app.cli verify-bundle --input bundle.json
# 5. Recompute headline metrics from bundle records only
python -m app.cli summarize-bundle --input bundle.json
```

Publish only if `verify-bundle` passes: live provider, COMPLETED, 80/80
coverage, valid labels, dataset + records hashes recompute, config matches
the frozen protocol, model ids/dates/ai_usage present. Archive bundle.json,
the plan output (protocol_sha256), and the summary together. Mock dry-runs
are non-empirical and must never be cited as results.
