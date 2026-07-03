"""Tests for Keyword Retriever"""

import pytest
import json
import tempfile
from agent.retriever import Retriever, Chunk


def test_retriever_init():
    """Test retriever initialization"""
    retriever = Retriever(top_k=5)
    assert retriever.top_k == 5
    assert retriever.chunks == []


def test_extract_keywords():
    """Test keyword extraction"""
    retriever = Retriever()

    question = "保险公司注册资本最低限额是多少亿元？"
    keywords = retriever.extract_keywords(question)

    assert "保险公司" in keywords
    assert "注册资本" in keywords
    assert "亿" in keywords or "亿元" in keywords


def test_extract_keywords_numbers():
    """Test number extraction"""
    retriever = Retriever()

    question = "偿付能力充足率低于70%的保险公司..."
    keywords = retriever.extract_keywords(question)

    assert "70%" in keywords


def test_score_chunk():
    """Test chunk scoring"""
    retriever = Retriever()

    chunk = Chunk(
        doc_id="test_doc",
        chunk_id="chunk_0",
        content="保险公司的注册资本最低限额为人民币二亿元。"
    )

    keywords = ["保险公司", "注册资本", "二亿元"]
    score = retriever.score_chunk(chunk, keywords)

    assert score > 0
    assert score >= 30  # Should have multiple matches


def test_score_chunk_numbers():
    """Test chunk scoring with numbers"""
    retriever = Retriever()

    chunk = Chunk(
        doc_id="test_doc",
        chunk_id="chunk_0",
        content="偿付能力充足率低于70%时采取监管措施"
    )

    keywords = ["70%"]
    score = retriever.score_chunk(chunk, keywords)

    assert score >= 15  # Number match gets high weight


def test_load_chunks():
    """Test loading chunks from file"""
    retriever = Retriever()

    # Create temporary chunks file
    chunks_data = [
        {
            "doc_id": "test_doc",
            "chunk_id": "chunk_0",
            "content": "Test content"
        }
    ]

    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(chunks_data, f)
        chunks_path = f.name

    retriever.load_chunks(chunks_path)

    assert len(retriever.chunks) == 1
    assert retriever.chunks[0].doc_id == "test_doc"


def test_retrieve():
    """Test retrieval"""
    retriever = Retriever(top_k=2)

    retriever.chunks = [
        Chunk(doc_id="doc1", chunk_id="c0", content="保险公司注册资本二亿元"),
        Chunk(doc_id="doc2", chunk_id="c1", content="偿付能力充足率70%"),
        Chunk(doc_id="doc3", chunk_id="c2", content="其他无关内容")
    ]

    question = "保险公司注册资本是多少亿元？"
    results = retriever.retrieve(question)

    assert len(results) == 2
    assert results[0][0].doc_id == "doc1"  # Best match first


def test_get_evidence_content():
    """Test extracting evidence content"""
    retriever = Retriever()

    chunks = [
        (Chunk(doc_id="doc1", chunk_id="c0", content="内容1"), 10.0),
        (Chunk(doc_id="doc2", chunk_id="c1", content="内容2"), 8.0)
    ]

    content = retriever.get_evidence_content(chunks)

    assert content == ["内容1", "内容2"]