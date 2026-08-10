"""
Run LLM-as-Judge evaluation on generated ArchUnit tests.

Reads a *_results.csv produced by run_experiment.py and appends evaluation
columns: syntactic_validity, correct_archunit_usage, semantic_alignment_score,
violation_detection_potential, explanation.

Usage:
    python -m experiment.evaluate \\
        --input  results/prompt_only_results.csv \\
        --output results/prompt_only_evaluated.csv

    # Or evaluate all results at once:
    python -m experiment.evaluate --input results/ --output results/evaluated/

Rows where generated_test is NO_ARCHITECTURAL_TEST_POSSIBLE or ERROR are skipped
(evaluation columns are left empty).
"""

import argparse
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent

SKIP_VALUES = {"NO_ARCHITECTURAL_TEST_POSSIBLE", "ERROR", ""}
EVAL_FIELDS = [
    "syntactic_validity",
    "correct_archunit_usage",
    "semantic_alignment_score",
    "violation_detection_potential",
    "explanation",
]


def _parse_evaluation(raw: str) -> dict:
    """Extract JSON from LLM response (handles markdown code fences)."""
    raw = raw.strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        raw = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {
            "syntactic_validity": None,
            "correct_archunit_usage": None,
            "semantic_alignment_score": None,
            "violation_detection_potential": None,
            "explanation": f"parse_error: {raw[:200]}",
        }


def evaluate_file(input_path: Path, output_path: Path):
    from experiment import config
    from mistralai import Mistral
    from shared.prompts import get_evaluation_prompt

    client = Mistral(api_key=config.MISTRAL_API_KEY)

    # Load already-evaluated rows for checkpointing
    done_urls: set[str] = set()
    if output_path.exists():
        with open(output_path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                url = row.get("comment_url", "").strip()
                if url and any(row.get(ef) for ef in EVAL_FIELDS):
                    done_urls.add(url)

    with open(input_path, newline="", encoding="utf-8") as infile:
        reader = csv.DictReader(infile)
        original_fields = reader.fieldnames or []
        all_fields = original_fields + [f for f in EVAL_FIELDS if f not in original_fields]
        rows = list(reader)

    to_eval = [
        r for r in rows
        if r.get("generated_test", "").strip() not in SKIP_VALUES
        and r.get("comment_url", "").strip() not in done_urls
    ]

    print(f"Evaluating {len(to_eval)} rows from {input_path.name}")

    write_header = not output_path.exists()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "a", newline="", encoding="utf-8") as outfile:
        writer = csv.DictWriter(outfile, fieldnames=all_fields, extrasaction="ignore")
        if write_header:
            writer.writeheader()

        for i, row in enumerate(to_eval, 1):
            design_rule = row.get("comment_body", "").strip()
            test_code = row.get("generated_test", "").strip()

            prompt = get_evaluation_prompt(design_rule, test_code)
            try:
                response = client.chat.complete(
                    model=config.JUDGE_MODEL,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0,
                )
                raw = response.choices[0].message.content.strip()
                scores = _parse_evaluation(raw)
            except Exception as e:
                print(f"  [{i}/{len(to_eval)}] ERROR: {e}")
                scores = {f: None for f in EVAL_FIELDS}
                scores["explanation"] = f"api_error: {e}"

            for field in EVAL_FIELDS:
                row[field] = scores.get(field, "")

            writer.writerow(row)
            outfile.flush()

            score = scores.get("semantic_alignment_score", "?")
            print(f"  [{i}/{len(to_eval)}] semantic={score}  {design_rule[:60]!r}")
            time.sleep(1)

    print(f"Done. Results written to {output_path}\n")


def _print_summary(path: Path):
    """Print aggregate metrics from an evaluated CSV."""
    rows = []
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    total = len(rows)
    generated = [r for r in rows if r.get("generated_test", "") not in SKIP_VALUES]
    no_test = total - len(generated)

    def pct(n, d):
        return f"{n/d*100:.1f}%" if d > 0 else "N/A"

    def avg(vals):
        nums = [float(v) for v in vals if v not in ("", None)]
        return f"{sum(nums)/len(nums):.2f}" if nums else "N/A"

    syntactic = sum(1 for r in generated if str(r.get("syntactic_validity", "")).lower() == "true")
    archunit = sum(1 for r in generated if str(r.get("correct_archunit_usage", "")).lower() == "true")
    aligned = sum(1 for r in generated if r.get("semantic_alignment_score", "0") not in ("0", "", None))

    sem_scores = [r.get("semantic_alignment_score", "") for r in generated]
    vio_scores = [r.get("violation_detection_potential", "") for r in generated]

    approach = rows[0].get("approach", path.stem) if rows else path.stem
    model = rows[0].get("model", "?") if rows else "?"

    sep = "=" * 52
    print(sep)
    print(f"  {approach}  [{model}]")
    print(sep)
    print(f"  Total rows               : {total}")
    print(f"  NO_ARCHITECTURAL_TEST    : {no_test}  ({pct(no_test, total)})")
    print(f"  Tests generated          : {len(generated)}  ({pct(len(generated), total)})")
    print()
    print(f"  Syntactic validity       : {pct(syntactic, len(generated))}")
    print(f"  Correct ArchUnit usage   : {pct(archunit, len(generated))}")
    print(f"  Semantic alignment ≥1   : {pct(aligned, len(generated))}")
    print(f"  Avg semantic score       : {avg(sem_scores)}  (0-2)")
    print(f"  Avg violation detection  : {avg(vio_scores)}  (0-2)")
    print()


def main():
    parser = argparse.ArgumentParser(description="LLM-as-Judge evaluation of generated ArchUnit tests")
    parser.add_argument(
        "--input",
        type=Path,
        required=True,
        help="Path to a *_results.csv file or a directory containing multiple *_results.csv files",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Output path for evaluated CSV (or output directory if input is a directory)",
    )
    parser.add_argument(
        "--summary-only",
        action="store_true",
        help="Skip evaluation; just print summary stats from already-evaluated files",
    )
    args = parser.parse_args()

    if args.input.is_dir():
        inputs = sorted(args.input.glob("*_results.csv"))
        if not inputs:
            print(f"No *_results.csv files found in {args.input}", file=sys.stderr)
            sys.exit(1)
        for input_path in inputs:
            output_path = args.output / input_path.name.replace("_results.csv", "_evaluated.csv")
            if args.summary_only:
                _print_summary(output_path if output_path.exists() else input_path)
            else:
                evaluate_file(input_path, output_path)
                _print_summary(output_path)
    else:
        output_path = args.output
        if not args.summary_only:
            evaluate_file(args.input, output_path)
        _print_summary(output_path if output_path.exists() else args.input)


if __name__ == "__main__":
    main()
