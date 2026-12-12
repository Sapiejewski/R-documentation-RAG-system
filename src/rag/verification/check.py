"""Checking the R code of an answer against the installed versions: levels 1-3 of
docs/design/verification.md (syntax, calls, do they exist with these arguments).

Each problem is structured -- what, where, what exists instead -- so it can be counted (`rag
compare`) and given back to the model as a correction (the loop, later).
"""

import difflib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from rag.retrieval.vector_store import VectorStore
from rag.verification.calls import DEFAULT_PACKAGES, Kind, read_code, resolve

# A fenced code block of a Markdown answer: ```r, ```R, ```{r} or a bare ```.
_BLOCK = re.compile(r"```[ \t]*(?:\{?[rR]\}?)?[ \t]*\n(.*?)```", re.DOTALL)
# Console output pasted into a code block, e.g. "[1] 1 2 3": printed results, not code.
_OUTPUT = re.compile(r"^\s*\[\d+\]")


class Problem(StrEnum):
    UNKNOWN_FUNCTION = "unknown_function"  # a hallucination
    UNKNOWN_ARGUMENT = "unknown_argument"  # a hallucination
    MISSING_LIBRARY = "missing_library"  # exists, but the code never attaches its package
    SYNTAX = "syntax"  # some of the code does not parse

    @property
    def is_hallucination(self) -> bool:
        return self in (Problem.UNKNOWN_FUNCTION, Problem.UNKNOWN_ARGUMENT)


@dataclass(frozen=True)
class Signature:
    arguments: tuple[str, ...]
    dots: bool  # takes ..., so any named argument is allowed
    documented: bool  # False: only known to exist (no Usage entry), so its arguments are not checked


@dataclass(frozen=True)
class Installed:
    """What the checks compare against: what each installed package exports, and the signatures."""

    exports: Mapping[str, frozenset[str]]
    signatures: Mapping[tuple[str, str], Signature] = field(default_factory=dict)  # (package, function)


@dataclass(frozen=True)
class Finding:
    problem: Problem
    function: str
    package: str | None
    line: int
    message: str  # for a person, and for the model when it is asked to correct its answer


def code_of(answer: str) -> str:
    """The R code of a Markdown answer: its code blocks, without pasted console output."""
    blocks = _BLOCK.findall(answer)
    lines = [line for block in blocks for line in block.splitlines() if not _OUTPUT.match(line)]
    return "\n".join(lines)


def accepts(signature: Signature, argument: str) -> bool:
    """Would R accept this named argument? Exactly, or as an unambiguous abbreviation (R matches
    partial names: `wid = 5` is `width = 5`), or anything if the function takes `...`."""
    if signature.dots or argument in signature.arguments:
        return True
    return len([a for a in signature.arguments if a.startswith(argument)]) == 1


def similar_names(name: str, installed: Installed, packages: Iterable[str]) -> list[str]:
    """Existing functions whose names are closest to `name`, from `packages` (those the code
    attaches or names) and R's default packages -- where R itself would look -- or from every
    installed package if the code attaches none: `str_case_equal` -> `str_equal`,
    `any_duplicated` -> `anyDuplicated` (base). What a correction needs: not only what is wrong,
    but what exists instead."""
    named = [p for p in packages if p in installed.exports]
    wanted = [*named, *(p for p in DEFAULT_PACKAGES if p in installed.exports)] if named else list(installed.exports)
    candidates = sorted({f for p in wanted for f in installed.exports[p]})
    return difflib.get_close_matches(name, candidates, n=3, cutoff=0.7)


def check(code: str, installed: Installed) -> list[Finding]:
    """Every problem of the code, each once: str_case_equal() called five times is one
    hallucinated function (the first line it appears on is kept)."""
    findings = []
    if code.strip() and not read_code(code).parses:
        findings.append(Finding(Problem.SYNTAX, "", None, 0, "Some of the R code does not parse."))
    attached = read_code(code).attached
    for r in resolve(code, installed.exports):
        if r.kind == Kind.UNKNOWN_FUNCTION:
            where = f"package {r.package}" if r.package else "any installed package"
            similar = similar_names(r.name, installed, [r.package] if r.package else attached)
            instead = f" Similar functions that exist: {', '.join(f'`{n}()`' for n in similar)}." if similar else ""
            findings.append(Finding(Problem.UNKNOWN_FUNCTION, r.name, r.package, r.call.line,
                                    f"`{r.name}()` does not exist in {where}.{instead}"))  # fmt: skip
        elif r.kind == Kind.NOT_ATTACHED:
            findings.append(Finding(Problem.MISSING_LIBRARY, r.name, r.package, r.call.line,
                                    f"Add `library({r.package})` at the start of the code: `{r.name}()` is in {r.package}, "
                                    "which the code never attaches."))  # fmt: skip
        if r.kind in (Kind.FOUND, Kind.NOT_ATTACHED) and r.package:
            signature = installed.signatures.get((r.package, r.name))
            if signature is None or not signature.documented:
                continue
            for argument in r.call.arguments:
                if not accepts(signature, argument):
                    findings.append(Finding(Problem.UNKNOWN_ARGUMENT, r.name, r.package, r.call.line,
                                            f"`{r.package}::{r.name}()` has no argument `{argument}`; "
                                            f"its arguments are: {', '.join(signature.arguments)}."))  # fmt: skip
    once = {}
    for f in findings:
        once.setdefault(f.message, f)
    return list(once.values())


def installed_from_records(records: Iterable[Mapping]) -> Installed:
    """`Installed` from the stored signature records (payloads of `<name>_signatures`)."""
    exports: dict[str, set[str]] = {}
    signatures: dict[tuple[str, str], Signature] = {}
    for r in records:
        if r.get("method_for"):
            continue  # a method is called through its generic
        if r["exported"]:
            exports.setdefault(r["package"], set()).add(r["name"])
        signatures[(r["package"], r["name"])] = Signature(tuple(r["arguments"]), r["dots"], r["documented"])
    return Installed({p: frozenset(n) for p, n in exports.items()}, signatures)


def load_installed(signatures: VectorStore, packages: Iterable[str]) -> Installed:
    """The active signatures of these packages, from the index."""
    points = signatures.find({"active": True}, "package", sorted(set(packages)))
    return installed_from_records(p.payload for p in points)
