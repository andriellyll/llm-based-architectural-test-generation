"""Debug helper for inspecting the generation pipeline.

Two modes:
  (default)  Print the exact messages that would be sent to the LLM — no API call.
  --run      Actually call the model and show the full execution trace:
               - RAG: retrieved docs + final response
               - Agent: each iteration, tool calls, tool results, final output

Usage:
    python -m experiment.debug_messages --input data/sample_10_mixed.csv --row 0
    python -m experiment.debug_messages --input data/sample_10_mixed.csv --row 0 --approach rag
    python -m experiment.debug_messages --input data/sample_10_mixed.csv --row 0 --approach agent --run
"""

import argparse
import csv
from pathlib import Path

ROOT = Path(__file__).parent.parent
SEP = "-" * 70


def _load_row(input_path: Path, row_index: int) -> dict:
    with open(input_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if row_index >= len(rows):
        raise SystemExit(f"Row {row_index} out of range (file has {len(rows)} rows)")
    return rows[row_index]


def _parse_row(row: dict):
    design_rule = row.get("comment_body", "").strip()
    file_path = row.get("file_path", "").strip()
    owner = row.get("owner", "").strip()
    repo = row.get("repo", "").strip()
    comment_id = row.get("comment_id", "").strip()
    topic_id_raw = row.get("topic_id", "")
    try:
        topic_id = int(topic_id_raw) if topic_id_raw else None
    except (ValueError, TypeError):
        topic_id = None
    return design_rule, file_path, owner, repo, comment_id, topic_id


def _print_header(row_index, owner, repo, file_path, topic_id, design_rule, project_context):
    print(f"=== Row {row_index} ===")
    print(f"owner/repo  : {owner}/{repo}")
    print(f"file_path   : {file_path}")
    print(f"topic_id    : {topic_id}")
    print(f"comment     : {design_rule[:120]!r}")
    print()
    print(f"=== project_context ({'PRESENT' if project_context else 'NONE'}) ===")
    if project_context:
        print(project_context[:800])
    print()


# ---------------------------------------------------------------------------
# Dry-run mode: print messages without calling API
# ---------------------------------------------------------------------------

def dry_run(approach_name, design_rule, file_path, topic_id, project_context):
    if approach_name == "prompt_only":
        from experiment.approaches.prompt_only import _build_messages
        messages = _build_messages(design_rule, file_path, topic_id, project_context)

    elif approach_name == "rag":
        from experiment.rag.retriever import retrieve
        from experiment import config
        docs = retrieve(design_rule, k=config.RAG_TOP_K)
        print(f"=== Retrieved {len(docs)} doc(s) from RAG ===")
        for i, doc in enumerate(docs, 1):
            print(f"\n[{i}]\n{doc[:400]}\n{SEP}")
        print()
        from experiment.approaches.rag import _build_messages
        messages = _build_messages(design_rule, file_path, docs, topic_id, project_context)

    else:
        print("Agent messages are built iteratively — use --run to trace the agent loop.")
        return

    print(f"=== Messages ({len(messages)} total) ===\n")
    for i, msg in enumerate(messages):
        role = msg["role"].upper()
        content = msg.get("content", "")
        print(f"--- [{i}] {role} ---")
        print(content)
        print()


# ---------------------------------------------------------------------------
# Run mode: actually call the model with verbose tracing
# ---------------------------------------------------------------------------

def run_verbose(approach_name, design_rule, file_path, topic_id, project_context, owner="", repo=""):

    if approach_name == "prompt_only":
        from experiment.approaches.prompt_only import PromptOnlyApproach
        approach = PromptOnlyApproach()
        result = approach.generate(design_rule, file_path, topic_id=topic_id, project_context=project_context)
        print("=== RESPONSE ===")
        print(result)

    elif approach_name == "rag":
        from experiment.rag.retriever import retrieve
        from experiment import config
        docs = retrieve(design_rule, k=config.RAG_TOP_K)
        print(f"=== Retrieved {len(docs)} doc(s) from RAG ===")
        for i, doc in enumerate(docs, 1):
            print(f"\n[{i}]\n{doc[:600]}\n{SEP}")
        print()
        from experiment.approaches.rag import RAGApproach
        approach = RAGApproach()
        result = approach.generate(design_rule, file_path, topic_id=topic_id, project_context=project_context)
        print("=== RESPONSE ===")
        print(result)

    elif approach_name == "agent":
        from experiment.approaches.agent import AgentApproach
        approach = AgentApproach()

        # Patch _call_tool to print each tool call and its result
        original_call_tool = approach._call_tool

        def verbose_call_tool(name, arguments):
            print(f"\n  >> TOOL CALL: {name}")
            for k, v in arguments.items():
                print(f"     {k}: {str(v)[:200]!r}")
            result = original_call_tool(name, arguments)
            preview = (result or "")[:500]
            suffix = "..." if len(result or "") > 500 else ""
            print(f"     RESULT ({len(result or '')} chars):\n{preview}{suffix}")
            return result

        approach._call_tool = verbose_call_tool

        # Patch client.complete to show each iteration header
        original_complete = approach._client.complete
        iteration_counter = [0]

        def verbose_complete(messages, tools=None, **kwargs):
            iteration_counter[0] += 1
            n = iteration_counter[0]
            print(f"\n{SEP}")
            print(f"=== Iteration {n}  ({len(messages)} messages in history) ===")
            response = original_complete(messages, tools=tools, **kwargs)
            content_preview = (response.content or "")[:300]
            tool_names = [tc.name for tc in response.tool_calls]
            print(f"  tool_calls : {tool_names}")
            if content_preview:
                print(f"  content    : {content_preview!r}")
            print(f"  tokens     : in={response.input_tokens} out={response.output_tokens} cached={response.cached_tokens}")
            return response

        approach._client.complete = verbose_complete

        result = approach.generate(
            design_rule, file_path,
            topic_id=topic_id, project_context=project_context,
            owner=owner, repo=repo,
        )
        print(f"\n{SEP}")
        print("=== FINAL OUTPUT ===")
        print(result)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--row", type=int, nargs="+", default=[0],
                        help="One or more 0-based row indices (e.g. --row 0 1 2)")
    parser.add_argument("--approach", choices=["prompt_only", "rag", "agent"], default="prompt_only")
    parser.add_argument("--run", action="store_true", help="Actually call the model (default: dry-run)")
    args = parser.parse_args()

    from experiment.github_context import fetch_project_context

    BIG_SEP = "=" * 70

    for row_index in args.row:
        if len(args.row) > 1:
            print(f"\n{BIG_SEP}")
            print(f"  ROW {row_index}")
            print(f"{BIG_SEP}\n")

        row = _load_row(args.input, row_index)
        design_rule, file_path, owner, repo, comment_id, topic_id = _parse_row(row)
        project_context = fetch_project_context(owner, repo, file_path, comment_id=comment_id, comment=design_rule)

        _print_header(row_index, owner, repo, file_path, topic_id, design_rule, project_context)

        if args.run:
            run_verbose(args.approach, design_rule, file_path, topic_id, project_context, owner=owner, repo=repo)
        else:
            dry_run(args.approach, design_rule, file_path, topic_id, project_context)


if __name__ == "__main__":
    main()
