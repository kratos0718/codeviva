"""Step 1: find small changes ("mutants") that could be made to a Python file.

A mutant replaces one piece of one line, for example ``a < b`` -> ``a <= b``.
We use the syntax tree to find the spots, but edit the original text, so the
rest of the file (comments, spacing) stays exactly as the author wrote it.
"""

from __future__ import annotations

import ast
import copy
from dataclasses import dataclass

COMPARE_SWAPS = {
    ast.Eq: ast.NotEq, ast.NotEq: ast.Eq,
    ast.Lt: ast.LtE, ast.LtE: ast.Lt,
    ast.Gt: ast.GtE, ast.GtE: ast.Gt,
    ast.In: ast.NotIn, ast.NotIn: ast.In,
    ast.Is: ast.IsNot, ast.IsNot: ast.Is,
}


@dataclass(frozen=True)
class Mutant:
    path: str       # file, relative to the repo root
    line: int       # 1-based line number
    start: int      # where the replaced text starts in that line, in bytes
    end: int        # where it ends, in bytes
    new: str        # the replacement text
    kind: str       # which rule made it
    function: str   # the function it is in, e.g. "Cart.total"
    func_start: int
    func_end: int


def apply(source: str, mutant: Mutant) -> str:
    """Return the file's text with this one change made."""
    lines = source.encode("utf-8").split(b"\n")
    old = lines[mutant.line - 1]
    lines[mutant.line - 1] = old[: mutant.start] + mutant.new.encode("utf-8") + old[mutant.end :]
    return b"\n".join(lines).decode("utf-8")


def replacements(node: ast.AST):
    """Yield (kind, new_text) for every way we know to change this node."""
    if isinstance(node, ast.Compare):
        swap = COMPARE_SWAPS.get(type(node.ops[0]))
        if swap:
            changed = copy.deepcopy(node)
            changed.ops[0] = swap()
            yield "comparison", ast.unparse(changed)
    elif isinstance(node, ast.BoolOp):
        changed = copy.deepcopy(node)
        changed.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        yield "and/or", ast.unparse(changed)
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        yield "drop not", f"({ast.unparse(node.operand)})"
    elif isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            yield "flip bool", str(not node.value)
        elif isinstance(node.value, int):
            yield "off by one", str(node.value + 1)
    elif isinstance(node, ast.Return):
        if node.value is not None and not is_none(node.value):
            yield "return None", "return None"
    elif isinstance(node, (ast.Continue, ast.Break)):
        yield "remove statement", "pass"
    elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
        yield "remove statement", "pass"


def is_none(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def find_mutants(path: str, source: str, only_lines: set[int] | None = None) -> list[Mutant]:
    """List every mutant in the file, or only those on ``only_lines``."""
    found: list[Mutant] = []

    def visit(node: ast.AST, names: tuple[str, ...], func: ast.AST | None) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names = (*names, node.name)
            if not isinstance(node, ast.ClassDef):
                func = node
        if isinstance(node, ast.JoinedStr):
            return  # f-string positions are unreliable before Python 3.12
        # Only code inside functions, and only pieces that sit on one line,
        # so that every question can be shown as a one-line change.
        if func is not None and getattr(node, "lineno", None) == getattr(node, "end_lineno", -1):
            if only_lines is None or node.lineno in only_lines:
                for kind, new in replacements(node):
                    mutant = Mutant(
                        path, node.lineno, node.col_offset, node.end_col_offset, new, kind,
                        ".".join(names), func.lineno, func.end_lineno,
                    )
                    if still_parses(apply(source, mutant)):
                        found.append(mutant)
        for child in ast.iter_child_nodes(node):
            visit(child, names, func)

    visit(ast.parse(source), (), None)
    return found


def still_parses(source: str) -> bool:
    try:
        ast.parse(source)
    except SyntaxError:
        return False
    return True
