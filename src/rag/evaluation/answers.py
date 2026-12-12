"""Compare answers with and without RAG, and with and without verification, on a question set
(eval/answers/*.json).

Four modes, two independent aids (MODES):

                    no verification      verification (rag/verification/loop.py)
    without RAG     without_rag          without_rag_verified
    with RAG        with_rag             with_rag_verified

The same model and question in each; RAG adds the documentation to the prompt, verification gives
the problems found in the answer's code back to the model to correct. A verified mode starts from
the same first answer as its unverified one, so the two differ only by the corrections. For each
answer we record:

    correct    the answer contains every required piece of code (`mentions`), e.g. "pick(";
               a proxy, checked automatically -- the full answers are saved to be read
    retrieved  with RAG: the rank of the first chunk from a help page that answers the question
               (`docs`), so a wrong answer can be told apart: retrieval missed it, or the model
               had the right page and still answered wrong
    findings   the R code of the answer checked against the installed signatures
               (rag/verification): hallucinated functions and arguments, a missing library(),
               code that does not parse -- counted separately, since only the first two are
               hallucinations
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import TypeAdapter

from rag.evaluation.retrieval import rank_of_first_relevant
from rag.generation.answer import Answer
from rag.schemas import AnswerCase
from rag.verification.check import Finding, Installed, Problem, check, code_of
from rag.verification.loop import Verified

MODES = ("without_rag", "with_rag", "without_rag_verified", "with_rag_verified")


def load_answer_cases(path: Path) -> list[AnswerCase]:
    if not path.is_file():
        raise FileNotFoundError(f"Question set {path} not found.")
    return TypeAdapter(list[AnswerCase]).validate_json(path.read_bytes())


def mentions_in(text: str, mentions: Sequence[str]) -> tuple[str, ...]:
    """The required pieces of code found in `text`, each as a whole name: "let(" is found in
    "let(x = 1)" but not in "outlet(", ".by" not in "x.by" nor in ".byte"."""

    def pattern(mention: str) -> str:
        whole = rf"(?<![\w.]){re.escape(mention)}"  # nothing name-like right before it
        ends_in_name = mention[-1].isalnum() or mention[-1] in "._"
        return whole + r"(?![\w.])" if ends_in_name else whole  # and, for a name, nothing after

    return tuple(m for m in mentions if re.search(pattern(m), text))


@dataclass(frozen=True)
class Graded:
    answer: Answer
    found: tuple[str, ...]  # which of the case's `mentions` the answer contains
    correct: bool  # all of them
    retrieval_rank: int | None  # with RAG: rank of the first chunk from a `docs` page; else None
    findings: tuple[Finding, ...] = ()  # its R code checked against the installed signatures
    corrections: int = 0  # verified modes: how many times the model was asked to correct it

    @property
    def hallucinations(self) -> int:
        return sum(f.problem.is_hallucination for f in self.findings)

    def has(self, problem: Problem) -> bool:
        return any(f.problem == problem for f in self.findings)


def grade(case: AnswerCase, answer: Answer, installed: Installed | None = None, corrections: int = 0) -> Graded:
    """`installed`: what to check the answer's code against; None: not checked."""
    found = mentions_in(answer.text, case.mentions)
    rank = rank_of_first_relevant(list(answer.hits), tuple(case.docs)) if answer.used_rag else None
    findings = tuple(check(code_of(answer.text), installed)) if installed is not None else ()
    return Graded(answer, found, len(found) == len(case.mentions), rank, findings, corrections)


@dataclass(frozen=True)
class Comparison:
    case: AnswerCase
    modes: dict[str, Graded]  # mode (see MODES) -> its graded answer

    @property
    def with_rag(self) -> Graded:
        return self.modes["with_rag"]

    @property
    def without_rag(self) -> Graded:
        return self.modes["without_rag"]


def compare(
    cases: Sequence[AnswerCase],
    ask: Callable[[str, bool], Answer],
    installed: Installed | None = None,
    progress: Callable[[int, Comparison], None] = lambda i, c: None,
    verify: Callable[[Answer], Verified] | None = None,
) -> list[Comparison]:
    """Ask every question with and without RAG. `ask(question, use_rag)` answers one;
    `installed`: what the code of the answers is checked against (None: not checked); `verify`:
    the verification loop, which adds the two verified modes (None: only the first two)."""
    results = []
    for i, case in enumerate(cases, start=1):
        first = {"with_rag": ask(case.question, True), "without_rag": ask(case.question, False)}
        modes = {mode: grade(case, answer, installed) for mode, answer in first.items()}
        if verify is not None:
            for mode, answer in first.items():
                verified = verify(answer)
                modes[f"{mode}_verified"] = grade(case, verified.answer, installed, verified.corrections)
        result = Comparison(case, {mode: modes[mode] for mode in MODES if mode in modes})
        progress(i, result)
        results.append(result)
    return results


def share(flags: Sequence[bool]) -> float:
    return sum(flags) / len(flags) if flags else 0.0


def summary(results: Sequence[Comparison]) -> dict:
    """The numbers of a run: share of correct answers per mode, retrieval, time per answer."""

    def mean_seconds(graded: Sequence[Graded]) -> float:
        return sum(g.answer.retrieval_seconds + g.answer.generation.seconds for g in graded) / max(len(graded), 1)

    names = [m for m in MODES if results and m in results[0].modes]
    modes = {mode: [r.modes[mode] for r in results] for mode in names}
    numbers: dict = {"questions": len(results), "modes": names}
    for mode, graded in modes.items():
        numbers |= {
            f"correct_{mode}": share([g.correct for g in graded]),
            f"hallucinating_{mode}": share([g.hallucinations > 0 for g in graded]),
            f"hallucinations_per_answer_{mode}": sum(g.hallucinations for g in graded) / max(len(graded), 1),
            f"missing_library_{mode}": share([g.has(Problem.MISSING_LIBRARY) for g in graded]),
            f"unparsable_{mode}": share([g.has(Problem.SYNTAX) for g in graded]),
            f"seconds_per_answer_{mode}": mean_seconds(graded),
            f"corrections_per_answer_{mode}": sum(g.corrections for g in graded) / max(len(graded), 1),
        }
    numbers["docs_retrieved"] = share([g.retrieval_rank is not None for g in modes["with_rag"]])
    return numbers


def to_record(results: Sequence[Comparison]) -> list[dict]:
    """Everything about every answer, for results/*.json: to be read, and judged by hand."""

    def graded(g: Graded) -> dict:
        a = g.answer
        return {
            "correct": g.correct,
            "found": list(g.found),
            "retrieval_rank": g.retrieval_rank,
            "sources": list(a.sources),
            "seconds": round(a.retrieval_seconds + a.generation.seconds, 2),
            "tokens": a.generation.tokens,
            "corrections": g.corrections,
            "findings": [
                {
                    "problem": f.problem.value,
                    "function": f.function,
                    "package": f.package,
                    "line": f.line,
                    "message": f.message,
                }
                for f in g.findings
            ],
            "text": a.text,
        }

    return [r.case.model_dump() | {mode: graded(g) for mode, g in r.modes.items()} for r in results]


SHORT = {"without_rag": "plain", "with_rag": "RAG", "without_rag_verified": "plain+V", "with_rag_verified": "RAG+V"}


def table(results: Sequence[Comparison]) -> str:
    """A Markdown table: one row per question; for each mode (plain, RAG, +V = verified) whether the
    answer has the required code, and its hallucinations (unknown functions and arguments); the
    docs column is the retrieval rank."""
    names = [m for m in MODES if results and m in results[0].modes]
    mark = {True: "yes", False: "no"}
    header = ["#", "package", "asks about (since)"]
    header += [f"correct {SHORT[m]}" for m in names] + [f"halluc. {SHORT[m]}" for m in names] + ["docs retrieved"]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for i, r in enumerate(results, start=1):
        rank = r.with_rag.retrieval_rank
        cells = [str(i), r.case.package, f"`{'`, `'.join(r.case.mentions)}` ({r.case.since})"]
        cells += [mark[r.modes[m].correct] for m in names] + [str(r.modes[m].hallucinations) for m in names]
        cells.append(f"#{rank}" if rank else "missed")
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)
