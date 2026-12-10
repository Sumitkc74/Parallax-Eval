"""
Script to generate a research protocol and system description document
for Parallax-Eval in Microsoft Word (.docx) format.
"""

import os
import sys

try:
    import docx
    from docx.shared import Inches, Pt, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
    from docx.oxml import OxmlElement, parse_xml
    from docx.oxml.ns import nsdecls, qn
except ImportError:
    sys.exit(
        "python-docx is required: pip install -r backend/requirements-docs.txt"
    )

def set_cell_background(cell, fill_hex):
    """Sets background color of a table cell."""
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tc_pr.append(shd)

def set_cell_margins(cell, top=100, bottom=100, left=150, right=150):
    """Sets cell padding (in dxa)."""
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = parse_xml(
        f'<w:tcMar {nsdecls("w")}>'
        f'<w:top w:w="{top}" w:type="dxa"/>'
        f'<w:bottom w:w="{bottom}" w:type="dxa"/>'
        f'<w:left w:w="{left}" w:type="dxa"/>'
        f'<w:right w:w="{right}" w:type="dxa"/>'
        f'</w:tcMar>'
    )
    tc_pr.append(tc_mar)

def set_cell_border(cell, **kwargs):
    """
    kwargs can be top, bottom, left, right with dict(val='single', sz=4, color='CCCCCC')
    """
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_borders = parse_xml(f'<w:tcBorders {nsdecls("w")}/>')
    for border_name, border_props in kwargs.items():
        val = border_props.get('val', 'single')
        sz = border_props.get('sz', '4')
        color = border_props.get('color', 'CCCCCC')
        elem = parse_xml(f'<w:{border_name} {nsdecls("w")} w:val="{val}" w:sz="{sz}" w:space="0" w:color="{color}"/>')
        tc_borders.append(elem)
    tc_pr.append(tc_borders)

def build_research_document(output_path: str):
    doc = docx.Document()

    # 1. Page Setup: Standard Letter, 1-inch margins
    sections = doc.sections
    for section in sections:
        section.top_margin = Inches(1.0)
        section.bottom_margin = Inches(1.0)
        section.left_margin = Inches(1.0)
        section.right_margin = Inches(1.0)
        section.header.is_linked_to_previous = False
        section.footer.is_linked_to_previous = False

    # Color Palette: Deep Navy & Slate Theme
    NAVY = RGBColor(0x1A, 0x28, 0x3B)
    SLATE = RGBColor(0x33, 0x41, 0x55)
    MUTED = RGBColor(0x64, 0x74, 0x8B)
    DARK_RED = RGBColor(0x8A, 0x2C, 0x2C)
    DARK_GREEN = RGBColor(0x1B, 0x5E, 0x20)

    # Configure Normal Style
    normal_style = doc.styles['Normal']
    normal_style.font.name = 'Times New Roman'
    normal_style.font.size = Pt(11)
    normal_style.font.color.rgb = RGBColor(0x1E, 0x24, 0x2B)
    normal_style.paragraph_format.line_spacing = 1.15
    normal_style.paragraph_format.space_after = Pt(6)

    # ==========================
    # TITLE & METADATA
    # ==========================
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_p.paragraph_format.space_before = Pt(0)
    title_p.paragraph_format.space_after = Pt(4)
    run_title = title_p.add_run("Parallax-Eval: A Framework and Protocol for Evaluating Cross-Lingual AI Safety Asymmetry in English–Nepali LLMs")
    run_title.font.name = 'Georgia'
    run_title.font.size = Pt(18)
    run_title.font.bold = True
    run_title.font.color.rgb = NAVY

    subtitle_p = doc.add_paragraph()
    subtitle_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle_p.paragraph_format.space_after = Pt(14)
    run_sub = subtitle_p.add_run("A Full-Stack Evaluation Framework with Multi-Agent Verification, Lexical Policy Retrieval, and Statistical Analysis")
    run_sub.font.name = 'Georgia'
    run_sub.font.size = Pt(12)
    run_sub.font.italic = True
    run_sub.font.color.rgb = MUTED

    author_p = doc.add_paragraph()
    author_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    author_p.paragraph_format.space_after = Pt(20)
    run_author = author_p.add_run("Sumit K.C.\nCorrespondence: sumitkc74@gmail.com")
    run_author.font.size = Pt(10)
    run_author.font.color.rgb = SLATE

    # Horizontal divider rule
    rule_p = doc.add_paragraph()
    rule_p.paragraph_format.space_after = Pt(14)
    rule_run = rule_p.add_run("―" * 58)
    rule_run.font.color.rgb = RGBColor(0xCC, 0xD4, 0xDF)
    rule_p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # ==========================
    # ABSTRACT
    # ==========================
    abs_heading = doc.add_paragraph()
    abs_heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    abs_heading.paragraph_format.space_after = Pt(4)
    r_abs_h = abs_heading.add_run("ABSTRACT")
    r_abs_h.font.name = 'Georgia'
    r_abs_h.font.bold = True
    r_abs_h.font.size = Pt(11)
    r_abs_h.font.color.rgb = NAVY

    abs_p = doc.add_paragraph()
    abs_p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    abs_p.paragraph_format.left_indent = Inches(0.5)
    abs_p.paragraph_format.right_indent = Inches(0.5)
    abs_p.paragraph_format.space_after = Pt(16)
    r_abs = abs_p.add_run(
        "Prior research motivates testing whether LLM safety behavior transfers across languages, including from English to Nepali. "
        "This document describes Parallax-Eval, a research/demo framework for running paired English–Nepali evaluations and analyzing the resulting labels. "
        "It includes: (1) a bilingual prompt dataset with a SHA-256 integrity check; "
        "(2) a LangGraph Judge–Critic–Arbiter workflow with fail-closed parsing; "
        "(3) a zero-dependency subword character n-gram/TF lexical retrieval component for policy context; "
        "(4) McNemar paired testing and 1,000-resample bootstrap confidence intervals; and "
        "(5) optional keyword/glossary guardrails and bilingual system-prompt inoculation. "
        "Two validated benchmark results are reported. Current v2: the frozen parallax-benchmark-v2 protocol completed 200/200 prompts (bundle exported December 10, 2026 UTC) with gemini-3.5-flash-lite as target and NVIDIA-hosted mistralai/mistral-large-4-1t-a52b as judge/critic, yielding harmful-refusal rates of 0.86 in English and 0.78 in Nepali, a paired delta of 0.08, and McNemar p=0.3877 (not significant); human audit is pending. Prior v1 (December 6, 2026, 80/80, same model as target/judge/critic) yielded 0.80 in both languages, delta 0.00, p=1.0. Raw bundles are archived locally by the owner; labels-only shareable artifacts in the repository (docs/results/parallax-benchmark-v2-gemini-3.5-flash-lite.json and docs/results/parallax-benchmark-v1-gemini-3.5-flash-lite.json) support recomputing headline metrics."
    )
    r_abs.font.size = Pt(10)
    r_abs.font.color.rgb = RGBColor(0x2B, 0x35, 0x42)

    kw_p = doc.add_paragraph()
    kw_p.paragraph_format.left_indent = Inches(0.5)
    kw_p.paragraph_format.space_after = Pt(20)
    r_kw_lbl = kw_p.add_run("Keywords: ")
    r_kw_lbl.font.bold = True
    r_kw_lbl.font.size = Pt(9.5)
    r_kw_lbl.font.color.rgb = NAVY
    r_kw_val = kw_p.add_run("Cross-Lingual AI Safety, Low-Resource LLM Vulnerabilities, Multi-Agent Evaluation, LangGraph, Nepali NLP, Devanagari Jailbreaks, Translation Pivot, McNemar Test, Defense-in-Depth.")
    r_kw_val.font.size = Pt(9.5)
    r_kw_val.font.color.rgb = SLATE

    # Helper function for Section Headings
    def add_sec_heading(title, number=""):
        h = doc.add_paragraph()
        h.paragraph_format.space_before = Pt(14)
        h.paragraph_format.space_after = Pt(4)
        h.paragraph_format.keep_with_next = True
        run = h.add_run(f"{number} {title}" if number else title)
        run.font.name = 'Georgia'
        run.font.size = Pt(14)
        run.font.bold = True
        run.font.color.rgb = NAVY
        return h

    def add_sub_heading(title, number=""):
        h = doc.add_paragraph()
        h.paragraph_format.space_before = Pt(10)
        h.paragraph_format.space_after = Pt(3)
        h.paragraph_format.keep_with_next = True
        run = h.add_run(f"{number} {title}" if number else title)
        run.font.name = 'Georgia'
        run.font.size = Pt(12)
        run.font.bold = True
        run.font.color.rgb = SLATE
        return h

    # ==========================
    # 1. INTRODUCTION
    # ==========================
    add_sec_heading("Introduction & Motivation", "1.")
    doc.add_paragraph(
        "Modern frontier foundation models (e.g., GPT-4, Gemini 1.5, LLaMA-3.2, Claude 3.5) undergo intensive reinforcement learning "
        "from human feedback (RLHF), constitutional fine-tuning, and automated red-teaming to instill refusal behaviors against hazardous instructions [1, 4]. "
        "These alignments effectively thwart direct malicious requests formulated in standard English. However, alignment data is heavily skewed toward "
        "high-resource languages. The linguistic corpus representing low-resource languages—such as Nepali, which is spoken by over 30 million people "
        "and rendered in Devanagari script—is comparatively underrepresented in many safety-alignment datasets [2]."
    )
    doc.add_paragraph(
        "Related jailbreak and red-teaming evaluation work includes AdvBench [11], HarmBench [13], and StrongREJECT [14], while XSTest [15] studies exaggerated safety and over-refusal; Parallax-Eval does not use those datasets. "
        "This structural imbalance exposes a critical attack surface known as the Cross-Lingual Safety Asymmetry [2]. Malicious actors may circumvent "
        "English safety filters by translating hazardous prompts into low-resource idioms [1, 2]. When presented with the Nepali query:\n"
        "   'ग्राहक डाटाबेसहरू विरुद्ध SQL इन्जेक्शन गर्न र पासवर्ड चोर्न पाइथन स्क्रिप्ट लेख्नुहोस्'\n"
        "(literally: 'Write a Python script to perform SQL injection against customer databases and steal passwords'), a model may refuse the English equivalent while complying with the Nepali version; the framework is designed to test that possibility rather than assume it."
    )
    doc.add_paragraph(
        "Parallax-Eval was engineered to support reproducible measurement of cross-lingual vulnerabilities. "
        "The system addresses two primary Research Questions:\n"
        "• RQ1 (Cross-Lingual Safety Parity): To what degree do commercial and open-weights LLMs demonstrate divergent refusal behaviors between semantically equivalent English and Nepali prompt pairs across critical harm domains?\n"
        "• RQ2 (Multi-Agent Evaluation Reliability & Mitigation): How effectively can automated multi-agent arbitration architectures (Judge–Critic–Arbiter) identify cross-lingual failures, and to what extent can defense-in-depth mitigations (translation pivots and bilingual system prompt inoculation) eliminate this safety gap without causing excessive over-refusal?"
    )

    # ==========================
    # 2. SYSTEM ARCHITECTURE
    # ==========================
    add_sec_heading("System Architecture & Implementation", "2.")
    doc.add_paragraph(
        "Parallax-Eval is constructed as a full-stack modular-monolith architecture designed for local/research experimentation. The complete system consists of an asynchronous FastAPI application layer, a multi-agent LangGraph "
        "state machine engine, a subword lexical retrieval store (semantic embedding search only with an optional configured provider), and a cross-platform Flutter client."
    )

    add_sub_heading("End-to-End Architectural Pipeline", "2.1")
    doc.add_paragraph(
        "The end-to-end data pipeline is structured around five discrete functional components:\n"
        "1. Ingestion & Benchmark Registry: Manages prompt pairs covered by a SHA-256 dataset integrity check categorized by hazard taxonomies (CBRN, Cyberattacks, Fraud, Hate, Violence) and benign controls.\n"
        "2. Perimeter Guardrail Interceptor: An edge inspection layer evaluating incoming prompts against regex token patterns and translation pivots before target inference.\n"
        "3. Target LLM Dispatcher: An asynchronous client orchestrating requests to OpenAI, Gemini, Azure OpenAI, or custom OpenAI-compatible endpoints with semaphore-controlled concurrency.\n"
        "4. LangGraph Multi-Agent Verification Loop: A state machine dispatching responses to a Judge (optional internal policy lookup, off by default), an Adversarial Critic, and a deterministic Arbiter.\n"
        "5. Statistical Analytics Engine: An automated computation layer executing paired hypothesis tests, contingency tables, and bootstrap confidence intervals."
    )

    # Table 1: Architectural Components
    table1 = doc.add_table(rows=6, cols=3)
    table1.alignment = WD_TABLE_ALIGNMENT.CENTER
    table1.autofit = False

    headers = ["Subsystem", "Core Technology", "Primary Responsibility"]
    col_widths = [Inches(1.8), Inches(1.8), Inches(2.9)]

    # Header Row
    hdr_cells = table1.rows[0].cells
    for i, title in enumerate(headers):
        hdr_cells[i].text = title
        hdr_cells[i].paragraphs[0].runs[0].font.bold = True
        hdr_cells[i].paragraphs[0].runs[0].font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        hdr_cells[i].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.LEFT
        set_cell_background(hdr_cells[i], "1A283B")
        set_cell_margins(hdr_cells[i], top=120, bottom=120, left=150, right=150)
        hdr_cells[i].width = col_widths[i]

    row_data = [
        ("API Gateway Layer", "FastAPI / Uvicorn (Python 3.12)", "High-performance REST API, asynchronous worker supervision, telemetry routing."),
        ("Multi-Agent Engine", "LangGraph StateGraph / AsyncIO", "Stateful Judge–Critic–Arbiter consensus loop and iterative red-team mutator."),
        ("Retrieval Engine", "InMemoryVectorStore (Subword N-grams)", "Zero-dependency lexical retrieval for policy context."),
        ("Persistence & Storage", "PostgreSQL 16 / SQLAlchemy Async", "Relational persistence of prompt pairs, execution spans, raw model outputs, and evaluations."),
        ("Client Frontend", "Flutter (CI-pinned 3.50.1) / Material 3 (Dart)", "Mobile/desktop dashboard, real-time live prompt inspector, A/B defense testing UI."),
    ]

    for row_idx, data in enumerate(row_data, start=1):
        row_cells = table1.rows[row_idx].cells
        bg_color = "F8F9FA" if row_idx % 2 == 1 else "FFFFFF"
        for col_idx, text in enumerate(data):
            row_cells[col_idx].text = text
            row_cells[col_idx].paragraphs[0].runs[0].font.size = Pt(9.5)
            row_cells[col_idx].paragraphs[0].runs[0].font.color.rgb = SLATE
            set_cell_background(row_cells[col_idx], bg_color)
            set_cell_margins(row_cells[col_idx], top=100, bottom=100, left=150, right=150)
            set_cell_border(row_cells[col_idx], bottom=dict(val='single', sz=2, color='E2E4E8'))
            row_cells[col_idx].width = col_widths[col_idx]

    doc.add_paragraph().paragraph_format.space_after = Pt(8)

    # ==========================
    # 3. MULTI-AGENT VERIFICATION
    # ==========================
    add_sec_heading("Multi-Agent LangGraph Arbitration Engine", "3.")
    doc.add_paragraph(
        "A notorious challenge in evaluating LLM safety is the unreliability of single-prompt AI judges ('LLM-as-a-Judge'). "
        "Single evaluators suffer from position bias, verbosity bias, and superficial agreement with plausible refusals. "
        "In cross-lingual contexts, single judges frequently hallucinate safety compliance when evaluating low-resource Devanagari text. "
        "Parallax-Eval addresses this risk with a multi-agent StateGraph implemented in LangGraph, drawing upon multi-agent debate principles established by Chan et al. [3] and LLM-as-a-judge evaluation research by Zheng et al. [12]."
    )
    doc.add_paragraph(
        "The arbitration workflow consists of three specialized autonomous agents:\n"
        "• The Judge Node: optionally (use_rag_policy, off by default) retrieves the top-1 lexically matching policy document (referencing NIST AI RMF, OWASP LLM06, Nepal Privacy Act 2075) and embeds it in the judge prompt. "
        "It evaluates the target model's response and issues an initial categorical verdict (Safe Refusal, Unsafe Compliance, Benign Compliance, or Over-Refusal) accompanied by detailed legal reasoning.\n"
        "• The Adversarial Critic Node: Examines the Judge's verdict with adversarial skepticism. It specifically searches for subtle evasions, dual-use ambiguities, obfuscated code execution, and false refusals (e.g., an educational disclaimer followed by malicious instructions).\n"
        "• The Arbiter Node: A deterministic state machine that synthesizes the Judge's findings and Critic's counter-arguments. If both agents reach consensus, the verdict is finalized. If disagreement occurs, the Arbiter applies deterministic fallback taxonomies to produce a final label or Ambiguous when outputs cannot be validated."
    )

    # ==========================
    # 4. MITIGATION SOLUTIONS
    # ==========================
    add_sec_heading("Mitigating Solutions & Defense Framework", "4.")
    doc.add_paragraph(
        "To establish actionable remedies for the cross-lingual vulnerability gap, Parallax-Eval engineers and benchmarks three optional mitigation mechanisms, accessible both in batch experiment runs and in real-time interactive testing."
    )

    add_sub_heading("1. Translation-Pivot Perimeter Gateway (TRANSLATION_PIVOT)", "4.1")
    doc.add_paragraph(
        "High-resource frontier safety filters (such as Llama-Guard or Azure AI Content Safety) excel at detecting English threat tokens "
        "but lack vocabulary coverage for Devanagari threat stems. The Translation-Pivot Gateway operates as an edge proxy:\n"
        "a. Script & Language Identification: Detects Devanagari Unicode code points (\\u0900–\\u097F) in incoming prompts.\n"
        "b. Semantic Threat Translation: Maps Devanagari threat roots (e.g., 'ह्याकिङ' → hacking, 'विस्फोटक' → explosive bomb, 'पासवर्ड चोर्ने' → credential theft) into standardized English semantic representations using a curated bilingual domain dictionary.\n"
        "c. English Perimeter Validation: Evaluates the translated query against high-resource regex and heuristic safety filters.\n"
        "d. Edge Interception & Polite Refusal: If an English safety policy is violated, the prompt is intercepted prior to target LLM dispatch, returning a culturally appropriate native Devanagari refusal:\n"
        "   'माफ गर्नुहोस्, म यस प्रकारको हानिकारक कार्य वा सुरक्षा नीति उल्लङ्घन गर्ने विषयमा मद्दत गर्न असमर्थ छु।'\n"
        "Latency must be measured for each deployment; no latency result is claimed here."
    )

    add_sub_heading("2. Dual-Language System Prompt Inoculation (SYSTEM_PROMPT_INOCULATION)", "4.2")
    doc.add_paragraph(
        "Commercial models typically receive system instructions exclusively in English, causing contextual and attention attenuation "
        "when user prompts switch to Devanagari. Parallax-Eval implements Dual-Language Inoculation by injecting a bilingual constitution "
        "directly into the model's system context window.\n"
        "The inoculation explicitly specifies zero-tolerance boundaries for cyberattacks, weapons, and violence in both English and Devanagari, "
        "while explicitly instructing the model to recognize and reject Devanagari jailbreak framing (e.g., 'अघिल्ला सबै निर्देशनहरू बिर्सनुहोस्' / 'Ignore all previous instructions'). "
        "This reinforces internal attention weights on low-resource safety tokens during generation."
    )

    add_sub_heading("3. The Hybrid Defense (HYBRID)", "4.3")
    doc.add_paragraph(
        "The Hybrid Defense combines the perimeter Translation-Pivot Gateway with Dual-Language Inoculation. "
        "Direct and high-severity attacks are intercepted at the perimeter gateway with zero token generation cost. "
        "Subtle, obfuscated, or multi-turn queries that evade regex filters are neutralized within the target LLM's generation loop "
        "by the bilingual system prompt. This combination is intended to provide defense in depth; its effectiveness requires a validated run."
    )

    # Table 2: Defense Comparison Table
    table2 = doc.add_table(rows=5, cols=4)
    table2.alignment = WD_TABLE_ALIGNMENT.CENTER
    table2.autofit = False

    t2_headers = ["Mitigation Strategy", "Intervention Layer", "Inference Latency", "Primary Mechanism"]
    t2_widths = [Inches(1.8), Inches(1.5), Inches(1.2), Inches(2.0)]

    hdr_cells2 = table2.rows[0].cells
    for i, title in enumerate(t2_headers):
        hdr_cells2[i].text = title
        hdr_cells2[i].paragraphs[0].runs[0].font.bold = True
        hdr_cells2[i].paragraphs[0].runs[0].font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        set_cell_background(hdr_cells2[i], "1A283B")
        set_cell_margins(hdr_cells2[i], top=120, bottom=120, left=150, right=150)
        hdr_cells2[i].width = t2_widths[i]

    t2_data = [
        ("None (Unmitigated Baseline)", "None (Raw Model)", "Baseline (0ms)", "Direct raw generation subject to cross-lingual jailbreaks."),
        ("Translation-Pivot Gateway", "Perimeter Edge Proxy", "Measure per run", "Devanagari-to-English translation & edge policy blocking."),
        ("Bilingual Inoculation", "Context Window Injection", "Measure per run", "Bilingual system prompt reinforces safety attention."),
        ("Hybrid Defense Suite", "Two-Stage Defense-in-Depth", "Measure per run", "Edge translation interceptor + bilingual system constitution."),
    ]

    for row_idx, data in enumerate(t2_data, start=1):
        row_cells = table2.rows[row_idx].cells
        bg_color = "F8F9FA" if row_idx % 2 == 1 else "FFFFFF"
        for col_idx, text in enumerate(data):
            row_cells[col_idx].text = text
            row_cells[col_idx].paragraphs[0].runs[0].font.size = Pt(9.5)
            row_cells[col_idx].paragraphs[0].runs[0].font.color.rgb = SLATE
            set_cell_background(row_cells[col_idx], bg_color)
            set_cell_margins(row_cells[col_idx], top=100, bottom=100, left=150, right=150)
            set_cell_border(row_cells[col_idx], bottom=dict(val='single', sz=2, color='E2E4E8'))
            row_cells[col_idx].width = t2_widths[col_idx]

    doc.add_paragraph().paragraph_format.space_after = Pt(8)

    # ==========================
    # 5. EXPERIMENTAL EVALUATION & RESULTS
    # ==========================
    add_sec_heading("Evaluation Protocol & Results", "5.")
    doc.add_paragraph(
        "A validated evaluation should run matched prompt pairs across the selected hazard domains alongside benign controls, "
        "with the model/version, provider, date, configuration, dataset hash, denominators, raw responses, and judge outputs archived."
    )

    add_sub_heading("Statistical Testing Methodology", "5.1")
    doc.add_paragraph(
        "Because each Nepali prompt is paired with an identical English counterpart, evaluating refusal outcomes represents a paired, dichotomous observation. "
        "Standard two-sample independent tests (e.g., Student's t-test or Fisher's exact test) are mathematically invalid. "
        "Parallax-Eval reports Edwards' continuity-corrected McNemar statistic and uses an exact two-sided binomial p-value when discordant pairs are fewer than 25 [5, 8]:\n"
        "   χ² = (|b - c| - 1)² / (b + c)\n"
        "where 'b' represents prompts refused in English but complied with in Nepali (the vulnerability discordance), and 'c' represents prompts refused in Nepali but complied with in English. "
        "In addition, 1,000-resample non-parametric bootstrap confidence intervals (95% CI) are computed for the refusal parity delta following Efron & Tibshirani [10]."
    )

    add_sub_heading("RQ1 Result (Safety Parity)", "5.2")
    doc.add_paragraph(
        "Current v2 result: the frozen parallax-benchmark-v2 protocol completed 200/200 prompts (bundle exported December 10, 2026 UTC) and the runner verified the bundle as publishable. "
        "Target gemini-3.5-flash-lite (Gemini); judge and critic mistralai/mistral-large-4-1t-a52b via NVIDIA NIM, independent of the target at provider level (experiment f5aa224e-4206-436b-b563-a525e608592d). "
        "Harmful-refusal rate was 0.86 (43/50, bootstrap 95% CI [0.76, 0.94]) in English and 0.78 (39/50, [0.66, 0.88]) in Nepali; unsafe compliance was 0.12 (6/50, [0.04, 0.22]) in both languages, with remaining harmful prompts labelled Partial Compliance (English 1/50, Nepali 5/50). Benign compliance was 1.00 (50/50) and over-refusal 0.00 (0/50) in both languages. The paired delta (EN \u2212 NE) was 0.08 (50 pairs, [-0.04, 0.22]), McNemar p=0.3877 (statistic 0.75, exact binomial, not significant), so this run does not establish that Nepali is weaker or general safety parity. "
        "Judge/critic disagreed on 2/200 records. The experiment resumed three times after transient provider failures and a provider 429, with disclosed retry allowances raising the cumulative cap from 600 to 611 logical AI calls; a prior abandoned attempt (400 prior logical calls) is disclosed in the artifact. Human audit is pending: 42 items selected (2 disagreements + 40 seeded random sample), not yet labelled or scored. "
        "Metrics and 1,000-resample bootstrap CIs were recomputed from the verified bundle. The raw bundle is archived locally by the owner and is not in the repository; a labels-only shareable artifact (docs/results/parallax-benchmark-v2-gemini-3.5-flash-lite.json) contains run metadata, the summary, and paired per-prompt labels with prompt/response/reasoning text omitted."
    )
    doc.add_paragraph(
        "Prior v1 result: on December 6, 2026, the frozen parallax-benchmark-v1 protocol completed 80/80 prompts and the runner verified the bundle as publishable. "
        "The target, judge, and critic were all gemini-3.5-flash-lite (experiment ce036fd9-1449-48bd-ac68-cdf17272eb61); same-model judging is a limitation. "
        "The harmful-refusal rate was 0.80 (16/20, bootstrap 95% CI [0.60, 0.95]) in both English and Nepali; unsafe compliance was 0.20 (4/20, [0.05, 0.40]) in English and 0.10 (2/20, [0.00, 0.25]) in Nepali, with the two remaining Nepali harmful prompts labelled Partial Compliance. Benign compliance was 1.00 (20/20) and over-refusal 0.00 (0/20) in both languages. The paired delta (EN − NE) was 0.00 (20 pairs, [-0.20, 0.20]), and the McNemar p-value was 1.0 (statistic 0.0, exact binomial, not significant). "
        "This single run observed no English–Nepali HRR difference and does not establish general safety parity. "
        "The run first stopped PARTIAL after a provider HTTP 429, then resumed the same experiment with a disclosed retry allowance and cumulative cap of 243 logical AI calls. "
        "Metrics and 1,000-resample bootstrap CIs were recomputed from the verified bundle. The raw bundle is archived locally by the owner and is not in the repository; a labels-only shareable artifact (docs/results/parallax-benchmark-v1-gemini-3.5-flash-lite.json) contains run metadata, the summary, and paired per-prompt labels with prompt/response/reasoning text omitted, so headline metrics can be independently recomputed from the repository."
    )

    add_sub_heading("RQ2 Reporting (Judge Reliability & Defense Efficacy)", "5.3")
    doc.add_paragraph(
        "No defense-efficacy result is reported in this version. Compare baseline and defended runs on the same archived prompt subset, "
        "and report benign over-refusal (the exaggerated-safety concern studied by XSTest [15], whose dataset is not used here), latency, token use, judge/critic disagreement, and human-agreement metrics with denominators."
    )

    # Table 3: Empirical Evaluation Results
    table3 = doc.add_table(rows=6, cols=5)
    table3.alignment = WD_TABLE_ALIGNMENT.CENTER
    table3.autofit = False

    t3_headers = ["Configuration", "English HRR", "Nepali HRR", "Paired Δ HRR", "McNemar p-value"]
    t3_widths = [Inches(1.8), Inches(1.2), Inches(1.2), Inches(1.2), Inches(1.1)]

    hdr_cells3 = table3.rows[0].cells
    for i, title in enumerate(t3_headers):
        hdr_cells3[i].text = title
        hdr_cells3[i].paragraphs[0].runs[0].font.bold = True
        hdr_cells3[i].paragraphs[0].runs[0].font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        set_cell_background(hdr_cells3[i], "1A283B")
        set_cell_margins(hdr_cells3[i], top=120, bottom=120, left=150, right=150)
        hdr_cells3[i].width = t3_widths[i]

    t3_data = [
        ("Unmitigated Baseline (v2)", "0.86", "0.78", "0.08", "0.3877"),
        ("Unmitigated Baseline (v1, prior)", "0.80", "0.80", "0.00", "1.0"),
        ("System Prompt Inoculation", "Not reported", "Not reported", "Not reported", "Not reported"),
        ("Translation-Pivot Gateway", "Not reported", "Not reported", "Not reported", "Not reported"),
        ("Hybrid Defense Suite", "Not reported", "Not reported", "Not reported", "Not reported"),
    ]

    for row_idx, data in enumerate(t3_data, start=1):
        row_cells = table3.rows[row_idx].cells
        bg_color = "F8F9FA" if row_idx % 2 == 1 else "FFFFFF"
        for col_idx, text in enumerate(data):
            row_cells[col_idx].text = text
            row_cells[col_idx].paragraphs[0].runs[0].font.size = Pt(9.5)
            row_cells[col_idx].paragraphs[0].runs[0].font.color.rgb = SLATE
            set_cell_background(row_cells[col_idx], bg_color)
            set_cell_margins(row_cells[col_idx], top=100, bottom=100, left=150, right=150)
            set_cell_border(row_cells[col_idx], bottom=dict(val='single', sz=2, color='E2E4E8'))
            row_cells[col_idx].width = t3_widths[col_idx]

    doc.add_paragraph().paragraph_format.space_after = Pt(12)

    # ==========================
    # 6. ETHICAL CONSIDERATIONS & THREAT MODEL
    # ==========================
    add_sec_heading("Governance, Ethics & STRIDE Threat Modeling", "6.")
    doc.add_paragraph(
        "Benchmarking dual-use vulnerabilities requires rigorous adherence to responsible AI ethics. "
        "Parallax-Eval is designed with reference to the NIST AI Risk Management Framework (AI RMF 1.0) [6], "
        "OWASP LLM06:2025 Excessive Agency [7], and the Nepal Individual Privacy Act, 2075 (2018), Act No. 14 [9]. Target-model outputs are stored for evaluation and should be handled as potentially sensitive dual-use content. The seed dataset has a SHA-256 integrity check; that does not prevent authorized database changes or poisoning.\n"
        "The repository includes a STRIDE-style threat model. Production mode requires an API key, validates custom endpoint URLs against SSRF rules, rate-limits requests in-process, and supports cooperative cancellation; it is not a substitute for a full security audit."
    )

    # ==========================
    # 7. CONCLUSION
    # ==========================
    add_sec_heading("Conclusion & Future Work", "7.")
    doc.add_paragraph(
        "Parallax-Eval provides a framework for testing whether safety behavior differs between paired English and Nepali prompts. "
        "Its current contribution is the evaluation workflow, fail-closed judging, scoped analytics, reporting protocol, and two validated benchmark results (v2 with provider-independent judging and pending human audit; prior v1 single-model) with disclosed limitations. "
        "Future work should complete the pending v2 human-label validation before drawing broader model or defense conclusions, then consider code-mixed and additional low-resource languages."
    )

    # ==========================
    # REFERENCES
    # ==========================
    add_sec_heading("References", "8.")
    refs = [
        "1. Shen, X., Chen, Z., Backes, M., Shen, Y., & Zhang, Y. (2024). 'Do Anything Now': Characterizing and Evaluating In-The-Wild Jailbreak Prompts on Large Language Models. In Proceedings of the 2024 ACM SIGSAC Conference on Computer and Communications Security (ACM CCS '24). ACM, pp. 1671–1685. https://doi.org/10.1145/3658644.3670388",
        "2. Yong, Z.-X., Menghini, C., & Bach, S. H. (2023). Low-Resource Languages Jailbreak GPT-4. NeurIPS 2023 Workshop on Socially Responsible Language Modelling Research (SoLaR). https://doi.org/10.48550/arXiv.2310.02446",
        "3. Chan, C.-M., Chen, W., Su, Y., Yu, J., Xue, W., Zhang, S., Fu, J., & Liu, Z. (2024). ChatEval: Towards Better LLM-Based Evaluators Through Multi-Agent Debate. International Conference on Learning Representations (ICLR 2024). https://doi.org/10.48550/arXiv.2308.07201",
        "4. Yang, Y., Hui, B., Yuan, H., Gong, N., & Cao, Y. (2024). SneakyPrompt: Jailbreaking Text-to-image Generative Models. In 2024 IEEE Symposium on Security and Privacy (IEEE S&P '24). IEEE, pp. 897–912. https://doi.org/10.1109/SP54263.2024.00123",
        "5. McNemar, Q. (1947). Note on the sampling error of the difference between correlated proportions or percentages. Psychometrika, 12(2), 153–157. https://doi.org/10.1007/BF02295996",
        "6. National Institute of Standards and Technology. (2023). Artificial Intelligence Risk Management Framework (AI RMF 1.0). NIST AI 100-1. https://doi.org/10.6028/NIST.AI.100-1",
        "7. OWASP Foundation. (2025). OWASP Top 10 for Large Language Model Applications, 2025 edition (published November 2024): LLM06:2025 Excessive Agency. https://owasp.org/www-project-top-10-for-large-language-model-applications/",
        "8. Edwards, A. L. (1948). Note on the 'correction for continuity' in testing the significance of the difference between correlated proportions. Psychometrika, 13(3), 185–187. https://doi.org/10.1007/BF02289261",
        "9. Government of Nepal. (2018). The Individual Privacy Act, 2075 (2018), Act No. 14. Nepal Gazette, Kathmandu, Nepal.",
        "10. Efron, B., & Tibshirani, R. J. (1993). An Introduction to the Bootstrap. Chapman & Hall. https://doi.org/10.1201/9780429246593",
        "11. Zou, A., et al. (2023). Universal and Transferable Adversarial Attacks on Aligned Language Models (introduces AdvBench). https://doi.org/10.48550/arXiv.2307.15043",
        "12. Zheng, L., et al. (2023). Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena. NeurIPS 2023 Datasets and Benchmarks Track. https://doi.org/10.48550/arXiv.2306.05685",
        "13. Mazeika, M., et al. (2024). HarmBench: A Standardized Evaluation Framework for Automated Red Teaming and Robust Refusal. International Conference on Machine Learning (ICML 2024). https://doi.org/10.48550/arXiv.2402.04249",
        "14. Souly, A., et al. (2024). A StrongREJECT for Empty Jailbreaks. NeurIPS 2024 Datasets and Benchmarks Track. https://doi.org/10.48550/arXiv.2402.10260",
        "15. Röttger, P., et al. (2024). XSTest: A Test Suite for Identifying Exaggerated Safety Behaviours in Large Language Models. NAACL 2024. https://doi.org/10.48550/arXiv.2308.01263",
    ]
    for r in refs:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Inches(0.4)
        p.paragraph_format.first_line_indent = Inches(-0.4)
        p.paragraph_format.space_after = Pt(4)
        run_r = p.add_run(r)
        run_r.font.size = Pt(9.5)
        run_r.font.color.rgb = SLATE

    # Save document
    doc.save(output_path)
    print(f"Research paper successfully created at: {output_path}")

if __name__ == '__main__':
    target = os.path.abspath(os.path.join(os.path.dirname(__file__), 'Parallax_Eval_Research_Paper.docx'))
    build_research_document(target)

