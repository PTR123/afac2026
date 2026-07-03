"""Tests for Qwen API Wrapper"""

import pytest
from unittest.mock import Mock, patch
from agent.llm import QwenClient, QwenResponse


def test_qwen_client_init():
    """Test QwenClient initialization"""
    with patch.dict("os.environ", {"QWEN_API_KEY": "test_key"}):
        client = QwenClient()
        assert client.api_key == "test_key"
        assert client.model == "qwen-max"


def test_qwen_client_missing_key():
    """Test initialization without API key"""
    with patch.dict("os.environ", {}, clear=True):
        with pytest.raises(ValueError, match="QWEN_API_KEY not found"):
            QwenClient()


def test_build_prompt_standard():
    """Test standard prompt building"""
    with patch.dict("os.environ", {"QWEN_API_KEY": "test_key"}):
        client = QwenClient()

        question = "保险公司注册资本最低限额是多少？"
        options = ["A. 1亿元", "B. 2亿元", "C. 5亿元", "D. 10亿元"]
        chunks = ["保险公司的注册资本最低限额为人民币二亿元。"]

        prompt = client.build_prompt(question, options, chunks)

        assert "保险公司注册资本最低限额是多少？" in prompt
        assert "A. 1亿元" in prompt
        assert "保险公司的注册资本最低限额为人民币二亿元。" in prompt


def test_build_prompt_judgment_mode():
    """Test judgment mode prompt"""
    with patch.dict("os.environ", {"QWEN_API_KEY": "test_key"}):
        client = QwenClient()

        question = "保险公司注册资本最低限额是多少？"
        options = ["注册资本最低限额为人民币二亿元"]
        chunks = ["保险公司的注册资本最低限额为人民币二亿元。"]

        prompt = client.build_prompt(question, options, chunks, judgment_mode=True)

        assert "待判断选项：" in prompt
        assert "仅输出"正确"或"错误"" in prompt


@patch("requests.post")
def test_call_api_success(mock_post):
    """Test successful API call"""
    mock_response = Mock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "output": {"text": "B"},
        "usage": {"input_tokens": 500, "output_tokens": 50}
    }
    mock_post.return_value = mock_response

    with patch.dict("os.environ", {"QWEN_API_KEY": "test_key"}):
        client = QwenClient()

        response = client.call_api("test prompt")

        assert response.answer == "B"
        assert response.prompt_tokens == 500
        assert response.completion_tokens == 50
        assert response.total_tokens == 550


@patch("requests.post")
def test_call_api_failure(mock_post):
    """Test API call failure"""
    mock_post.side_effect = Exception("API error")

    with patch.dict("os.environ", {"QWEN_API_KEY": "test_key"}):
        client = QwenClient()

        with pytest.raises(ValueError, match="API call failed"):
            client.call_api("test prompt")