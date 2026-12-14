"""
Static evaluation of generated ArchUnit tests — no LLM required.

Criterion 1  syntactic_validity (bool)
    Tool: javalang parser — 97.75 % concordance with manual evaluation (prior work).

Criterion 2  correct_archunit_usage (bool)
    Tool: javac + ArchUnit 1.3.0 JAR on classpath.
    Logic: compile the test; if javac errors mention com.tngtech.archunit by
    full package OR by simple class name in a "location:" line (e.g.
    "location: interface ClassesShouldConjunction") → false. Errors about the
    project's own classes (which do not exist in the classpath) are ignored —
    they are expected when testing against an unknown codebase.

Usage:
    python -m experiment.evaluate_static \\
        --input  results/prompt_only_codestral-latest_results.csv \\
        --output results/evaluated/

    python -m experiment.evaluate_static --input results/ --output results/evaluated/

    python -m experiment.evaluate_static --input results/evaluated/ --summary-only
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from pathlib import Path

ROOT = Path(__file__).parent.parent

SKIP_VALUES = {"NO_ARCHITECTURAL_TEST_POSSIBLE", "ERROR", ""}

STATIC_FIELDS = ["syntactic_validity", "correct_archunit_usage"]

# ── javac setup ───────────────────────────────────────────────────────────────

_LIB_DIR = Path(__file__).parent / "lib"
_CLASSPATH = os.pathsep.join(str(p) for p in _LIB_DIR.glob("*.jar")) if _LIB_DIR.exists() else ""
_JAVAC_21 = r"C:\Program Files\Eclipse Adoptium\jdk-21.0.12.101-hotspot\bin\javac.exe"
_JAVAC_CMD = _JAVAC_21 if os.path.exists(_JAVAC_21) else "javac"
_JAVAC_AVAILABLE = bool(_CLASSPATH) and (
    subprocess.run([_JAVAC_CMD, "-version"], capture_output=True).returncode == 0
)

_ARCHUNIT_PKG_RE = re.compile(r"com\.tngtech\.archunit", re.IGNORECASE)
# javac often prints only the simple class name in "location:" lines, e.g.
# "location: interface ClassesShouldConjunction" — without the full package.
# We load simple names from the JAR so we can detect those cases too.
_ARCHUNIT_LOCATION_RE = re.compile(r"location:\s+(?:class|interface|enum)\s+(\w+)")
# javac "cannot find symbol" reports the missing name in "symbol:" lines, e.g.
# "symbol: class JavaClasses" — catches ArchUnit classes used without import.
_ARCHUNIT_SYMBOL_RE = re.compile(r"symbol:\s+(?:class|interface|enum)\s+(\w+)")


def _load_archunit_class_names() -> frozenset[str]:
    archunit_jar = next(
        (p for p in _LIB_DIR.glob("archunit-*.jar") if p.exists()), None
    ) if _LIB_DIR.exists() else None
    if not archunit_jar:
        return frozenset()
    try:
        with zipfile.ZipFile(archunit_jar) as z:
            return frozenset(
                Path(name).stem
                for name in z.namelist()
                if name.endswith(".class")
                and "com/tngtech/archunit" in name
                and "$" not in name
            )
    except Exception:
        return frozenset()


_ARCHUNIT_CLASSES = _load_archunit_class_names()

_FENCE_RE = re.compile(r"^```(?:java)?\s*\n(.*?)\n```\s*$", re.DOTALL)


def _strip_fence(code: str) -> str:
    """Remove markdown ```java ... ``` wrapper if present, else return unchanged."""
    m = _FENCE_RE.match(code.strip())
    return m.group(1) if m else code


def _has_fence(code: str) -> bool:
    return bool(_FENCE_RE.match(code.strip()))


# ── Criterion 1: javalang syntax check ───────────────────────────────────────

def _check_syntax(code: str, timeout_sec: float = 5.0) -> tuple[bool, str | None]:
    import javalang

    def _parse():
        try:
            javalang.parse.parse(code)
            return True, None
        except javalang.parser.JavaSyntaxError as e:
            return False, str(e)
        except Exception as e:
            return False, repr(e)

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(_parse)
        try:
            return future.result(timeout=timeout_sec)
        except FuturesTimeout:
            return False, "javalang timeout"
        except Exception as e:
            return False, repr(e)


# ── Criterion 2: javac + ArchUnit API filter ──────────────────────────────────

def _check_archunit_api(code: str) -> tuple[bool, str | None]:
    """
    Returns (True, None) if the ArchUnit API usage is valid.
    Returns (False, error_msg) if javac finds errors in ArchUnit types/packages.
    Errors in non-ArchUnit symbols (project classes) are ignored.
    """
    if not _JAVAC_AVAILABLE:
        return True, "javac_not_available"

    class_match = re.search(r'\bpublic\s+class\s+(\w+)', code)
    class_name = class_match.group(1) if class_match else "ArchTest"
    tmp_dir = tempfile.mkdtemp()
    try:
        src_file = os.path.join(tmp_dir, f"{class_name}.java")
        with open(src_file, "w", encoding="utf-8") as f:
            f.write(code)
        result = subprocess.run(
            [_JAVAC_CMD, "-cp", _CLASSPATH, "-nowarn", src_file],
            capture_output=True, text=True, timeout=15,
        )
        if result.returncode == 0:
            return True, None
        stderr = result.stderr.replace(src_file, class_name + ".java").strip()
        # Check 1: error mentions full ArchUnit package (e.g. bad import path)
        if _ARCHUNIT_PKG_RE.search(stderr):
            return False, stderr
        # Check 2: error location mentions an ArchUnit class/interface by simple name
        # javac omits the package in location lines, e.g. "location: interface ClassesShouldConjunction"
        for match in _ARCHUNIT_LOCATION_RE.finditer(stderr):
            if match.group(1) in _ARCHUNIT_CLASSES:
                return False, stderr
        # Check 3: "cannot find symbol" where the missing symbol is an ArchUnit class
        # e.g. "symbol: class JavaClasses" when used without import
        for match in _ARCHUNIT_SYMBOL_RE.finditer(stderr):
            if match.group(1) in _ARCHUNIT_CLASSES:
                return False, stderr
        # All remaining errors are about project classes — ArchUnit API is valid
        return True, None
    except subprocess.TimeoutExpired:
        return False, "javac timeout"
    finally:
        import shutil
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ── Per-file evaluation ───────────────────────────────────────────────────────

def evaluate_file(
    input_path: Path,
    output_path: Path,
    use_stubs: bool = False,
    recheck_api_false: bool = False,
    recheck_fenced: bool = False,
) -> None:
    with open(input_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        original_fields = list(reader.fieldnames or [])
        rows = list(reader)

    all_fields = original_fields + [c for c in STATIC_FIELDS if c not in original_fields]

    # Checkpoint: load already-evaluated rows by URL
    cached: dict[str, dict] = {}
    if output_path.exists():
        with open(output_path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                url = row.get("comment_url", "").strip()
                if url and all(row.get(c, "") != "" for c in STATIC_FIELDS):
                    if recheck_api_false:
                        # Re-run rows where syntax=true but api=false
                        is_api_false_candidate = (
                            row.get("syntactic_validity") == "true"
                            and row.get("correct_archunit_usage") == "false"
                        )
                        if not is_api_false_candidate:
                            cached[url] = row
                    elif recheck_fenced:
                        # Re-run rows where syntax=false AND the test has a ```java fence
                        is_fenced_candidate = (
                            row.get("syntactic_validity") == "false"
                            and _has_fence(row.get("generated_test", ""))
                        )
                        if not is_fenced_candidate:
                            cached[url] = row
                    else:
                        cached[url] = row

    to_eval = [
        r for r in rows
        if r.get("generated_test", "").strip() not in SKIP_VALUES
        and r.get("comment_url", "").strip() not in cached
    ]
    n_skip = sum(1 for r in rows if r.get("generated_test", "").strip() in SKIP_VALUES)

    print(f"\n{input_path.name}")
    print(f"  total={len(rows)}  skip={n_skip}  cached={len(cached)}  to_eval={len(to_eval)}")

    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Write header + all non-pending rows immediately so the file exists from the start.
    # Pending rows (to_eval) are appended one by one as they are evaluated.
    pending_urls = {r.get("comment_url", "").strip() for r in to_eval}
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=all_fields, extrasaction="ignore", restval="")
        writer.writeheader()
        for row in rows:
            url = row.get("comment_url", "").strip()
            code = row.get("generated_test", "").strip()
            if url in pending_urls:
                continue  # written later as evaluated
            if url in cached:
                writer.writerow(cached[url])
            else:
                writer.writerow(row)  # SKIP rows

    # Evaluate and append each new row immediately (checkpoint-safe)
    with open(output_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=all_fields, extrasaction="ignore", restval="")
        for i, row in enumerate(to_eval, 1):
            code = row.get("generated_test", "").strip()

            # Strip markdown fence if present (--recheck-fenced or always as a safety measure)
            stripped = _strip_fence(code)
            if stripped != code:
                code = stripped
                row = dict(row)
                row["generated_test"] = code  # store clean code in output

            syntax_ok, syntax_err = _check_syntax(code)
            if syntax_ok:
                if use_stubs:
                    from experiment.check_archunit_stubs import check_archunit_api_stubs
                    api_ok, api_err = check_archunit_api_stubs(code)
                else:
                    api_ok, api_err = _check_archunit_api(code)
            else:
                api_ok, api_err = False, "skipped (syntax invalid)"

            out = dict(row)
            out["syntactic_validity"] = str(syntax_ok).lower()
            out["correct_archunit_usage"] = str(api_ok).lower()
            writer.writerow(out)
            f.flush()

            tag = f"syn={'ok' if syntax_ok else 'FAIL'}  api={'ok' if api_ok else 'FAIL'}"
            preview = row.get("comment_body", "")[:60]
            print(f"  [{i:>3}/{len(to_eval)}] {tag}  {preview!r}")
            if not syntax_ok and syntax_err:
                print(f"          syntax: {syntax_err[:120]}")
            if not api_ok and api_err and "skipped" not in api_err:
                print(f"          api   : {api_err[:120]}")

    print(f"  → {output_path}")


# ── Summary ───────────────────────────────────────────────────────────────────

def _print_summary(path: Path) -> None:
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    total = len(rows)
    generated = [r for r in rows if r.get("generated_test", "").strip() not in SKIP_VALUES]
    no_test = total - len(generated)

    def pct(n, d):
        return f"{n / d * 100:.1f}%" if d else "N/A"

    syntax_ok = sum(1 for r in generated if r.get("syntactic_validity", "") == "true")
    api_ok = sum(1 for r in generated if r.get("correct_archunit_usage", "") == "true")

    approach = generated[0].get("approach", path.stem) if generated else path.stem
    model = generated[0].get("model", "?") if generated else "?"

    sep = "=" * 54
    print(sep)
    print(f"  {approach}  [{model}]")
    print(sep)
    print(f"  Total rows               : {total}")
    print(f"  NO_ARCHITECTURAL_TEST    : {no_test}  ({pct(no_test, total)})")
    print(f"  Tests generated          : {len(generated)}  ({pct(len(generated), total)})")
    print()
    print(f"  Syntactic validity       : {syntax_ok}/{len(generated)}  ({pct(syntax_ok, len(generated))})")
    print(f"  Correct ArchUnit usage   : {api_ok}/{len(generated)}  ({pct(api_ok, len(generated))})")
    print()


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Static (javalang + javac) evaluation of generated ArchUnit tests"
    )
    parser.add_argument("--input", type=Path, required=True,
                        help="*_results.csv file or directory of such files")
    parser.add_argument("--output", type=Path, required=True,
                        help="Output CSV file or directory")
    parser.add_argument("--summary-only", action="store_true",
                        help="Skip evaluation; print summary from already-evaluated files")
    parser.add_argument("--use-stubs", action="store_true",
                        help="Use stub-based ArchUnit checker (resolves project classes before evaluating)")
    parser.add_argument("--recheck-api-false", action="store_true",
                        help="Re-run only rows where syntactic_validity=true but correct_archunit_usage=false. "
                             "With --use-stubs and a dir input, reads *_stubs_eval.csv and overwrites them.")
    parser.add_argument("--recheck-fenced", action="store_true",
                        help="Re-run only rows where syntactic_validity=false AND the test contains a ```java "
                             "fence. Strips the fence before evaluation and stores the cleaned code. "
                             "With --use-stubs and a dir input, reads *_stubs_eval.csv and overwrites them.")
    args = parser.parse_args()

    if args.input.is_dir():
        if args.summary_only:
            glob_suffix = "*_stubs_eval.csv" if args.use_stubs else "*_static_eval.csv"
            inputs = sorted(args.input.glob(glob_suffix))
            if not inputs:
                sys.exit(f"No {glob_suffix} found in {args.input}")
            for input_path in inputs:
                _print_summary(input_path)
            return

        if args.recheck_api_false and args.use_stubs:
            inputs = sorted(args.input.glob("*_stubs_eval.csv"))
            if not inputs:
                sys.exit(f"No *_stubs_eval.csv found in {args.input}")
            for input_path in inputs:
                evaluate_file(input_path, input_path,
                              use_stubs=True, recheck_api_false=True)
                _print_summary(input_path)
        elif args.recheck_fenced and args.use_stubs:
            inputs = sorted(args.input.glob("*_stubs_eval.csv"))
            if not inputs:
                sys.exit(f"No *_stubs_eval.csv found in {args.input}")
            for input_path in inputs:
                evaluate_file(input_path, input_path,
                              use_stubs=True, recheck_fenced=True)
                _print_summary(input_path)
        else:
            inputs = sorted(args.input.glob("*_results.csv"))
            if not inputs:
                sys.exit(f"No *_results.csv found in {args.input}")
            suffix = "_stubs_eval.csv" if args.use_stubs else "_static_eval.csv"
            for input_path in inputs:
                stem = input_path.stem.replace("_results", "")
                output_path = args.output / f"{stem}{suffix}"
                if args.summary_only:
                    if output_path.exists():
                        _print_summary(output_path)
                    else:
                        print(f"Not found: {output_path}")
                else:
                    evaluate_file(input_path, output_path, use_stubs=args.use_stubs)
                    _print_summary(output_path)
    else:
        suffix = "_stubs_eval.csv" if args.use_stubs else "_static_eval.csv"
        if args.output.suffix == ".csv":
            output_path = args.output
        else:
            stem = args.input.stem.replace("_results", "")
            output_path = args.output / f"{stem}{suffix}"

        if args.summary_only:
            _print_summary(output_path if output_path.exists() else args.input)
        else:
            evaluate_file(args.input, output_path,
                          use_stubs=args.use_stubs,
                          recheck_api_false=args.recheck_api_false,
                          recheck_fenced=args.recheck_fenced)
            _print_summary(output_path)


if __name__ == "__main__":
    main()
