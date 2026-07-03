"""Tests for Export Functions"""

import pytest
import tempfile
import csv
import json
from script.export_csv import export_csv, export_evidence
from agent.solver import AnswerResult


def test_export_csv():
    """Test CSV export"""
    results = [
        AnswerResult(
            qid="Q001",
            answer="B",
            prompt_tokens=500,
            completion_tokens=50,
            total_tokens=550,
            evidence_chunks=["chunk1"]
        ),
        AnswerResult(
            qid="Q002",
            answer="ABC",
            prompt_tokens=800,
            completion_tokens=80,
            total_tokens=880,
            evidence_chunks=["chunk2"]
        )
    ]

    with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False) as f:
        csv_path = f.name

    export_csv(results, csv_path)

    # Verify CSV
    with open(csv_path, "r") as f:
        reader = csv.reader(f)
        rows = list(reader)

        assert rows[0] == ["qid", "answer", "prompt_tokens", "completion_tokens", "total_tokens"]
        assert rows[1] == ["Q001", "B", "500", "50", "550"]
        assert rows[2] == ["Q002", "ABC", "800", "80", "880"]


def test_export_evidence():
    """Test evidence export"""
    results = [
        AnswerResult(
            qid="Q001",
            answer="B",
            prompt_tokens=500,
            completion_tokens=50,
            total_tokens=550,
            evidence_chunks=["chunk1", "chunk2"],
            reasoning="Test reasoning"
        )
    ]

    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        evidence_path = f.name

    export_evidence(results, evidence_path)

    # Verify JSON
    with open(evidence_path, "r") as f:
        data = json.load(f)

        assert "Q001" in data
        assert data["Q001"]["chunks"] == ["chunk1", "chunk2"]
        assert data["Q001"]["reasoning"] == "Test reasoning"
        assert data["Q001"]["answer"] == "B"


def test_export_results():
    """Test combined export"""
    from script.export_csv import export_results

    results = [
        AnswerResult(
            qid="Q001",
            answer="A",
            prompt_tokens=100,
            completion_tokens=10,
            total_tokens=110,
            evidence_chunks=["test"]
        )
    ]

    with tempfile.TemporaryDirectory() as temp_dir:
        csv_path = f"{temp_dir}/answer.csv"
        evidence_path = f"{temp_dir}/evidence.json"

        export_results(results, csv_path, evidence_path)

        assert os.path.exists(csv_path)
        assert os.path.exists(evidence_path)