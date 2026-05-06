"""
CitiCompli — RAGAS Evaluation Pipeline

Runs the 4 core RAGAS metrics against a golden Q&A dataset.
This script runs:
    - In CI/CD (GitHub Actions): on every PR + weekly schedule
    - Locally: `uv run python scripts/run_eval.py`

Target metrics (ADR-003):
    context_precision  > 0.80
    context_recall     > 0.78
    faithfulness       > 0.85
    answer_relevance   > 0.82

CI gate: if ANY metric drops > 0.05 below target, exit code 1 → PR blocked.

Usage:
    uv run python scripts/run_eval.py
    uv run python scripts/run_eval.py --save-report eval_results/2026-05-01.json
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import structlog

log = structlog.get_logger(__name__)

# ─── Targets from ADR-003 ─────────────────────────────────────────────────────
METRIC_TARGETS = {
    "context_precision": 0.80,
    "context_recall":    0.78,
    "faithfulness":      0.85,
    "answer_relevance":  0.82,
}
GATE_TOLERANCE = 0.05  # allow 5% drop before blocking


# ─── Golden eval dataset (50 regulatory Q&A pairs) ───────────────────────────
# In production this lives in S3 and is pulled at eval time.
# For local dev, a sample of 5 is included here.
EVAL_DATASET = [
    {
        "question": "What are the capital adequacy requirements for Tier 1 capital under Basel III?",
        "ground_truth": "Under Basel III, banks must maintain a minimum Tier 1 capital ratio of 6% of risk-weighted assets, with a Common Equity Tier 1 (CET1) ratio of at least 4.5%.",
    },
    {
        "question": "What is the liquidity coverage ratio requirement and what does it measure?",
        "ground_truth": "The Liquidity Coverage Ratio (LCR) requires banks to hold sufficient high-quality liquid assets (HQLA) to cover 100% of net cash outflows over a 30-day stress period.",
    },
    {
        "question": "What reporting obligations does CCAR §165(d) impose on large bank holding companies?",
        "ground_truth": "CCAR §165(d) requires large bank holding companies with $100B+ in assets to submit annual capital plans to the Federal Reserve, including stress test results under baseline and severely adverse scenarios.",
    },
    {
        "question": "How does the Net Stable Funding Ratio differ from the Liquidity Coverage Ratio?",
        "ground_truth": "The NSFR measures longer-term structural liquidity over a 1-year horizon, requiring stable funding to exceed required stable funding. The LCR focuses on short-term 30-day stress resilience.",
    },
    {
        "question": "What are the disclosure requirements under Pillar 3 of Basel III?",
        "ground_truth": "Pillar 3 requires banks to publicly disclose their risk exposures, capital adequacy, and risk management practices to promote market discipline, including quantitative and qualitative information on credit, market, and operational risks.",
    },
]


def run_ragas_eval(questions: list[str], ground_truths: list[str]) -> dict[str, float]:
    """
    Run RAGAS evaluation using the CitiCompli v1 RAG pipeline.

    In production: uses the full HybridSearch + LLM pipeline.
    For local dev without live services: returns mock scores.
    """
    try:
        from ragas import evaluate
        from ragas.metrics import (
            answer_relevancy,
            context_precision,
            context_recall,
            faithfulness,
        )
        from datasets import Dataset
        from citicompli.retrieval.hybrid_search import HybridSearch
        from citicompli.config import settings
        from openai import OpenAI

        search = HybridSearch()
        llm = OpenAI(api_key=settings.openai_api_key)

        eval_rows = []
        for question, ground_truth in zip(questions, ground_truths):
            chunks = search.search(question, final_top_k=5)
            contexts = [c.chunk_text for c in chunks]

            # Generate answer
            context_str = "\n\n".join(contexts)
            resp = llm.chat.completions.create(
                model=settings.openai_model_classification,
                messages=[
                    {"role": "system", "content": "Answer from the provided context only. If not found, say NOT FOUND IN DOCUMENT."},
                    {"role": "user", "content": f"Context:\n{context_str}\n\nQuestion: {question}"},
                ],
                temperature=0.0,
                max_tokens=512,
            )
            answer = resp.choices[0].message.content or "NOT FOUND IN DOCUMENT"
            eval_rows.append({
                "question": question,
                "answer": answer,
                "contexts": contexts,
                "ground_truth": ground_truth,
            })

        dataset = Dataset.from_list(eval_rows)
        result = evaluate(
            dataset,
            metrics=[context_precision, context_recall, faithfulness, answer_relevancy],
        )
        return {
            "context_precision": float(result["context_precision"]),
            "context_recall":    float(result["context_recall"]),
            "faithfulness":      float(result["faithfulness"]),
            "answer_relevance":  float(result["answer_relevancy"]),
        }

    except ImportError:
        log.warning("ragas_not_installed_returning_mock_scores")
        # Return mock baseline scores for local dev without full stack
        return {
            "context_precision": 0.0,
            "context_recall":    0.0,
            "faithfulness":      0.0,
            "answer_relevance":  0.0,
            "note": "MOCK — install ragas and connect to live services for real scores",
        }


def check_gates(scores: dict[str, float]) -> tuple[bool, list[str]]:
    """Returns (passed, list_of_failures)."""
    failures = []
    for metric, target in METRIC_TARGETS.items():
        score = scores.get(metric, 0.0)
        gate = target - GATE_TOLERANCE
        if score < gate:
            failures.append(f"{metric}: {score:.3f} < gate {gate:.3f} (target {target:.3f})")
    return len(failures) == 0, failures


def main() -> None:
    parser = argparse.ArgumentParser(description="CitiCompli RAGAS evaluation")
    parser.add_argument("--save-report", type=str, help="Save JSON report to path")
    args = parser.parse_args()

    questions   = [item["question"]    for item in EVAL_DATASET]
    ground_truth = [item["ground_truth"] for item in EVAL_DATASET]

    log.info("ragas_eval_started", dataset_size=len(questions))
    scores = run_ragas_eval(questions, ground_truth)

    log.info("ragas_eval_complete", scores=scores)
    print("\n── RAGAS Evaluation Results ──────────────────────────────────")
    for metric, target in METRIC_TARGETS.items():
        score = scores.get(metric, 0.0)
        status = "PASS" if score >= (target - GATE_TOLERANCE) else "FAIL"
        print(f"  {metric:<25} {score:.3f}  (target {target:.3f})  [{status}]")
    print()

    passed, failures = check_gates(scores)

    report = {
        "date":    str(date.today()),
        "scores":  scores,
        "targets": METRIC_TARGETS,
        "passed":  passed,
        "failures": failures,
    }

    if args.save_report:
        path = Path(args.save_report)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2))
        log.info("report_saved", path=str(path))

    if not passed:
        print("── GATE FAILURES (PR will be blocked) ───────────────────────")
        for f in failures:
            print(f"  FAIL: {f}")
        print()
        sys.exit(1)
    else:
        print("── All gates passed ✓ ────────────────────────────────────────")
        sys.exit(0)


if __name__ == "__main__":
    main()
