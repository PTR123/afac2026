"""pytest configuration"""

import pytest
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


@pytest.fixture
def mock_env():
    """Mock environment variables"""
    return {
        "QWEN_API_KEY": "test_key",
        "QWEN_API_BASE": "https://dashscope.aliyuncs.com/api/v1",
        "QWEN_MODEL": "qwen-max"
    }