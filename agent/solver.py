"""Financial QA Solver with Single-Call Evidence-Constrained Answering"""

import os
import re
from typing import Dict, List, Optional
from loguru import logger
from pydantic import BaseModel

from .llm import QwenClient, get_client, QwenResponse
from .retriever import Retriever, get_retriever, Chunk


class Question(BaseModel):
    """Question model"""
    qid: str
    question: str
    options: Dict[str, str]  # {"A": "选项A内容", "B": "选项B内容", ...}
    multi_choice: bool = False
    doc_ids: Optional[List[str]] = None


class AnswerResult(BaseModel):
    """Answer result model"""
    qid: str
    answer: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    evidence_chunks: List[str]
    reasoning: Optional[str] = None


class Solver:
    """
    Financial QA solver with strict evidence-constraint.

    Uses a single API call per question (both single and multi-choice),
    giving accurate token counts and minimal round-trips.
    """

    def __init__(self) -> None:
        """Initialize solver with Qwen client and retriever"""
        self.llm = get_client()
        self.retriever = get_retriever()
        # Wire multi-query expansion: retriever calls llm.expand_query to
        # produce reformulations when expand=True (gated by EXPAND_QUERY env).
        if os.getenv("EXPAND_QUERY", "false").lower() == "true":
            self.retriever.query_expander = self.llm.expand_query
        logger.info("Solver initialized")

    def parse_question(self, raw_question: Dict) -> Question:
        """
        Parse raw question dict to Question model.

        Args:
            raw_question: Raw question dictionary

        Returns:
            Question model

        Raises:
            ValueError: If required fields missing
        """
        qid = raw_question.get("qid")
        question_text = raw_question.get("question")

        if not qid or not question_text:
            raise ValueError("Missing required fields: qid or question")

        # Parse options (support both dict and list format)
        options: Dict[str, str] = {}
        raw_options = raw_question.get("options", {})

        if isinstance(raw_options, dict):
            options = {str(k): str(v) for k, v in raw_options.items()}
        else:
            # Handle list format (test data)
            for key, value in raw_question.items():
                if key.startswith("option_") or key in ["A", "B", "C", "D", "E", "F"]:
                    clean_key = key.replace("option_", "").upper()
                    options[clean_key] = str(value)

        if not options:
            raise ValueError(f"No options found for question {qid}")

        # Detect question type based on answer_format
        answer_format = raw_question.get("answer_format", "mcq")

        if answer_format == "multi":
            multi_choice = True
        elif answer_format == "tf":
            multi_choice = False  # True/False is single choice
        else:  # "mcq" or missing — heuristic check
            multi_choice = (
                "多选" in question_text
                or "哪些" in question_text
                or "以下哪些" in question_text
                or "正确的有" in question_text
            )

        doc_ids = raw_question.get("doc_ids")

        return Question(
            qid=qid,
            question=question_text,
            options=options,
            multi_choice=multi_choice,
            doc_ids=doc_ids,
        )

    def retrieve_evidence(
        self, question: Question, top_k: Optional[int] = None
    ) -> List[Chunk]:
        """
        Retrieve evidence chunks for question.

        Args:
            question: Question model
            top_k: Override retriever's default top_k (fallback path feeds
                more chunks from large docs for better coverage)

        Returns:
            List of relevant chunks
        """
        expand = os.getenv("EXPAND_QUERY", "false").lower() == "true"
        scored_chunks = self.retriever.retrieve(
            question.question,
            doc_ids=question.doc_ids,
            top_k=top_k,
            expand=expand,
        )
        chunks = [chunk for chunk, _ in scored_chunks]
        logger.info(f"Retrieved {len(chunks)} chunks for {question.qid}")
        return chunks

    def answer(self, question: Question, chunks: List[Chunk]) -> AnswerResult:
        """
        Answer a question, routing calculation questions to code execution.

        - Calculation questions (formula/number verification) use a 2-step
          pipeline: model extracts formulas as Python expressions, safe_eval
          computes them precisely, model selects the matching option.
        - Multi-choice uses per-option TARGETED retrieval for recall.
        - Single/tf use one call.

        Args:
            question: Question model
            chunks: Globally-retrieved evidence

        Returns:
            AnswerResult with accurate token counts
        """
        from agent.calc import is_calculation_question

        options_list = list(question.options.values())
        valid_letters = set(question.options.keys())
        chunks_content = [c.content for c in chunks]

        # Long-context full-doc path: if referenced documents fit in the
        # context window, feed the WHOLE documents to the model (thinking ON).
        # This eliminates chunk-retrieval recall loss — the dominant failure
        # mode for multi-choice, where a specific data point lives in a chunk
        # that keyword retrieval misses. The model reads the full doc and can
        # find evidence anywhere. Falls back to chunk retrieval for huge docs.
        longctx_threshold = int(os.getenv("LONGCTX_THRESHOLD", "170000"))
        if question.doc_ids:
            total_chars = sum(
                self.retriever.doc_char_len(d) for d in question.doc_ids
            )
            if 0 < total_chars < longctx_threshold:
                doc_texts = [
                    (d, self.retriever.get_full_doc(d))
                    for d in question.doc_ids
                ]
                # Semantic top-k as "重点段落" hints — addresses
                # lost-in-the-middle for large docs (relevant passage may be
                # buried; surfacing it at the prompt top helps the model focus).
                hint_scored = self.retriever.retrieve(
                    question.question, doc_ids=question.doc_ids, top_k=8
                )
                hint_chunks = [c.content for c, _ in hint_scored]
                # Adaptive self-consistency (FULLDOC_SC=true): N=2 over the
                # whole doc, 3rd-sample majority on disagreement. Gated by a
                # token cap so the run stays under 5M. Off = single call
                # (49-pt config).
                if os.getenv("FULLDOC_SC", "false").lower() == "true":
                    response = self.llm.answer_fulldoc_sc(
                        question.question,
                        options_list,
                        doc_texts,
                        multi_choice=question.multi_choice,
                        hint_chunks=hint_chunks,
                    )
                else:
                    response = self.llm.answer_fulldoc(
                        question.question,
                        options_list,
                        doc_texts,
                        multi_choice=question.multi_choice,
                        hint_chunks=hint_chunks,
                    )
                answer = self._validate_answer(
                    response.answer, valid_letters, question
                )
                return AnswerResult(
                    qid=question.qid,
                    answer=answer,
                    prompt_tokens=response.prompt_tokens,
                    completion_tokens=response.completion_tokens,
                    total_tokens=response.total_tokens,
                    evidence_chunks=chunks_content,
                    reasoning=f"fulldoc({total_chars}chars,{len(doc_texts)}docs)",
                )

        # Chunk-fallback path: thinking ON for single, OFF for multi.
        # - Single (thinking ON): deep reasoning wins (cross-doc comparison).
        # - Multi (thinking OFF, per-option judgment): whole-set thinking
        #   COLLAPSES multi-choice to fewer letters / "A" regardless of
        #   evidence quality (verified twice: aggressive run + fix attempt,
        #   both regressed). Per-option judgment under-selects mildly (14
        #   single-letter multis) but that's far less damaging than collapse.
        #   This is the optimal multi-choice method found.
        self.llm.thinking = not question.multi_choice

        # Route calculation questions to the code-execution pipeline
        if (
            not question.multi_choice
            and is_calculation_question(question.question, question.options)
        ):
            response = self.llm.answer_calculation(
                question.question, options_list, chunks_content
            )
            answer = self._validate_answer(response.answer, valid_letters, question)
            return AnswerResult(
                qid=question.qid,
                answer=answer,
                prompt_tokens=response.prompt_tokens,
                completion_tokens=response.completion_tokens,
                total_tokens=response.total_tokens,
                evidence_chunks=chunks_content,
                reasoning=f"calc-routed: {response.reasoning or ''}",
            )

        per_option_evidence: Optional[List[List[str]]] = None
        merged_evidence = chunks_content
        expand = os.getenv("EXPAND_QUERY", "false").lower() == "true"
        # Fallback retrieval depth: more chunks per option for large-doc
        # multi-choice (better recall than the default top_k=5).
        per_option_top_k = int(os.getenv("PER_OPTION_TOP_K", "10"))
        # How many evidence chunks to show the model. Single-choice fallback
        # over large docs benefits from deep evidence (the model reasons over
        # ~30 chunks of an annual report); multi stays shallow to avoid the
        # over-selection that chunk boost caused.
        fallback_top_k = int(os.getenv("FALLBACK_TOP_K", "20"))
        single_fallback_top_k = int(os.getenv("SINGLE_FALLBACK_TOP_K", "30"))
        if question.multi_choice:
            # Per-option targeted retrieval surfaces option-specific facts/numbers
            per_option_evidence = []
            all_opt_chunks: List[str] = []
            for opt_text in options_list:
                combined_query = f"{question.question} {opt_text}"
                opt_scored = self.retriever.retrieve(
                    combined_query,
                    doc_ids=question.doc_ids,
                    top_k=per_option_top_k,
                    expand=expand,
                )
                opt_content = [c.content for c, _ in opt_scored]
                # Fallback to global chunks if targeted retrieval returns nothing
                per_option_evidence.append(opt_content or chunks_content)
                all_opt_chunks.extend(opt_content)

            # For whole-set answering (thinking), merge per-option evidence into
            # one rich deduplicated pool so the model sees all options' evidence.
            if self.llm.thinking:
                seen = set()
                merged: List[str] = []
                for c in all_opt_chunks:
                    key = c[:80]
                    if key not in seen:
                        seen.add(key)
                        merged.append(c)
                merged_evidence = (merged or chunks_content)[:8]

        response = self.llm.answer_question(
            question.question,
            options_list,
            merged_evidence,
            multi_choice=question.multi_choice,
            per_option_evidence=per_option_evidence,
            max_evidence=(
                single_fallback_top_k
                if not question.multi_choice
                else fallback_top_k
            ),
        )

        answer = self._validate_answer(response.answer, valid_letters, question)

        return AnswerResult(
            qid=question.qid,
            answer=answer,
            prompt_tokens=response.prompt_tokens,
            completion_tokens=response.completion_tokens,
            total_tokens=response.total_tokens,
            evidence_chunks=chunks_content,
            reasoning=response.reasoning,
        )

    @staticmethod
    def _validate_answer(
        answer: str, valid_letters: set, question: Question
    ) -> str:
        """
        Validate and sanitize the answer against valid option letters.

        Args:
            answer: Normalized answer from the model
            valid_letters: Set of valid option keys (e.g. {"A","B","C","D"})
            question: Question model (for multi_choice flag)

        Returns:
            Validated answer string
        """
        if not answer:
            logger.warning(f"Empty answer for {question.qid}, defaulting to A")
            return "A"

        # Filter to valid letters only
        filtered = "".join(ch for ch in answer if ch in valid_letters)

        if not filtered:
            logger.warning(
                f"Answer '{answer}' has no valid letters for {question.qid}, defaulting to A"
            )
            return "A"

        if question.multi_choice:
            # Dedupe + sort alphabetically
            return "".join(sorted(set(filtered)))

        # Single choice: take first valid letter
        return filtered[0]

    def solve(self, raw_question: Dict) -> AnswerResult:
        """
        Solve a question with full pipeline: parse -> retrieve -> answer.

        Args:
            raw_question: Raw question dictionary

        Returns:
            AnswerResult

        Raises:
            ValueError: If solving fails
        """
        try:
            question = self.parse_question(raw_question)

            # Determine path: full-doc (small referenced docs) vs fallback
            # (large docs). Fallback retrieves more chunks to approximate
            # full-doc coverage for documents too large to feed whole.
            longctx_threshold = int(os.getenv("LONGCTX_THRESHOLD", "170000"))
            fallback_top_k = int(os.getenv("FALLBACK_TOP_K", "20"))
            total_chars = (
                sum(self.retriever.doc_char_len(d) for d in question.doc_ids)
                if question.doc_ids else 0
            )
            is_fulldoc = (
                bool(question.doc_ids)
                and 0 < total_chars < longctx_threshold
            )
            # Single-choice fallback over large docs (annual reports etc.)
            # retrieves DEEPLY so the model sees ~2% of the doc, not 0.3% —
            # the 31 big-doc questions only see a sliver via top-5, which is
            # the diagnosed accuracy bottleneck. Multi stays shallow: its
            # per-option retrieval over-selects when fed more chunks (the
            # 5->20 boost regressed -1), so deep retrieval is single-only.
            if is_fulldoc:
                retrieve_k = 5
            elif question.multi_choice:
                retrieve_k = fallback_top_k
            else:
                retrieve_k = int(os.getenv("SINGLE_FALLBACK_TOP_K", "30"))

            chunks = self.retrieve_evidence(question, top_k=retrieve_k)

            if not chunks:
                logger.warning(f"No evidence found for {question.qid}")
                return AnswerResult(
                    qid=question.qid,
                    answer="A",
                    prompt_tokens=0,
                    completion_tokens=0,
                    total_tokens=0,
                    evidence_chunks=[],
                    reasoning="No evidence found",
                )

            result = self.answer(question, chunks)

            logger.info(
                f"Solved {question.qid}: answer={result.answer}, "
                f"tokens={result.total_tokens}"
            )
            return result

        except Exception as e:
            logger.error(f"Failed to solve question: {e}")
            raise ValueError(f"Solve failed: {e}")


# Singleton instance
_solver: Optional[Solver] = None


def get_solver() -> Solver:
    """Get or create solver singleton"""
    global _solver
    if _solver is None:
        _solver = Solver()
    return _solver
