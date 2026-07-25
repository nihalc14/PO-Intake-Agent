"""CLI entry point: runs both eval suites and writes eval_report.json."""
import json
from pathlib import Path

from eval import eval_header, eval_matching

REPORT_PATH = Path(__file__).resolve().parent.parent / "eval_report.json"


def main():
    matching_result = eval_matching.run()
    header_result = eval_header.run()

    print("=== Matching eval (threshold sweep) ===")
    print(f"Labelled lines: {matching_result['total_labelled_lines']}")
    print(f"{'Threshold':>10} {'False-Confident Rate':>22} {'Over-Escalation Rate':>22}")
    for r in matching_result["sweep"]:
        marker = "  <- primary gate" if r["threshold"] == matching_result["primary_threshold"] else ""
        print(f"{r['threshold']:>10} {r['false_confident_match_rate']:>22.2%} {r['over_escalation_rate']:>22.2%}{marker}")
    print(f"Primary gate PASS/FAIL: {'PASS' if matching_result['primary_gate_passed'] else 'FAIL'}")

    print("\n=== Header validation eval ===")
    for c in header_result["checks"]:
        print(f"[{'PASS' if c['passed'] else 'FAIL'}] {c['check']}")
    print(f"Seeded header-defect recall: {header_result['seeded_defect_recall']:.0%} "
          f"({'PASS' if header_result['recall_100_pct'] else 'FAIL'} - target 100%)")

    report = {"matching": matching_result, "header": header_result}
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(f"\nWrote {REPORT_PATH}")

    overall_pass = matching_result["primary_gate_passed"] and header_result["recall_100_pct"]
    return 0 if overall_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
