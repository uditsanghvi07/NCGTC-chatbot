#!/usr/bin/env python3
"""
Calibrate RETRIEVE_SCORE_THRESHOLD from measured score clusters.

Runs known-answerable NCGTC questions and genuinely off-topic questions against
the live knowledge base (apply_gate=False), logs best scores, and reports the gap.
Does NOT write config — print the recommended threshold for Checkpoint B review.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from ingestion.logging_config import setup_logging  # noqa: E402
from rag.retriever import retrieve  # noqa: E402

ANSWERABLE = [
    "What is NCGTC?",
    "What is the credit guarantee scheme?",
    "What is ECLGS?",
    "Who are member lending institutions?",
    "What is the guarantee coverage percentage?",
    "How does credit guarantee work for MSMEs?",
    "What schemes does NCGTC manage?",
    "What is CGTMSE?",
    "How can I contact NCGTC?",
    "What is the role of NCGTC as a trustee company?",
]

OFF_TOPIC = [
    "What is the capital of France?",
    "How do I bake chocolate chip cookies?",
    "Who won the FIFA World Cup in 2018?",
    "What is the weather in Tokyo tomorrow?",
    "Explain quantum entanglement briefly",
    "How do I train a dog to sit?",
    "What is the best smartphone camera in 2024?",
    "Write a poem about the ocean",
    "How many moons does Jupiter have?",
    "What is the recipe for pasta carbonara?",
]


def _best_score(query: str) -> dict:
    chunks = retrieve(query, apply_gate=False, score_threshold=0.0, include_uploaded=False)
    scores = [round(c.score, 4) for c in chunks]
    best = scores[0] if scores else 0.0
    top_title = chunks[0].title if chunks else ""
    top_url = chunks[0].url if chunks else ""
    return {
        "query": query,
        "best_score": best,
        "scores": scores,
        "top_title": top_title,
        "top_url": top_url,
    }


def main() -> int:
    logger = setup_logging(log_file=ROOT / "data" / "calibrate_threshold.log")
    answerable_results = []
    off_topic_results = []

    logger.info("=== Answerable NCGTC questions ===")
    for q in ANSWERABLE:
        row = _best_score(q)
        answerable_results.append(row)
        logger.info("ANSWERABLE best=%.4f q=%r title=%r", row["best_score"], q, row["top_title"])

    logger.info("=== Off-topic questions ===")
    for q in OFF_TOPIC:
        row = _best_score(q)
        off_topic_results.append(row)
        logger.info("OFF_TOPIC best=%.4f q=%r title=%r", row["best_score"], q, row["top_title"])

    ans_scores = [r["best_score"] for r in answerable_results]
    off_scores = [r["best_score"] for r in off_topic_results]
    ans_min = min(ans_scores) if ans_scores else 0.0
    ans_max = max(ans_scores) if ans_scores else 0.0
    off_min = min(off_scores) if off_scores else 0.0
    off_max = max(off_scores) if off_scores else 0.0

    # Threshold in the gap between off-topic max and answerable min when separable;
    # otherwise midpoint of the overlapping band, slightly above off_max.
    if off_max < ans_min:
        recommended = round((off_max + ans_min) / 2.0, 3)
        separable = True
    else:
        recommended = round(min(ans_min, off_max + 0.02), 3)
        separable = False

    report = {
        "answerable": answerable_results,
        "off_topic": off_topic_results,
        "clusters": {
            "answerable_min": ans_min,
            "answerable_max": ans_max,
            "off_topic_min": off_min,
            "off_topic_max": off_max,
            "gap": round(ans_min - off_max, 4),
            "separable": separable,
        },
        "recommended_threshold": recommended,
        "note": (
            "CHECKPOINT B — review these measured numbers before setting "
            "RETRIEVE_SCORE_THRESHOLD in config/.env"
        ),
    }
    out = ROOT / "data" / "threshold_calibration_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    logger.info("Calibration report written to %s recommended=%.3f", out, recommended)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
