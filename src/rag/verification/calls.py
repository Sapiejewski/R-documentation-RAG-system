"""Which function each call in a piece of R code means, decided the way R decides it.

Answers call functions without their package (`summarise(...)`, not `dplyr::summarise(...)`), so a
call is resolved like R resolves it: through the packages attached with library() -- the last one
first -- then the packages R attaches at start. Masking follows (`filter()` is dplyr's after
library(dplyr), otherwise stats'), and so do functions the code defines itself.

The code is parsed with tree-sitter's R grammar (ADR 10: a real parser, not regular expressions;
there is no R in the service's container). It tolerates incomplete code, which answers often are:
what does not parse is left out, the rest is still resolved.

Simplifications, on purpose: every library() call of the code counts, wherever it is, and a
function the code defines -- or a parameter of a function it defines, which may be a function
passed in -- counts everywhere in it.
"""

from collections.abc import Iterator, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from enum import StrEnum
from functools import cache

from tree_sitter import Node, Parser
from tree_sitter_language_pack import get_parser

# What R attaches at start, in its search order (search() in a fresh session, without .GlobalEnv).
DEFAULT_PACKAGES = ("stats", "graphics", "grDevices", "utils", "datasets", "methods", "base")

ATTACHING = ("library", "require")
ASSIGNMENTS = ("<-", "<<-", "=")
RIGHT_ASSIGNMENTS = ("->", "->>")


class Kind(StrEnum):
    FOUND = "found"  # resolves to an installed package that exports it
    DEFINED_IN_ANSWER = "defined_in_answer"  # the code defines it itself
    NOT_ATTACHED = "not_attached"  # exists in an installed package, but the code never attaches it
    UNKNOWN_FUNCTION = "unknown_function"  # no installed package has it: a hallucination
    PACKAGE_NOT_INSTALLED = "package_not_installed"  # pkg::f with pkg not installed: cannot be checked
    INTERNAL = "internal"  # pkg:::f, a function the package does not export


@dataclass(frozen=True)
class Call:
    name: str
    package: str | None  # as written: "dplyr" in dplyr::pick(), None in pick()
    internal: bool  # written with ::: (a function the package does not export)
    arguments: tuple[str, ...]  # the named arguments, e.g. ("n",) in head(x, n = 3)
    line: int  # 1-based, in the code given


@dataclass(frozen=True)
class Resolved:
    name: str
    kind: Kind
    package: str | None  # the package it resolves to; None if none does
    call: Call


@cache
def _parser() -> Parser:
    return get_parser("r")


def _text(node: Node) -> str:
    return node.text.decode("utf-8").strip("`")  # `:=` is the name :=


def _nodes(node: Node) -> Iterator[Node]:
    yield node
    for child in node.children:
        yield from _nodes(child)


def _string_or_name(node: Node | None) -> str | None:
    """The package in library(dplyr) or library("dplyr")."""
    if node is None:
        return None
    if node.type == "identifier":
        return _text(node)
    if node.type == "string":
        return "".join(_text(c) for c in node.children if c.type == "string_content") or None
    return None


@dataclass(frozen=True)
class Code:
    """What resolving needs from a piece of code: its calls, what it attaches, what it defines."""

    calls: tuple[Call, ...]
    attached: tuple[str, ...]  # in the order of the library() calls
    defined: frozenset[str]
    parses: bool  # False if some of it did not parse (then only the rest is here)


def read_code(code: str) -> Code:
    tree = _parser().parse(code.encode("utf-8"))
    calls, attached, defined = [], [], set()
    for node in _nodes(tree.root_node):
        if node.type == "binary_operator":
            operator, lhs, rhs = (node.child_by_field_name(f) for f in ("operator", "lhs", "rhs"))
            if operator is None or lhs is None or rhs is None:
                continue
            if operator.type in ASSIGNMENTS and rhs.type == "function_definition" and lhs.type == "identifier":
                defined.add(_text(lhs))
            if operator.type in RIGHT_ASSIGNMENTS and lhs.type == "function_definition" and rhs.type == "identifier":
                defined.add(_text(rhs))
        elif node.type == "function_definition" and (parameters := node.child_by_field_name("parameters")):
            # function(f, x) f(x): a parameter can be a function the caller passes in.
            for parameter in parameters.children:
                name = parameter.child_by_field_name("name")
                if parameter.type == "parameter" and name is not None and _text(name) != "...":
                    defined.add(_text(name))
        elif node.type == "call" and (call := _call(node)) is not None:
            calls.append(call)
            if call.name in ATTACHING and call.package in (None, "base"):
                arguments = node.child_by_field_name("arguments")
                first = next((a for a in arguments.children if a.type == "argument"), None) if arguments else None
                package = _string_or_name(first.child_by_field_name("value") if first else None)
                if package:
                    attached.append(package)
    return Code(tuple(calls), tuple(attached), frozenset(defined), not tree.root_node.has_error)


def _call(node: Node) -> Call | None:
    """A call of a named function, or None for obj$method(), (function(x) x)(1) and the like."""
    function = node.child_by_field_name("function")
    if function is None:
        return None
    if function.type == "identifier":
        package, name, internal = None, _text(function), False
    elif function.type == "namespace_operator":
        lhs, operator, rhs = (function.child_by_field_name(f) for f in ("lhs", "operator", "rhs"))
        if lhs is None or rhs is None or operator is None:
            return None
        package, name, internal = _text(lhs), _text(rhs), operator.type == ":::"
    else:
        return None
    arguments = node.child_by_field_name("arguments")
    named = tuple(
        _text(a.child_by_field_name("name")).strip("\"'")
        for a in (arguments.children if arguments else [])
        if a.type == "argument" and a.child_by_field_name("name") is not None
    )
    return Call(name, package, internal, named, node.start_point[0] + 1)


def resolve(code: str, exports: Mapping[str, AbstractSet[str]]) -> list[Resolved]:
    """Each call in `code`, resolved. `exports`: installed package -> the names it exports."""
    read = read_code(code)
    # The search path: the attached packages, the last one first, then R's default ones.
    search = [p for p in dict.fromkeys(reversed(read.attached)) if p in exports]
    search += [p for p in DEFAULT_PACKAGES if p in exports and p not in search]
    return [_resolve(call, read.defined, search, exports) for call in read.calls]


def _resolve(
    call: Call, defined: AbstractSet[str], search: list[str], exports: Mapping[str, AbstractSet[str]]
) -> Resolved:
    def result(kind: Kind, package: str | None) -> Resolved:
        return Resolved(call.name, kind, package, call)

    if call.package is not None:
        if call.package not in exports:
            return result(Kind.PACKAGE_NOT_INSTALLED, call.package)
        if call.internal:
            return result(Kind.INTERNAL, call.package)
        return result(Kind.FOUND if call.name in exports[call.package] else Kind.UNKNOWN_FUNCTION, call.package)
    if call.name in defined:
        return result(Kind.DEFINED_IN_ANSWER, None)
    for package in search:
        if call.name in exports[package]:
            return result(Kind.FOUND, package)
    elsewhere = sorted(p for p, names in exports.items() if call.name in names)
    if elsewhere:
        return result(Kind.NOT_ATTACHED, elsewhere[0])
    return result(Kind.UNKNOWN_FUNCTION, None)
