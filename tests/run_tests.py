"""Test Runner"""

import pytest
import sys

if __name__ == "__main__":
    # Run tests with coverage
    sys.exit(pytest.main([
        "tests/",
        "-v",
        "--cov=agent",
        "--cov=script",
        "--cov-report=term-missing",
        "--cov-fail-under=80"
    ]))