"""
Evaluates precision of the design rule classifier against manually annotated ground truth.

Context:
    The sample (amostra_anotada.csv) consists of comments that v1 already predicted as
    DESIGN_RULE. Human annotators then confirmed (Sim) or rejected (Nao) each one.
    Therefore:
        - All 270 rows are v1 positives (predicted DESIGN_RULE).
        - "Sim" = true positive for v1.
        - "Nao" = false positive for v1.
        - Precision_v1 = Sim / total = 226/270 ~ 83.70% (paper reports 83.33%).

    For v2, we run the new classifier on the same 270 comments and compute:
        - Precision_v2 = (v2=DR AND human=Sim) / (v2=DR) within the 270 sample.

Usage:
    python evaluate_classification.py [-v]
"""

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent

GROUND_TRUTH_PATH = ROOT / "sampling" / "amostra_anotada.csv"
V1_PATH = ROOT / "dataset_collection" / "sample_classified_comments.csv"
V2_PATH = ROOT / "dataset_collection" / "sample_classified_comments_v2.csv"


def load_ground_truth(path: Path) -> dict[str, str]:
    """Returns {url: 'DESIGN_RULE' | 'NOT_DESIGN_RULE'} from human annotations.
    Only rows with explicit Sim/Nao labels are included.
    """
    labels = {}
    with open(path, encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader)
        for row in reader:
            if len(row) < 3:
                continue
            url = row[0].strip()
            raw = row[2].strip()
            if raw == "Sim":
                labels[url] = "DESIGN_RULE"
            elif raw.startswith("N"):  # Nao / Não / Nao
                labels[url] = "NOT_DESIGN_RULE"
    return labels


def load_v2_predictions(path: Path) -> dict[str, str]:
    """Returns {url: 'DESIGN_RULE' | 'NOT_DESIGN_RULE'} from v2 LLM output."""
    preds = {}
    with open(path, encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader)
        for row in reader:
            if len(row) < 5:
                continue
            url = row[0].strip()
            pred = row[4].strip()
            if pred in ("DESIGN_RULE", "NOT_DESIGN_RULE"):
                preds[url] = pred
    return preds


def sep(char="=", n=52):
    return char * n


def main():
    verbose = "-v" in sys.argv or "--verbose" in sys.argv

    # --- Ground truth ---
    gt = load_ground_truth(GROUND_TRUTH_PATH)
    total_sample = len(gt)
    gt_sim  = sum(1 for v in gt.values() if v == "DESIGN_RULE")      # human says DR
    gt_nao  = sum(1 for v in gt.values() if v == "NOT_DESIGN_RULE")  # human says NOT DR

    print(sep())
    print("  Ground truth (human annotations on v1 positives)")
    print(sep())
    print(f"  Total annotated comments : {total_sample}")
    print(f"  Sim (true DR)            : {gt_sim}  ({gt_sim/total_sample*100:.1f}%)")
    print(f"  Nao (false positives)    : {gt_nao}  ({gt_nao/total_sample*100:.1f}%)")
    print()
    print("  NOTE: ALL comments here were predicted DESIGN_RULE by v1.")
    print(f"  Precision_v1 = {gt_sim}/{total_sample} = {gt_sim/total_sample*100:.2f}%")
    print(f"  (Paper reports 83.33% -- small difference may be due to tie-breaking)")

    # --- V2 predictions ---
    preds_v2 = load_v2_predictions(V2_PATH)
    common_urls = set(gt) & set(preds_v2)

    # Within the 270 sample, classify v2 results:
    tp = 0  # v2=DR,  human=DR   (v2 keeps a true positive)
    fp = 0  # v2=DR,  human=NOT  (v2 keeps a false positive from v1)
    fn = 0  # v2=NOT, human=DR   (v2 incorrectly rejects a true DR)
    tn = 0  # v2=NOT, human=NOT  (v2 correctly rejects a v1 false positive)

    for url in common_urls:
        human = gt[url]
        pred  = preds_v2[url]
        if   pred == "DESIGN_RULE"     and human == "DESIGN_RULE":     tp += 1
        elif pred == "DESIGN_RULE"     and human == "NOT_DESIGN_RULE": fp += 1
        elif pred == "NOT_DESIGN_RULE" and human == "DESIGN_RULE":     fn += 1
        elif pred == "NOT_DESIGN_RULE" and human == "NOT_DESIGN_RULE": tn += 1

    v2_positives = tp + fp  # how many v2 says DR in this sample
    precision_v2 = tp / v2_positives if v2_positives > 0 else 0

    # How effectively did v2 correct v1's false positives?
    fp_caught    = tn                          # v1 FPs that v2 correctly rejected
    fp_missed    = fp                          # v1 FPs that v2 still says DR
    tp_kept      = tp                          # v1 TPs correctly kept by v2
    tp_lost      = fn                          # v1 TPs incorrectly flipped by v2

    print()
    print(sep())
    print("  Classifier v2 -- evaluated on the 270-comment sample")
    print(sep())
    print(f"  Evaluated rows   : {len(common_urls)}")
    print(f"  v2 says DR       : {v2_positives}  ({v2_positives/total_sample*100:.1f}% of sample)")
    print(f"  v2 says NOT      : {fn + tn}  ({(fn+tn)/total_sample*100:.1f}% of sample)")
    print()
    print(f"  TP  (v2=DR,  human=DR)  : {tp}  -- correctly kept")
    print(f"  FP  (v2=DR,  human=NOT) : {fp}  -- v1 FP still in v2")
    print(f"  FN  (v2=NOT, human=DR)  : {fn}  -- true DR rejected by v2")
    print(f"  TN  (v2=NOT, human=NOT) : {tn}  -- v1 FP correctly removed by v2")
    print()
    print(f"  Precision_v2 = {tp}/{v2_positives} = {precision_v2*100:.2f}%")

    print()
    print(sep())
    print("  Comparison: v1 vs v2 precision (within sample)")
    print(sep())
    precision_v1 = gt_sim / total_sample
    delta = precision_v2 - precision_v1
    sign  = "+" if delta >= 0 else ""
    print(f"  Precision v1 : {precision_v1*100:.2f}%  ({gt_sim}/{total_sample})")
    print(f"  Precision v2 : {precision_v2*100:.2f}%  ({tp}/{v2_positives})")
    print(f"  Delta        : {sign}{delta*100:.2f} pp")

    print()
    print(sep())
    print("  Correction analysis: what did v2 do to v1's sample?")
    print(sep())
    fp_correction_rate = fp_caught / gt_nao if gt_nao > 0 else 0
    tp_retention_rate  = tp_kept  / gt_sim  if gt_sim  > 0 else 0
    print(f"  v1 false positives (Nao) : {gt_nao}")
    print(f"  -> v2 correctly rejected : {fp_caught}  ({fp_correction_rate*100:.1f}% of v1 FPs caught)")
    print(f"  -> v2 still predicts DR  : {fp_missed}  ({(1-fp_correction_rate)*100:.1f}% of v1 FPs not caught)")
    print()
    print(f"  v1 true positives (Sim)  : {gt_sim}")
    print(f"  -> v2 correctly kept     : {tp_kept}  ({tp_retention_rate*100:.1f}% of v1 TPs retained)")
    print(f"  -> v2 incorrectly flipped: {tp_lost}  ({(1-tp_retention_rate)*100:.1f}% of v1 TPs lost)")

    if verbose:
        # Collect all changed cases
        improved = []  # v1 FP caught by v2
        regressed = []  # v1 TP lost by v2

        with open(GROUND_TRUTH_PATH, encoding="utf-8") as f:
            gt_rows = {r[0].strip(): r for r in csv.reader(f) if len(r) >= 3}

        for url in common_urls:
            human = gt[url]
            pred  = preds_v2[url]
            if pred == "NOT_DESIGN_RULE" and human == "NOT_DESIGN_RULE":
                improved.append((url, gt_rows.get(url, [])))
            elif pred == "NOT_DESIGN_RULE" and human == "DESIGN_RULE":
                regressed.append((url, gt_rows.get(url, [])))

        if improved:
            print()
            print(sep("-"))
            print(f"  [Improvements] v1 FPs correctly rejected by v2 ({len(improved)} cases)")
            print(sep("-"))
            for url, row in improved:
                body = row[1][:150].replace("\n", " ") if len(row) > 1 else ""
                print(f"  {url}")
                print(f"  COMMENT: {body}...")
                print()

        if regressed:
            print()
            print(sep("-"))
            print(f"  [Regressions] v1 TPs incorrectly rejected by v2 ({len(regressed)} cases)")
            print(sep("-"))
            for url, row in regressed:
                body = row[1][:150].replace("\n", " ") if len(row) > 1 else ""
                print(f"  {url}")
                print(f"  COMMENT: {body}...")
                print()


if __name__ == "__main__":
    main()
