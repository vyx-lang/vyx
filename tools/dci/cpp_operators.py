"""C++ operator spellings with a corresponding Vyx operator method."""

import re


UNARY = {"+": "pos", "-": "neg", "!": "not", "~": "bitnot", "*": "deref"}
BINARY = {
    "+": "add", "-": "sub", "*": "mul", "/": "div", "%": "rem",
    "&": "bitand", "|": "bitor", "^": "bitxor", "<<": "shl", ">>": "shr",
    "==": "eq", "!=": "ne", "<": "lt", "<=": "le", ">": "gt", ">=": "ge",
}
COMPARISONS = {"==", "!=", "<", "<=", ">", ">="}
ASSIGNMENTS = {"=": "assign", **{
    token + "=": name + "_assign" for token, name in BINARY.items() if token not in COMPARISONS
}}
FREE_TOKENS = set(UNARY) | set(BINARY) | (set(ASSIGNMENTS) - {"="})
FREE_DECLARATION = re.compile(
    r"\boperator\s*(" + "|".join(map(re.escape, sorted(FREE_TOKENS, key=lambda op: (-len(op), op))))
    + r")\s*\("
)


def operator_name(name):
    return re.match(r"^operator(?=\s|[^A-Za-z0-9_]|$)", name) is not None


def method_name(token, arity):
    """Arity counts operands after the receiver, including for free operators."""
    if token == "()":
        return "call"
    if arity == 0:
        return UNARY.get(token)
    if arity == 1:
        if token == "[]":
            return "index"
        return BINARY.get(token) or ASSIGNMENTS.get(token)
    return None
