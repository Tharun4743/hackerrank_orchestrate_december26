<div align="center">

# 🎯 HackerRank Orchestrate — Campaign Budget & Creative Intelligence Agent

**Autonomous multi-modal marketing analytics agent that optimizes ad spend across 30 client campaigns and 500 decision requests under strict `as_of` temporal cutoffs, secondary metric guardrails, and A/B evidence rules.**

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Google Gemini](https://img.shields.io/badge/Google_Gemini-GenAI_SDK-4285F4?style=for-the-badge&logo=googlegemini&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-8_Relational_Stores-003B57?style=for-the-badge&logo=sqlite&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-Structured_Output-E92063?style=for-the-badge&logo=pydantic&logoColor=white)
![Evaluation](https://img.shields.io/badge/Scored_Evaluation-500%2F500_PASS-10B981?style=for-the-badge)

</div>

---

## 📊 Visual Preview

> **Verified Pipeline Evaluation (`code/evaluation/evaluation.md`):** **500 / 500** scored cases **PASS** (0 WARN, 0 FAIL) across budget reconciliation, scope eligibility, spend caps, `as_of` citation verification, and structured JSON output contracts.

---

## Existing Solutions & Critical Gaps

- **Temporal Data Leakage in Standard Analytics**: Naive SQL queries or LLM pipelines often aggregate full-table metrics without enforcing strict `as_of` timestamp cutoffs, leaking future delivery, outcome, or A/B test data into historical budget decisions.
- **Unstructured & Unvalidated LLM Allocations**: Purely prompt-driven budget agents frequently hallucinate ineligible scopes, violate `max_spend_usd` or `ad_limits` caps, ignore secondary metric guardrails (`<=`, `<`, `>=`, `>`), or fail budget conservation (`sum(allocation_usd) + unallocated_budget_usd != budget_usd`).
- **Siloed Creative & Telemetry Evaluation**: Traditional tabular optimizers ignore ad creative assets (images and videos) and timestamped video segment metrics, missing visual/CTA alignment with campaign briefs.

---

## Proposed Solution

This project implements an autonomous, multimodal marketing analytics agent (`CampaignAgent`) that pairs **temporal `as_of` SQLite isolation** and **multimodal Gemini creative inspection** with **deterministic post-validation guardrails**:

1. **Strict Temporal Isolation (`code/data_loader.py`)**: Filters all 8 SQLite evidence tables (`case_scopes`, `ads`, `ad_limits`, `delivery_report`, `outcome_reports`, `secondary_reports`, `ab_tests`, `video_segment_metrics`) and campaign briefs to `<= as_of` before any reasoning occurs.
2. **Multimodal Creative Caching (`code/media_inspector.py`)**: Inspects image and video ad creatives via `google-genai` to extract visual subjects, text overlays, CTAs, and scene breakdowns, caching results in `code/media_cache.json`.
3. **Deterministic Post-Validation (`CampaignAgent._post_validate`)**: Enforces `eligible == 1` scopes, `scope.max_spend_usd` and `ad_limits.max_spend_usd` caps, secondary metric compliance, and exact budget conservation before writing `output.csv`.

---

## Technical Approach & System Architecture

```mermaid
flowchart LR
    A["SQLite Evidence Stores and Briefs (8 DBs + 30 Campaign Briefs)"] --> B["DataLoader (as_of Cutoff Filter)"]
    M["Ad Creative Assets (Images and Videos)"] --> C["MediaInspector (Gemini Multimodal + Cache)"]
    B --> D["CampaignAgent (Precomputed Metrics + LLM)"]
    C --> D
    D --> E["Deterministic Post-Validator (Caps, Eligibility and Budget)"]
    E --> F["output.csv (500 Campaign Plans)"]
    F --> G["Automated Evaluator (evaluation.md and usage_report.md)"]
```

---

## Impact

- **100% Evaluation Pass Rate**: Achieves **500 / 500 PASS** (0 WARN, 0 FAIL) in `code/evaluation/evaluation.md` across all 30 client campaigns and 500 decision requests.
- **Zero Budget or Policy Violations**: Deterministic post-validation guarantees exact budget reconciliation, strict `as_of`-valid `evidence_refs_json` citations, and zero spend-cap or secondary-metric breaches.
- **Resumable High-Throughput Execution**: Multi-threaded orchestration (8 worker threads) with JSONL checkpointing and round-robin `GEMINI_API_KEYS` rotation enables reliable, fault-tolerant batch processing.

---

## ✨ Key Features

- **Temporal `as_of` Evidence Isolation (`code/data_loader.py`)**: Queries 8 SQLite tables (`case_scopes`, `ads`, `ad_limits`, `delivery_report`, `outcome_reports`, `secondary_reports`, `ab_tests`, `video_segment_metrics`) and campaign markdown briefs while strictly filtering records to `<= as_of` and resolving peer ad deliveries.
- **Multimodal Creative & Video Inspection (`code/media_inspector.py`)**: Analyzes ad images (`.png`, `.jpg`, `.jpeg`, `.webp`) and videos (`.mp4`, `.mov`, `.webm`) via `google-genai` to extract visual subjects, text overlays, CTAs, and timestamped scenes with thread-safe JSON caching in `code/media_cache.json`.
- **Precomputed Funnel & Guardrail Analytics (`code/agent.py`)**: Aggregates per-`(ad_id, scope_id)` spend, impressions, clicks, confirmed outcomes, cost-per-outcome, and secondary rate compliance (`<=`, `<`, `>=`, `>`) before prompting, enforcing structured `CampaignPlanOutput` schemas via Pydantic.
- **Deterministic Post-Validation Guardrails (`CampaignAgent._post_validate`)**: Verifies `eligible == 1` scopes, enforces `scope.max_spend_usd` and `ad_limits.max_spend_usd` caps, blocks placements failing secondary constraints, reconciles `sum(allocation_usd) + unallocated_budget_usd == budget_usd`, and validates proposed A/B test budgets.
- **Multi-Backend LLM Orchestration & Concurrent Execution (`code/main.py`)**: Supports Google Gemini (with `GEMINI_API_KEYS` round-robin rotation and backoff retries), OpenRouter, Groq, local OpenAI-compatible endpoints, and HuggingFace `transformers`, running across 8 worker threads with resumable JSONL checkpointing.
- **Full-Run Automated Auditing (`code/evaluation/evaluator.py`)**: Independently verifies all 500 rows in `output.csv` against budget math, eligibility rules, `as_of`-valid `evidence_refs_json` source IDs, and schema completeness, achieving a **500/500 PASS** score.

---

## 🛠️ Tech Stack

| Layer | Technology | Role in Architecture |
| --- | --- | --- |
| **Core Runtime** | Python 3, `concurrent.futures` | Multi-threaded case orchestration, CLI pipeline, and checkpointing |
| **AI & Multimodal** | Google GenAI SDK (`google-genai`), Gemini 3.5 Flash Lite | Structured JSON campaign reasoning and image/video creative inspection |
| **Alternative Backends** | OpenRouter, Groq, Local LLM (`urllib`), HuggingFace `transformers` | Pluggable inference routing via environment configuration |
| **Schema & Validation** | Pydantic (`BaseModel`), Deterministic Post-Validator | Strict JSON contract enforcement, spend cap clamping, and budget conservation |
| **Data Layer** | SQLite3 (8 relational databases), Markdown Briefs, CSV | `as_of`-filtered campaign telemetry, A/B arms, video segments, and output serialization |
| **Evaluation & Telemetry** | Custom Python Evaluator (`evaluate_predictions`) | Automated 500-case verification and token/cost reporting |

---

## 👤 Author & Links

<table border="0" itemscope itemtype="https://schema.org/Person">
  <tr>
    <td width="130" align="center" valign="middle">
      <img src="https://github.com/Tharun4743.png" width="105" style="border-radius: 6px;" alt="Tharunkumar K — Full Stack Developer & AI Systems Engineer at V.S.B. Engineering College" title="Tharunkumar K — V.S.B. Engineering College (VSBEC)" itemprop="image" />
    </td>
    <td>
      <h3 itemprop="name">Tharunkumar K</h3>
      <p>
        <b itemprop="jobTitle">Full-Stack Systems Engineer &amp; AI/ML Developer</b> | <b>V.S.B. Engineering College (VSBEC)</b><br/>
        🎓 <b>B.Tech in Information Technology</b> — <b>V.S.B. Engineering College, Karur</b> (Batch 2024–2028)<br/>
        💼 <b>Full-Stack Engineering Intern</b> — <b>Neura Global</b> (Certificate ID: <code>NG/SIP/2026/015</code>) · <b>Software Intern</b> — <b>Infosys Springboard</b><br/>
        🏆 <b>1st Place Winner</b> — <b>Code Thugs 2K26</b> | 🥉 <b>3rd Prize</b> — <b>Neural Minds AI/ML Hackathon</b><br/>
        🇮🇳 <b>National Finalist</b> — <b>Odoo × NMIT 2026 &amp; India Innovates 2026</b> | 🚀 <b>SIH 2025 &amp; 2026 Top 50 Nominee</b>
      </p>
      <p>
        🚀 <b>Flagship Engineering Systems:</b><br/>
        • ⚡ <b>GOAT Code Editor (GOAT-CE)</b> — Real-Time Collaborative Web IDE, WebRTC Voice Mesh &amp; AI &nbsp;<a href="https://github.com/Tharun4743/GOAT-CE"><img src="https://img.shields.io/badge/Code-181717?style=flat-square&logo=github&logoColor=white" alt="Code" /></a>&nbsp;<a href="https://goatcode-editor.onrender.com"><img src="https://img.shields.io/badge/Live_Demo-10B981?style=flat-square&logo=vercel&logoColor=white" alt="Live Demo" /></a><br/>
        • 🏛️ <b>VSBEC IT Vault (TaskManager)</b> — Institutional Task Governance, Coding Sandbox &amp; LeetCode/GitHub Sync &nbsp;<a href="https://github.com/Tharun4743/taskmanager"><img src="https://img.shields.io/badge/Code-181717?style=flat-square&logo=github&logoColor=white" alt="Code" /></a>&nbsp;<a href="https://taskmanagervsbec.vercel.app/"><img src="https://img.shields.io/badge/Live_Demo-10B981?style=flat-square&logo=vercel&logoColor=white" alt="Live Demo" /></a><br/>
        <a href="https://tharunkumark4743.netlify.app/"><img src="https://img.shields.io/badge/Portfolio-0284c7?style=flat-square&logo=googlechrome&logoColor=white" alt="Portfolio" /></a>&nbsp;
        <a href="https://github.com/Tharun4743"><img src="https://img.shields.io/badge/GitHub-181717?style=flat-square&logo=github&logoColor=white" alt="GitHub" /></a>&nbsp;
        <a href="https://www.linkedin.com/in/tharunkumark4743"><img src="https://img.shields.io/badge/LinkedIn-0A66C2?style=flat-square&logo=linkedin&logoColor=white" alt="LinkedIn" /></a>&nbsp;
        <a href="https://leetcode.com/u/Tharunkumar__K/"><img src="https://img.shields.io/badge/LeetCode-FFA116?style=flat-square&logo=leetcode&logoColor=white" alt="LeetCode" /></a>&nbsp;
        <a href="mailto:tharunkumark42007@gmail.com"><img src="https://img.shields.io/badge/Email-EA4335?style=flat-square&logo=gmail&logoColor=white" alt="Email" /></a>
      </p>
    </td>
  </tr>
</table>

---

## 📄 License

This repository contains the HackerRank Orchestrate December 2026 challenge solution and dataset workspace authored for competitive evaluation and engineering portfolio review.

<!--
SEO & Recruiter Metadata:
Project: hackerrank_orchestrate_december26
Author: Tharunkumar K (Tharun4743) | B.Tech IT, V.S.B. Engineering College (VSBEC), Karur
Domain: Autonomous AI Agents, Marketing Analytics, Multimodal LLM Systems, Campaign Budget Optimization
Core Stack: Python, Google GenAI SDK (Gemini), Pydantic, SQLite, ThreadPoolExecutor, Structured JSON Outputs
Key Capabilities: Temporal as_of Filtering, Multimodal Ad Creative Inspection, A/B Test Analysis, Deterministic Post-Validation, Automated 500-Case Evaluation
Portfolio: https://tharunkumark4743.netlify.app/ | GitHub: https://github.com/Tharun4743
-->
