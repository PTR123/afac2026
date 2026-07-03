"""Tests for Data Builder"""

import pytest
import tempfile
import os
from script.build_data import (
    extract_text_from_txt,
    clean_text,
    chunk_text,
    process_documents
)


def test_extract_text_from_txt():
    """Test text extraction from txt file"""
    # Create temporary txt file
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write("Test content\nLine 2\nLine 3")
        txt_path = f.name

    text = extract_text_from_txt(txt_path)

    assert text == "Test content\nLine 2\nLine 3"

    # Cleanup
    os.unlink(txt_path)


def test_clean_text():
    """Test text cleaning"""
    dirty_text = "Test   content  \n\nLine 2   "
    clean = clean_text(dirty_text)

    assert clean == "Test content Line 2"


def test_chunk_text():
    """Test text chunking"""
    text = "保险公司的注册资本最低限额为人民币二亿元。这是保险法的规定。偿付能力充足率应该不低于100%。"

    chunks = chunk_text(text, chunk_size=50, overlap=10)

    assert len(chunks) > 0
    assert chunks[0]["content"] == text[:50]
    assert chunks[0]["chunk_id"] == "chunk_0"


def test_chunk_text_overlap():
    """Test chunk overlap"""
    text = "abcdefghij" * 10  # 100 chars

    chunks = chunk_text(text, chunk_size=20, overlap=5)

    # Check overlap
    if len(chunks) > 1:
        # First chunk ends at 20, second starts at 15 (20 - 5 overlap)
        assert chunks[1]["start"] == 15


def test_process_documents():
    """Test document processing"""
    # Create temporary directory with txt file
    with tempfile.TemporaryDirectory() as temp_dir:
        # Create txt file
        txt_path = os.path.join(temp_dir, "test.txt")
        with open(txt_path, "w") as f:
            f.write("Test document content for chunking.")

        # Create output file
        output_path = os.path.join(temp_dir, "chunks.json")

        process_documents(temp_dir, output_path, chunk_size=100, overlap=20)

        # Check output exists
        assert os.path.exists(output_path)


def test_chunk_size_minimum():
    """Test minimum chunk size"""
    text = "Short text"  # Less than 50 chars

    chunks = chunk_text(text, chunk_size=100, overlap=20)

    # Should skip too short chunks
    assert len(chunks) == 0