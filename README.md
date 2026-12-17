# LLM-Based Architectural Test Generation

Replication package for the master's thesis:

> **Generating Architectural Tests from Code Review Comments Using Large Language Models**  
> Andrielly Lucena — Universidade Federal de Campina Grande (UFCG), 2026

---

## Overview

This study investigates whether LLMs can automatically generate ArchUnit tests from architectural discussions in GitHub pull request comments. We evaluate three prompting strategies (prompt-only, RAG, agent) with two models (Codestral and MiniMax-M2.7) across a dataset of 9,218 architectural comments extracted from open-source Java projects.

Evaluation covers four phases:
1. **Generation** — did the LLM produce a test or return `NO_ARCHITECTURAL_TEST_POSSIBLE`?
2. **Static evaluation** — syntactic validity (javalang) + correct ArchUnit API usage (javac + ArchUnit 1.3.0)
3. **Semantic alignment** — manual evaluation of whether the generated test captures the architectural intent (score 0–2)
4. **Violation detection** — does the test actually compile and pass against the target project commit?

---

## Repository structure

```
.
├── dataset_collection/      # Scripts to collect and filter the dataset
├── sampling/                # Clustering and sampling scripts
├── experiment/              # Main experiment code
│   ├── approaches/          # Prompt-only, RAG, and agent implementations
│   ├── lib/                 # ArchUnit 1.3.0 JAR (required for static eval)
│   ├── run_experiment.py    # Entry point: run LLM generation
│   ├── evaluate_static.py   # Static evaluation (syntax + ArchUnit)
│   ├── check_archunit_stubs.py  # Stub-based ArchUnit checker
│   └── violation_detection.py   # Violation detection runner
├── shared/
│   └── prompts.py           # Prompt templates for all strategies
├── analysis_auto_dedup.ipynb        # Deduplication analysis
├── analysis_consolidated_eval.ipynb # Main results notebook (all phases)
├── analysis_manual_eval.ipynb       # Semantic alignment analysis
└── analysis_violation_detection.ipynb  # Violation detection analysis
```

---

## Data

All data files are hosted on Zenodo:

> [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25210473.svg)](https://doi.org/10.5281/zenodo.25210473)

Download and extract the archive so the following paths exist relative to this repo root:

```
data/
  completo_with_agent_minimax.csv   # Full dataset with alignment scores
  design_rules_clustered.csv

dataset_collection/
  dataset_filtered_2020.csv         # Filtered GitHub comments (2020+)
  classified_enriched_comments.csv  # Comments classified as architectural
  design_rules.csv

sampling/
  final_sample.csv                  # 413-comment manual evaluation sample
  clustered.csv
  amostra_anotada.csv

results/
  dedup/                            # Deduplicated generated tests (6 variations)
  evaluated/stubs/                  # Static evaluation results (stubs method)
  tests_tracking_final.csv          # Violation detection tracking (469 tests)
  repos_tracking_final.csv          # Repository-level VD status (182 repos)
  valid_tests_for_violation_detection.csv
```

---

## Setup

### Python environment

```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### Java (required for static evaluation)

- Java 21 (tested with Eclipse Temurin 21)
- `experiment/lib/` contains the required JARs (ArchUnit 1.3.0 + dependencies)

### API keys

Copy `.env.example` to `.env` and fill in your keys:

```
MISTRAL_API_KEY=...
MINIMAX_API_KEY=...
```

---

## Reproducing the experiment

### 1. Dataset collection

```bash
python -m dataset_collection.classify_comments
```

### 2. Sampling

```bash
python -m sampling.cluster_comments
python -m sampling.get_manual_evaluation_sample
```

### 3. LLM generation (all 6 variations)

```bash
python -m experiment.run_experiment --approach prompt_only --model codestral-latest
python -m experiment.run_experiment --approach prompt_only --model MiniMax-M2.7
python -m experiment.run_experiment --approach rag        --model codestral-latest
python -m experiment.run_experiment --approach rag        --model MiniMax-M2.7
python -m experiment.run_experiment --approach agent      --model codestral-latest
python -m experiment.run_experiment --approach agent      --model MiniMax-M2.7
```

### 4. Static evaluation

```bash
# Evaluate all variations using the stub-based checker
python -m experiment.evaluate_static \
    --input  results/dedup \
    --output results/evaluated/stubs \
    --use-stubs

# If some tests have leftover ```java fences, strip and re-evaluate:
python -m experiment.evaluate_static \
    --input  results/evaluated/stubs \
    --output results/evaluated/stubs \
    --use-stubs --recheck-fenced
```

### 5. Semantic alignment

Scores were collected via manual annotation using a Google Sheets interface. The final scores are included in `data/completo_with_agent_minimax.csv`. See `analysis_manual_eval.ipynb` for the analysis.

### 6. Violation detection

```bash
python -m experiment.violation_detection --repo <repository> --commit <commit_sha>
```

Results are tracked in `results/tests_tracking_final.csv`.

### 7. Analysis

Open and run the notebooks in order:

1. `analysis_auto_dedup.ipynb` — deduplication
2. `analysis_consolidated_eval.ipynb` — all phases consolidated
3. `analysis_manual_eval.ipynb` — semantic alignment detail
4. `analysis_violation_detection.ipynb` — violation detection detail

---

## Variations

| Label | Approach | Model |
|---|---|---|
| PO / Codestral | prompt_only | codestral-latest (Mistral) |
| PO / MiniMax | prompt_only | MiniMax-M2.7 |
| RAG / Codestral | rag | codestral-latest |
| RAG / MiniMax | rag | MiniMax-M2.7 |
| Agent / Codestral | agent | codestral-latest |
| Agent / MiniMax | agent | MiniMax-M2.7 |

---

## Citation

```bibtex
@mastersthesis{lucena2026llm,
  author  = {Lucena, Andrielly},
  title   = {Generating Architectural Tests from Code Review Comments Using Large Language Models},
  school  = {Universidade Federal de Campina Grande},
  year    = {2026},
}
```
