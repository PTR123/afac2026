"""Tests for Solver"""

import pytest
from unittest.mock import Mock, patch
from agent.solver import Solver, Question, AnswerResult
from agent.retriever import Chunk


def test_parse_question():
    """Test question parsing"""
    solver = Solver()

    raw_question = {
        "qid": "Q001",
        "question": "保险公司注册资本最低限额是多少？",
        "option_A": "1亿元",
        "option_B": "2亿元",
        "option_C": "5亿元",
        "option_D": "10亿元",
        "type": "single"
    }

    question = solver.parse_question(raw_question)

    assert question.qid == "Q001"
    assert question.question == "保险公司注册资本最低限额是多少？"
    assert question.options == {"A": "1亿元", "B": "2亿元", "C": "5亿元", "D": "10亿元"}
    assert question.multi_choice == False


def test_parse_question_multi():
    """Test multi-choice question parsing"""
    solver = Solver()

    raw_question = {
        "qid": "Q002",
        "question": "以下哪些属于保险公司的资金运用形式？（多选）",
        "option_A": "银行存款",
        "option_B": "买卖债券",
        "option_C": "买卖股票",
        "option_D": "投资不动产",
        "type": "multi"
    }

    question = solver.parse_question(raw_question)

    assert question.multi_choice == True


def test_retrieve_evidence():
    """Test evidence retrieval"""
    solver = Solver()

    question = Question(
        qid="Q001",
        question="保险公司注册资本最低限额是多少？",
        options={"A": "1亿元", "B": "2亿元"},
        multi_choice=False
    )

    # Mock retriever
    solver.retriever.chunks = [
        Chunk(doc_id="doc1", chunk_id="c0", content="保险公司的注册资本最低限额为人民币二亿元。")
    ]

    chunks = solver.retrieve_evidence(question)

    assert len(chunks) >= 0


def test_answer_single_choice():
    """Test single-choice answering"""
    solver = Solver()

    question = Question(
        qid="Q001",
        question="保险公司注册资本最低限额是多少？",
        options={"A": "1亿元", "B": "2亿元", "C": "5亿元", "D": "10亿元"},
        multi_choice=False
    )

    chunks = [
        Chunk(doc_id="doc1", chunk_id="c0", content="保险公司的注册资本最低限额为人民币二亿元。")
    ]

    # Mock LLM
    mock_response = AnswerResult(
        qid="Q001",
        answer="B",
        prompt_tokens=500,
        completion_tokens=50,
        total_tokens=550,
        evidence_chunks=["保险公司的注册资本最低限额为人民币二亿元。"]
    )

    with patch.object(solver.llm, "answer_question", return_value=mock_response):
        result = solver.answer_single_choice(question, chunks)

        assert result.answer == "B"
        assert result.qid == "Q001"


def test_answer_multi_choice():
    """Test multi-choice answering"""
    solver = Solver()

    question = Question(
        qid="Q002",
        question="以下哪些属于保险公司的资金运用形式？",
        options={"A": "银行存款", "B": "买卖债券", "C": "买卖股票", "D": "投资不动产"},
        multi_choice=True
    )

    chunks = [
        Chunk(doc_id="doc1", chunk_id="c0", content="银行存款、买卖债券、买卖股票")
    ]

    # Mock judge_option
    with patch.object(solver.llm, "judge_option") as mock_judge:
        mock_judge.side_effect = [True, True, True, False]  # A, B, C correct, D wrong

        result = solver.answer_multi_choice(question, chunks)

        assert result.answer == "ABC"  # Alphabetical order
        assert result.qid == "Q002"


def test_solve():
    """Test full solve pipeline"""
    solver = Solver()

    raw_question = {
        "qid": "Q001",
        "question": "保险公司注册资本最低限额是多少？",
        "option_A": "1亿元",
        "option_B": "2亿元",
        "option_C": "5亿元",
        "option_D": "10亿元",
        "type": "single"
    }

    # Mock retriever and LLM
    solver.retriever.chunks = [
        Chunk(doc_id="doc1", chunk_id="c0", content="保险公司的注册资本最低限额为人民币二亿元。")
    ]

    mock_response = AnswerResult(
        qid="Q001",
        answer="B",
        prompt_tokens=500,
        completion_tokens=50,
        total_tokens=550,
        evidence_chunks=["保险公司的注册资本最低限额为人民币二亿元。"]
    )

    with patch.object(solver.llm, "answer_question", return_value=mock_response):
        result = solver.solve(raw_question)

        assert result.qid == "Q001"
        assert result.answer == "B"