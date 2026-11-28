"""Safe zero-`eval` AST guard & severity expression evaluator (`tanukura-tui`).

Parses boolean threshold/guard expressions (e.g. `latency_ms > 150 or error_rate >= 0.05`)
using Python's stdlib `ast` module with a strict node whitelist:
- NO `Call`, NO `Attribute`, NO `Pow`, NO comprehensions, NO lambdas, max `64` AST nodes.
"""

from __future__ import annotations

import ast
import operator
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from tanukura_tui.layout import TileSeverity

MAX_AST_NODES = 64

_ALLOWED_BIN_OPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}

_ALLOWED_UNARY_OPS: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.Not: operator.not_,
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_ALLOWED_CMP_OPS: dict[type[ast.cmpop], Callable[[Any, Any], bool]] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}

_WHITELISTED_NODES: tuple[type[ast.AST], ...] = (
    ast.Expression,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.UnaryOp,
    ast.Not,
    ast.UAdd,
    ast.USub,
    ast.Compare,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.Is,
    ast.IsNot,
    ast.In,
    ast.NotIn,
    ast.BinOp,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Name,
    ast.Load,
    ast.Constant,
    ast.Subscript,
    ast.Tuple,
    ast.List,
)


class UnsafeGuardExpressionError(ValueError):
    """Raised when a guard expression uses disallowed syntax or exceeds `MAX_AST_NODES`."""


def compile_guard(expression: str) -> ast.Expression:
    """Parse and validate `expression` against the safe AST whitelist."""
    src = (expression or "").strip()
    if not src:
        raise UnsafeGuardExpressionError("Guard expression cannot be empty.")
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as exc:
        raise UnsafeGuardExpressionError(f"Invalid guard syntax in {expression!r}: {exc.msg}") from exc

    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_AST_NODES:
        raise UnsafeGuardExpressionError(
            f"Guard expression exceeds maximum complexity ({len(nodes)} > {MAX_AST_NODES} AST nodes)."
        )
    for node in nodes:
        if not isinstance(node, _WHITELISTED_NODES):
            raise UnsafeGuardExpressionError(
                f"Disallowed AST construct `{type(node).__name__}` in guard expression {expression!r}."
            )
        if isinstance(node, ast.Name) and node.id.startswith("__"):
            raise UnsafeGuardExpressionError(
                f"Dunder identifier `{node.id}` is forbidden in guard expression {expression!r}."
            )
    return tree


def _eval_node(node: ast.AST, context: Mapping[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, context)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id == "true":
            return True
        if node.id == "false":
            return False
        if node.id in ("null", "none"):
            return None
        return context.get(node.id)
    if isinstance(node, (ast.Tuple, ast.List)):
        return [_eval_node(elt, context) for elt in node.elts]
    if isinstance(node, ast.Subscript):
        container = _eval_node(node.value, context)
        key = _eval_node(node.slice, context)
        if isinstance(container, Mapping):
            return container.get(key)
        if isinstance(container, (list, tuple)) and isinstance(key, int) and -len(container) <= key < len(container):
            return container[key]
        return None
    if isinstance(node, ast.UnaryOp):
        operand = _eval_node(node.operand, context)
        fn_u = _ALLOWED_UNARY_OPS[type(node.op)]
        if operand is None and not isinstance(node.op, ast.Not):
            return 0
        return fn_u(operand)
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, context)
        right = _eval_node(node.right, context)
        if left is None or right is None:
            return None
        return _ALLOWED_BIN_OPS[type(node.op)](left, right)
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            return all(bool(_eval_node(v, context)) for v in node.values)
        return any(bool(_eval_node(v, context)) for v in node.values)
    if isinstance(node, ast.Compare):
        left_val = _eval_node(node.left, context)
        for op, comparator in zip(node.ops, node.comparators, strict=True):
            right_val = _eval_node(comparator, context)
            if left_val is None or right_val is None:
                if isinstance(op, (ast.Eq, ast.Is)):
                    if not (left_val is None and right_val is None):
                        return False
                elif isinstance(op, (ast.NotEq, ast.IsNot)):
                    if left_val is None and right_val is None:
                        return False
                else:
                    return False
            else:
                if not _ALLOWED_CMP_OPS[type(op)](left_val, right_val):
                    return False
            left_val = right_val
        return True
    raise UnsafeGuardExpressionError(f"Unsupported AST node `{type(node).__name__}`.")


def evaluate_guard(expression: str | ast.Expression, context: Mapping[str, Any]) -> bool:
    """Safely evaluate a guard expression against `context`, returning `False` on type mismatches."""
    tree = compile_guard(expression) if isinstance(expression, str) else expression
    try:
        return bool(_eval_node(tree, context))
    except ZeroDivisionError:
        return False
    except TypeError:
        return False


def check_predicate(
    rule: str | ast.Expression | Callable[[Mapping[str, Any]], bool] | None,
    context: Mapping[str, Any],
) -> bool:
    """Evaluate either an AST guard string, compiled `ast.Expression`, or Python callable."""
    if rule is None:
        return False
    if callable(rule):
        try:
            return bool(rule(context))
        except Exception:
            return False
    return evaluate_guard(rule, context)


@dataclass(frozen=True)
class SeverityRule:
    """Declarative severity classifier (`error_if` > `warn_if` > `ok_if` > `"normal"`)."""

    warn_if: str | Callable[[Mapping[str, Any]], bool] | None = None
    error_if: str | Callable[[Mapping[str, Any]], bool] | None = None
    ok_if: str | Callable[[Mapping[str, Any]], bool] | None = None

    def __post_init__(self) -> None:
        # Validate AST guard strings eagerly at construction time
        if isinstance(self.warn_if, str):
            compile_guard(self.warn_if)
        if isinstance(self.error_if, str):
            compile_guard(self.error_if)
        if isinstance(self.ok_if, str):
            compile_guard(self.ok_if)

    def evaluate(self, context: Mapping[str, Any], *, default: TileSeverity = "normal") -> TileSeverity:
        if check_predicate(self.error_if, context):
            return "error"
        if check_predicate(self.warn_if, context):
            return "warning"
        if check_predicate(self.ok_if, context):
            return "ok"
        return default
