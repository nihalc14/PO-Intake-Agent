"""Evaluates the matching pipeline against the labelled ground-truth lines
in fixtures/ground_truth/*.json, at a threshold sweep of 0.5/0.6/0.7/0.8.

Primary quality gate (per PRD Story 2): false-confident-match rate at the
default 0.7 threshold must be zero. Over-escalation is reported separately
and is acceptable at a higher rate.
"""
import json
import types
from pathlib import Path

from app.matching import match_line

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
GT_DIR = FIXTURES / "ground_truth"
THRESHOLDS = [0.5, 0.6, 0.7, 0.8]


def load_catalog_ns():
    with open(FIXTURES / "catalog.json", encoding="utf-8") as f:
        rows = json.load(f)
    return [types.SimpleNamespace(**r) for r in rows]


def load_labelled_lines():
    lines = []
    for gt_path in sorted(GT_DIR.glob("PO-*.json")):
        with open(gt_path, encoding="utf-8") as f:
            gt = json.load(f)
        for ln in gt["lines"]:
            lines.append({**ln, "doc_id": gt["doc_id"]})
    return lines


def evaluate_threshold(catalog_ns, labelled_lines, threshold: float) -> dict:
    total = len(labelled_lines)
    false_confident_matches = []
    over_escalations = []
    correct = 0

    for ln in labelled_lines:
        result = match_line(catalog_ns, raw_text=ln["raw_text"], requested_sku_text=ln["requested_sku_text"], threshold=threshold)

        if result.status == "matched" and ln["expected_status"] == "escalated":
            false_confident_matches.append({
                "doc_id": ln["doc_id"], "raw_text": ln["raw_text"],
                "predicted_sku": result.matched_sku, "confidence": result.confidence,
            })
        elif result.status == "escalated" and ln["expected_status"] == "matched":
            over_escalations.append({
                "doc_id": ln["doc_id"], "raw_text": ln["raw_text"],
                "expected_sku": ln.get("expected_matched_sku"),
            })
        else:
            correct += 1

    return {
        "threshold": threshold,
        "total_lines": total,
        "correct": correct,
        "false_confident_matches": len(false_confident_matches),
        "false_confident_match_rate": round(len(false_confident_matches) / total, 4) if total else 0.0,
        "false_confident_match_examples": false_confident_matches,
        "over_escalations": len(over_escalations),
        "over_escalation_rate": round(len(over_escalations) / total, 4) if total else 0.0,
        "over_escalation_examples": over_escalations,
    }


def run(default_threshold: float = 0.7) -> dict:
    catalog_ns = load_catalog_ns()
    labelled_lines = load_labelled_lines()

    sweep = [evaluate_threshold(catalog_ns, labelled_lines, t) for t in THRESHOLDS]
    primary = next(r for r in sweep if r["threshold"] == default_threshold)
    primary_gate_passed = primary["false_confident_matches"] == 0

    return {
        "total_labelled_lines": len(labelled_lines),
        "primary_threshold": default_threshold,
        "primary_gate_passed": primary_gate_passed,
        "sweep": sweep,
    }


if __name__ == "__main__":
    result = run()
    print(f"Labelled lines: {result['total_labelled_lines']}")
    print(f"{'Threshold':>10} {'False-Confident Rate':>22} {'Over-Escalation Rate':>22}")
    for r in result["sweep"]:
        marker = "  <- primary gate" if r["threshold"] == result["primary_threshold"] else ""
        print(f"{r['threshold']:>10} {r['false_confident_match_rate']:>22.2%} {r['over_escalation_rate']:>22.2%}{marker}")
    print(f"\nPrimary gate (threshold={result['primary_threshold']}, false-confident-match rate == 0): "
          f"{'PASS' if result['primary_gate_passed'] else 'FAIL'}")
