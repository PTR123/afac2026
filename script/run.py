"""Main Runner for FinSight Agent"""

import json
import os
import time
from typing import Dict, List
from loguru import logger

from agent.solver import Solver, get_solver
from agent.retriever import get_retriever
from script.export_csv import export_results


def load_questions(questions_path: str) -> List[Dict]:
    """
    Load questions from JSON file.

    Args:
        questions_path: Path to questions.json

    Returns:
        List of question dictionaries

    Raises:
        ValueError: If file not found or invalid
    """
    try:
        with open(questions_path, "r", encoding="utf-8") as f:
            questions = json.load(f)

        logger.info(f"Loaded {len(questions)} questions from {questions_path}")
        return questions

    except FileNotFoundError:
        logger.error(f"Questions file not found: {questions_path}")
        raise ValueError(f"File not found: {questions_path}")
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON: {e}")
        raise ValueError(f"Invalid JSON: {e}")


def run_solver(
    questions: List[Dict],
    solver: Solver
) -> List[Dict]:
    """
    Run solver on all questions.

    Args:
        questions: List of question dictionaries
        solver: Solver instance

    Returns:
        List of answer results
    """
    results = []

    for i, question in enumerate(questions):
        logger.info(f"Processing question {i+1}/{len(questions)}: {question.get('qid')}")

        try:
            result = solver.solve(question)
            results.append(result)

            # Rate limiting (avoid API throttling)
            time.sleep(0.5)

        except Exception as e:
            logger.error(f"Failed to solve {question.get('qid')}: {e}")
            # Continue with next question
            continue

    logger.success(f"Completed {len(results)}/{len(questions)} questions")
    return results


def main() -> None:
    """Main entry point"""
    import argparse

    parser = argparse.ArgumentParser(description="Run FinSight Agent")
    parser.add_argument("--questions", default="data/questions.json", help="Questions file")
    parser.add_argument("--chunks", default="processed_data/chunks.json", help="Chunks file")
    parser.add_argument("--output-csv", default="answer.csv", help="Output CSV")
    parser.add_argument("--output-evidence", default="evidence.json", help="Output evidence")
    parser.add_argument("--top-k", type=int, default=3, help="Top-K chunks")

    args = parser.parse_args()

    # Configure logging
    logger.add("logs/run.log", rotation="1 MB")

    # Load environment
    from dotenv import load_dotenv
    load_dotenv()

    # Initialize retriever
    retriever = get_retriever(top_k=args.top_k)
    retriever.load_chunks(args.chunks)

    # Initialize solver
    solver = get_solver()

    # Load questions
    questions = load_questions(args.questions)

    # Run solver
    logger.info("Starting solving...")
    results = run_solver(questions, solver)

    # Export results
    export_results(results, args.output_csv, args.output_evidence)

    # Summary statistics
    total_tokens = sum(r.total_tokens for r in results)
    avg_tokens = total_tokens / len(results) if results else 0

    logger.success(
        f"Pipeline completed: "
        f"{len(results)} answers, "
        f"avg_tokens={avg_tokens:.0f}, "
        f"total_tokens={total_tokens}"
    )


if __name__ == "__main__":
    main()