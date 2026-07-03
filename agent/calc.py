"""Safe arithmetic evaluation for calculation questions.

Implements the "代码执行计算" tip: for questions requiring numerical
computation, the model extracts the formula + parameters as a Python
arithmetic expression, and this module executes it precisely (no LLM
arithmetic errors). Only whitelisted operations are allowed — no names,
imports, attribute access, or arbitrary function calls.

Compliant with competition rules: this is pure deterministic computation,
no non-Qwen model involvement (the formula/parameters come from Qwen;
the arithmetic is standard Python).
"""

import ast
import json
import operator
import re
from typing import Any, Dict, Optional

from loguru import logger


# Whitelisted binary/unary operators
_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

# Whitelisted functions
_SAFE_FUNCS = {
    "max": max,
    "min": min,
    "abs": abs,
    "round": round,
}


class CalcError(Exception):
    """Raised when an expression cannot be safely evaluated."""


def safe_eval(expr: str) -> float:
    """
    Safely evaluate a Python arithmetic expression.

    Only allows numeric literals, + - * /, parentheses, unary +/-,
    and the functions max/min/abs/round. No variable names, no imports,
    no attribute access — defends against arbitrary code execution.

    Args:
        expr: Arithmetic expression, e.g. "max(90, 100)" or "90 * 1.6"

    Returns:
        Computed numeric value

    Raises:
        CalcError: If the expression contains unsafe constructs or fails
    """
    if not expr or not isinstance(expr, str):
        raise CalcError("empty expression")
    # Strip surrounding code fences / whitespace
    expr = expr.strip().strip("`")
    if expr.startswith(("python", "py")):
        expr = expr[6:].lstrip(":").strip()

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise CalcError(f"parse error: {e}")

    def _eval(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)):
                return node.value
            raise CalcError(f"non-numeric constant: {node.value!r}")
        if isinstance(node, ast.BinOp):
            op = _SAFE_OPS.get(type(node.op))
            if op is None:
                raise CalcError(f"unsafe binary op: {type(node.op).__name__}")
            return op(_eval(node.left), _eval(node.right))
        if isinstance(node, ast.UnaryOp):
            op = _SAFE_OPS.get(type(node.op))
            if op is None:
                raise CalcError(f"unsafe unary op: {type(node.op).__name__}")
            return op(_eval(node.operand))
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise CalcError("unsupported function call form")
            fn = _SAFE_FUNCS.get(node.func.id)
            if fn is None:
                raise CalcError(f"unsafe function: {node.func.id}")
            args = [_eval(a) for a in node.args]
            return fn(*args)
        raise CalcError(f"unsafe node: {type(node).__name__}")

    try:
        result = _eval(tree)
    except CalcError:
        raise
    except Exception as e:
        raise CalcError(f"eval error: {e}")

    return float(result)


def evaluate_calc_map(calc_json: str) -> Dict[str, float]:
    """
    Parse a model-produced JSON of {label: expression} and evaluate each.

    Args:
        calc_json: JSON string mapping product/label to a Python expression,
            e.g. '{"国寿增益宝": "90*1.6", "平安智盈金生": "max(90,100)"}'

    Returns:
        Dict mapping label -> computed value. Labels that fail to evaluate
        are omitted (logged), so partial success is tolerated.
    """
    # Extract JSON from possible code fences / surrounding text
    match = re.search(r"\{[\s\S]*\}", calc_json)
    if not match:
        raise CalcError("no JSON object found in model output")
    try:
        mapping = json.loads(match.group(0))
    except json.JSONDecodeError as e:
        raise CalcError(f"invalid JSON: {e}")

    results: Dict[str, float] = {}
    for label, expr in mapping.items():
        if not isinstance(expr, str):
            continue
        try:
            results[label] = safe_eval(expr)
        except CalcError as e:
            logger.debug(f"calc failed for '{label}' ('{expr}'): {e}")
    return results


# Triggers that indicate a question requires numerical computation
_CALC_TRIGGERS = (
    "计算", "是多少", "应为", "排序", "比较", "增长", "比例", "利率",
    "收益", "赔付", "退保", "金额", "身故保险金", "所得", "排名",
)


def is_calculation_question(question: str, options: Dict[str, str]) -> bool:
    """
    Detect whether a question requires numerical calculation.

    Heuristic: the question text contains a calculation trigger AND the
    options contain numbers (candidate computed values to verify).

    Args:
        question: Question text
        options: Options dict

    Returns:
        True if the question looks like a calculation question
    """
    has_trigger = any(t in question for t in _CALC_TRIGGERS)
    options_text = " ".join(str(v) for v in options.values())
    has_numbers = bool(re.search(r"\d", options_text))
    return has_trigger and has_numbers


def format_results(results: Dict[str, float]) -> str:
    """
    Format computed results as a readable string for the selection prompt.

    Rounds to 2 decimals and includes the raw value.

    Args:
        results: Dict of label -> computed value

    Returns:
        Formatted multiline string
    """
    lines = []
    for label, value in results.items():
        # Round for readability but keep enough precision to distinguish options
        lines.append(f"- {label}: {round(value, 2)}")
    return "\n".join(lines)
