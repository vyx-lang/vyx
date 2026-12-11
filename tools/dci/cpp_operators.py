"""Map C++ operators to Vyx operator methods or explicit calls."""

import re


UNARY = {"+": "pos", "-": "neg", "!": "not", "~": "bitnot", "*": "deref"}
NAMED_UNARY = {"&": "address_of", "->": "arrow", "co_await": "await_operand"}
NAMED_BINARY = {
    "&&": "logical_and", "||": "logical_or", ",": "comma",
    "->*": "member_pointer", "<=>": "compare_three_way",
}
UPDATES = {"++": "increment", "--": "decrement"}
ORDERING_TYPES = ("std::strong_ordering", "std::weak_ordering", "std::partial_ordering")
BINARY = {
    "+": "add", "-": "sub", "*": "mul", "/": "div", "%": "rem",
    "&": "bitand", "|": "bitor", "^": "bitxor", "<<": "shl", ">>": "shr",
    "==": "eq", "!=": "ne", "<": "lt", "<=": "le", ">": "gt", ">=": "ge",
}
COMPARISONS = {"==", "!=", "<", "<=", ">", ">="}
ASSIGNMENTS = {"=": "assign", **{
    token + "=": name + "_assign" for token, name in BINARY.items() if token not in COMPARISONS
}}
FREE_TOKENS = (set(UNARY) | set(BINARY) | set(NAMED_BINARY) | set(UPDATES)
               | {"co_await"} | (set(ASSIGNMENTS) - {"="}))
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
    if token == "[]":
        return "index" if arity == 1 else "index_at"
    if token in UPDATES:
        if arity == 0:
            return "pre_" + UPDATES[token]
        if arity == 1:
            return "post_" + UPDATES[token]
    if arity == 0:
        return UNARY.get(token) or NAMED_UNARY.get(token)
    if arity == 1:
        return BINARY.get(token) or ASSIGNMENTS.get(token) or NAMED_BINARY.get(token)
    return None
