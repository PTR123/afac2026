"""Patch missing questions into an answer CSV.

When run.py skips a question (e.g. 3x read-timeout on a thinking call), the
output CSV is missing that row entirely, which breaks the 100-row submission
format. This script:

1. Loads all 100 questions from the questions JSON.
2. Reads the existing CSV and finds which qids are missing.
3. For each missing qid, re-solves it:
   - First try with thinking ON + a longer timeout (REQUEST_TIMEOUT env).
   - On failure, fall back to thinking OFF (fast, reliable).
4. Merges patched results with the existing CSV, sorts by qid, and writes a
   clean 100-row CSV + evidence JSON (summary row recomputed last).

Usage:
    PYTHONPATH=. THINKING_ENABLED=true REQUEST_TIMEOUT=240 \\
        python3 script/patch_missing.py \\
        --questions data/questions_real_fixed.json \\
        --chunks processed_data/chunks_enhanced.json \\
        --input-csv answer_aggressive.csv \\
        --output-csv answer_aggressive_fixed.csv \\
        --output-evidence evidence_aggressive_fixed.json \\
        --top-k 5

Compliance: only the Qwen model is used for solving; retrieval is pure
keyword (jieba). No embeddings, no third-party models.
"""

import argparse
import csv
import json
from typing import Dict, List, Optional

from loguru import logger

from agent.solver import AnswerResult, Solver, get_solver
from agent.retriever import get_retriever
from script.export_csv import export_results


def load_existing_csv(csv_path: str) -> Dict[str, AnswerResult]:
    """
    Parse an existing answer CSV into {qid: AnswerResult}.

    Skips the trailing 'summary' row. Evidence is empty (CSV does not store
    chunk text), but token counts are preserved exactly.

    Args:
        csv_path: Path to the answer CSV

    Returns:
        Dict mapping qid -> AnswerResult
    """
    results: Dict[str, AnswerResult] = {}
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            qid = row.get("qid", "")
            if qid == "summary" or not qid:
                continue
            results[qid] = AnswerResult(
                qid=qid,
                answer=row.get("answer", "A"),
                prompt_tokens=int(row.get("prompt_tokens", 0) or 0),
                completion_tokens=int(row.get("completion_tokens", 0) or 0),
                total_tokens=int(row.get("total_tokens", 0) or 0),
                evidence_chunks=[],
                reasoning="existing-csv-row",
            )
    logger.info(f"Loaded {len(results)} existing answers from {csv_path}")
    return results


def solve_one(
    solver: Solver, raw_question: Dict, thinking_on: bool
) -> Optional[AnswerResult]:
    """
    Solve a single question, forcing thinking mode on or off.

    Toggles the client's thinking flag directly (the client reads it per call).
    Returns None only if solving still fails after the fallback.

    Args:
        solver: Solver instance
        raw_question: Raw question dict
        thinking_on: Force thinking ON (True) or OFF (False)

    Returns:
        AnswerResult, or None if it failed
    """
    solver.llm.thinking = thinking_on
    try:
        return solver.solve(raw_question)
    except Exception as e:
        logger.error(f"Failed {raw_question.get('qid')} (thinking={thinking_on}): {e}")
        return None


def main() -> None:
    """Entry point for the patch script."""
    parser = argparse.ArgumentParser(description="Patch missing questions")
    parser.add_argument("--questions", required=True, help="Questions JSON")
    parser.add_argument("--chunks", required=True, help="Chunks JSON")
    parser.add_argument("--input-csv", required=True, help="Existing answer CSV")
    parser.add_argument("--output-csv", required=True, help="Patched answer CSV")
    parser.add_argument(
        "--output-evidence", default="evidence_patched.json", help="Patched evidence JSON"
    )
    parser.add_argument("--top-k", type=int, default=5, help="Top-K chunks")
    args = parser.parse_args()

    from dotenv import load_dotenv
    load_dotenv()

    # Load questions + chunks
    with open(args.questions, "r", encoding="utf-8") as f:
        questions: List[Dict] = json.load(f)
    all_qids = {q["qid"] for q in questions}
    logger.info(f"Loaded {len(all_qids)} questions from {args.questions}")

    # Parse existing CSV
    existing = load_existing_csv(args.input_csv)
    missing_qids = sorted(all_qids - set(existing.keys()))
    logger.warning(f"Missing {len(missing_qids)} qids: {missing_qids}")

    if not missing_qids:
        logger.success("No missing qids — nothing to patch.")
        return

    # Init retriever + solver
    retriever = get_retriever(top_k=args.top_k)
    retriever.load_chunks(args.chunks)
    solver = get_solver()

    qid_to_question: Dict[str, Dict] = {q["qid"]: q for q in questions}

    # Solve each missing qid: thinking ON first, fall back to thinking OFF
    patched: Dict[str, AnswerResult] = {}
    for qid in missing_qids:
        raw = qid_to_question[qid]
        logger.info(f"Patching {qid} with thinking ON (240s timeout)...")
        result = solve_one(solver, raw, thinking_on=True)
        if result is None:
            logger.warning(f"{qid} failed with thinking ON, falling back to OFF")
            result = solve_one(solver, raw, thinking_on=False)
        if result is None:
            # Last-resort default so the row exists (never leave it out)
            logger.error(f"{qid} failed entirely, defaulting answer to A")
            result = AnswerResult(
                qid=qid, answer="A",
                prompt_tokens=0, completion_tokens=0, total_tokens=0,
                evidence_chunks=[], reasoning="fallback-default",
            )
        patched[qid] = result
        logger.success(f"Patched {qid}: answer={result.answer}, tokens={result.total_tokens}")

    # Merge existing + patched, sort by qid, export
    merged: Dict[str, AnswerResult] = {**existing, **patched}
    ordered = [merged[qid] for qid in sorted(merged.keys())]

    if len(ordered) != len(all_qids):
        logger.error(
            f"Row count mismatch after patch: {len(ordered)} vs {len(all_qids)}"
        )

    export_results(ordered, args.output_csv, args.output_evidence)

    total_tokens = sum(r.total_tokens for r in ordered)
    logger.success(
        f"Patched CSV written: {len(ordered)} rows, total_tokens={total_tokens}"
    )


if __name__ == "__main__":
    main()
