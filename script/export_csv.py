"""Export Answer Results to CSV and Evidence JSON"""

import csv
import json
from typing import Dict, List
from loguru import logger

from agent.solver import AnswerResult


def export_csv(
    results: List[AnswerResult],
    output_path: str = "answer.csv"
) -> None:
    """
    Export answer results to CSV.

    Args:
        results: List of AnswerResult
        output_path: Output CSV file path
    """
    try:
        with open(output_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)

            # Header
            writer.writerow([
                "qid",
                "answer",
                "prompt_tokens",
                "completion_tokens",
                "total_tokens"
            ])

            # Rows (each question)
            for result in results:
                writer.writerow([
                    result.qid,
                    result.answer,
                    result.prompt_tokens,
                    result.completion_tokens,
                    result.total_tokens
                ])

            # Summary row LAST (standard competition convention)
            total_prompt = sum(r.prompt_tokens for r in results)
            total_completion = sum(r.completion_tokens for r in results)
            total_tokens = sum(r.total_tokens for r in results)
            writer.writerow([
                "summary",
                "",
                total_prompt,
                total_completion,
                total_tokens
            ])

        logger.success(f"Exported {len(results)} answers to {output_path}")
        logger.success(f"Summary: prompt={total_prompt}, completion={total_completion}, total={total_tokens}")

    except Exception as e:
        logger.error(f"Failed to export CSV: {e}")
        raise ValueError(f"Export failed: {e}")


def export_evidence(
    results: List[AnswerResult],
    output_path: str = "evidence.json"
) -> None:
    """
    Export evidence records to JSON.

    Args:
        results: List of AnswerResult
        output_path: Output JSON file path
    """
    evidence_dict = {}

    for result in results:
        evidence_dict[result.qid] = {
            "chunks": result.evidence_chunks,
            "reasoning": result.reasoning,
            "answer": result.answer
        }

    try:
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(evidence_dict, f, indent=2, ensure_ascii=False)

        logger.success(f"Exported evidence to {output_path}")

    except Exception as e:
        logger.error(f"Failed to export evidence: {e}")
        raise ValueError(f"Export failed: {e}")


def export_results(
    results: List[AnswerResult],
    csv_path: str = "answer.csv",
    evidence_path: str = "evidence.json"
) -> None:
    """
    Export all results (CSV + evidence).

    Args:
        results: List of AnswerResult
        csv_path: CSV output path
        evidence_path: Evidence JSON path
    """
    export_csv(results, csv_path)
    export_evidence(results, evidence_path)
    logger.success("All exports completed")