"""
Generate ArchUnit tests for all DESIGN_RULE comments in a classified CSV.

Usage:
    python -m experiment.run_experiment \\
        --approach [prompt_only | rag | agent | all] \\
        --input  dataset_collection/classified_enriched_comments.csv \\
        --output results/

Output per approach:
    results/<approach>_results.csv
    Columns: all original columns + generated_test, model, approach

The runner checkpoints progress: if interrupted, re-running skips already-
processed rows by reading the existing output file.
"""

import argparse
import csv
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent.parent

DEFAULT_INPUT = ROOT / "data" / "design_rules_clustered.csv"
DEFAULT_OUTPUT = ROOT / "results"

DESIGN_RULE_LABEL = "DESIGN_RULE"
CLASSIFICATION_COL = "is_design_restriction_2"
COMMENT_COL = "comment_body"
FILE_PATH_COL = "file_path"
URL_COL = "comment_url"
TOPIC_ID_COL = "topic_id"
OWNER_COL = "owner"
REPO_COL = "repo"
COMMENT_ID_COL = "comment_id"


def _load_approach(name: str):
    if name == "prompt_only":
        from experiment.approaches.prompt_only import PromptOnlyApproach
        return PromptOnlyApproach()
    if name == "rag":
        from experiment.approaches.rag import RAGApproach
        return RAGApproach()
    if name == "agent":
        from experiment.approaches.agent import AgentApproach
        return AgentApproach()
    raise ValueError(f"Unknown approach: {name}")


def _load_done_urls(output_path: Path) -> set[str]:
    """Return URLs already successfully processed (excludes ERROR rows so they are retried)."""
    if not output_path.exists():
        return set()
    done = set()
    with open(output_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            url = row.get(URL_COL, "").strip()
            if url and row.get("generated_test", "").strip() != "ERROR":
                done.add(url)
    return done


def run_approach(approach_name: str, input_path: Path, output_dir: Path, no_filter: bool = False):
    from experiment import config
    from experiment.github_context import fetch_project_context

    output_dir.mkdir(parents=True, exist_ok=True)
    model_slug = config.MODEL_NAME.replace("/", "__")
    output_path = output_dir / f"{approach_name}_{model_slug}_results.csv"

    approach = _load_approach(approach_name)
    done_urls = _load_done_urls(output_path)

    with open(input_path, newline="", encoding="utf-8") as infile:
        reader = csv.DictReader(infile)
        original_fields = reader.fieldnames or []
        extra_fields = ["generated_test", "reasoning", "approach", "model", "input_tokens", "output_tokens", "total_tokens", "cached_tokens", "finish_reason"]
        all_fields = original_fields + [f for f in extra_fields if f not in original_fields]

        has_classification_col = CLASSIFICATION_COL in (original_fields or [])
        skip_filter = no_filter or not has_classification_col

        rows_to_process = [
            row for row in reader
            if (skip_filter or row.get(CLASSIFICATION_COL, "").strip() == DESIGN_RULE_LABEL)
            and row.get(URL_COL, "").strip() not in done_urls
            and row.get(COMMENT_COL, "").strip()
        ]

    if not rows_to_process:
        if not skip_filter:
            print(f"[{approach_name}] Nothing to do (all rows already processed or no DESIGN_RULE rows).")
        else:
            print(f"[{approach_name}] Nothing to do (all rows already processed).")
        return

    print(f"[{approach_name}] Processing {len(rows_to_process)} rows → {output_path}")

    write_header = not output_path.exists()
    with open(output_path, "a", newline="", encoding="utf-8") as outfile:
        writer = csv.DictWriter(outfile, fieldnames=all_fields, extrasaction="ignore")
        if write_header:
            writer.writeheader()

        for i, row in enumerate(rows_to_process, 1):
            design_rule = row.get(COMMENT_COL, "").strip()
            file_path = row.get(FILE_PATH_COL, "").strip()
            owner = row.get(OWNER_COL, "").strip()
            repo = row.get(REPO_COL, "").strip()
            comment_id = row.get(COMMENT_ID_COL, "").strip()

            try:
                topic_id_raw = row.get(TOPIC_ID_COL, "")
                try:
                    topic_id = int(topic_id_raw) if topic_id_raw else None
                except (ValueError, TypeError):
                    topic_id = None

                project_context = fetch_project_context(owner, repo, file_path, comment_id=comment_id, comment=design_rule)

                generated = approach.generate(
                    design_rule,
                    file_path,
                    topic_id=topic_id,
                    project_context=project_context,
                    owner=owner,
                    repo=repo,
                )
            except Exception as e:
                print(f"  [{i}/{len(rows_to_process)}] ERROR: {e}")
                generated = "ERROR"
                # Reset so a failed call doesn't inherit token/finish_reason
                # values left over from the previous successful row.
                approach.last_input_tokens = 0
                approach.last_output_tokens = 0
                approach.last_cached_tokens = 0
                approach.last_reasoning = ""
                approach.last_finish_reason = ""

            inp = getattr(approach, "last_input_tokens", 0) or 0
            out = getattr(approach, "last_output_tokens", 0) or 0
            cached = getattr(approach, "last_cached_tokens", 0) or 0
            row["generated_test"] = generated
            row["reasoning"] = getattr(approach, "last_reasoning", "") or ""
            row["approach"] = approach_name
            row["model"] = config.MODEL_NAME
            row["input_tokens"] = inp
            row["output_tokens"] = out
            row["total_tokens"] = inp + out
            row["cached_tokens"] = cached
            row["finish_reason"] = getattr(approach, "last_finish_reason", "") or ""
            writer.writerow(row)
            outfile.flush()

            status = "NO_TEST" if generated == "NO_ARCHITECTURAL_TEST_POSSIBLE" else (
                "ERROR" if generated == "ERROR" else "OK"
            )
            print(f"  [{i}/{len(rows_to_process)}] {status}  {design_rule[:60]!r}")
            time.sleep(1)  # basic rate limiting

    print(f"[{approach_name}] Done. Results written to {output_path}\n")


def main():
    parser = argparse.ArgumentParser(description="Run ArchUnit test generation experiment")
    parser.add_argument(
        "--approach",
        choices=["prompt_only", "rag", "agent", "all"],
        required=True,
        help="Which approach to run (or 'all' to run all three sequentially)",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_INPUT,
        help=f"Path to classified comments CSV (default: {DEFAULT_INPUT})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Output directory (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--no-filter",
        action="store_true",
        help="Process all rows regardless of classification label (useful for curated samples)",
    )
    args = parser.parse_args()

    input_path = args.input
    if not input_path.exists():
        print(f"Error: input file not found: {input_path}", file=sys.stderr)
        sys.exit(1)

    approaches = ["prompt_only", "rag", "agent"] if args.approach == "all" else [args.approach]

    start = datetime.now()
    for name in approaches:
        run_approach(name, input_path, args.output, no_filter=args.no_filter)
    elapsed = datetime.now() - start
    print(f"Total time: {elapsed}")


if __name__ == "__main__":
    main()
