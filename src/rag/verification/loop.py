"""The verification loop (M3): check the R code of an answer against the installed versions and,
if there are problems, give them back to the model to correct -- at most `max_corrections` times.

    answer -> check -> problems? -> "your code has these problems: ..." -> answer again -> check ...

The model gets the same prompt as before (with or without the documentation), its own answer, and
the problems as `check` worded them: what is wrong and what exists instead. The answer kept is the
attempt with the fewest problems; a correction replaces the answer only if it is better, so the
loop cannot make an answer worse. Every attempt is kept, with its time: the loop's cost is a result.
"""

import logging
from dataclasses import dataclass, replace
from typing import Protocol

from rag.generation.answer import Answer, build_prompt
from rag.services.ollama import Generation
from rag.verification.check import Finding, Installed, check, code_of

log = logging.getLogger(__name__)

MAX_CORRECTIONS = 2

CORRECTION = """{prompt} {answer}

The R code of this answer was checked against the R packages installed on the user's computer. \
It has these problems:
{problems}

Write the whole answer again with these problems corrected, keeping everything else.
Corrected answer:"""


class LLM(Protocol):
    def generate(self, prompt: str) -> Generation: ...


@dataclass(frozen=True)
class Attempt:
    text: str
    findings: tuple[Finding, ...]
    generation: Generation


@dataclass(frozen=True)
class Verified:
    answer: Answer  # the best attempt's text; tokens and seconds of every attempt together
    attempts: tuple[Attempt, ...]  # the first answer, then each correction

    @property
    def corrections(self) -> int:
        return len(self.attempts) - 1


def correction_prompt(first: Answer, attempt: Attempt) -> str:
    prompt = build_prompt(first.question, first.hits if first.used_rag else None)
    problems = "\n".join(f"- {f.message}" for f in attempt.findings)
    return CORRECTION.format(prompt=prompt, answer=attempt.text, problems=problems)


def verify(first: Answer, *, llm: LLM, installed: Installed, max_corrections: int = MAX_CORRECTIONS) -> Verified:
    """Check `first` and correct it while its code has problems, at most `max_corrections` times."""
    attempts = [Attempt(first.text, tuple(check(code_of(first.text), installed)), first.generation)]
    while attempts[-1].findings and len(attempts) <= max_corrections:
        generation = llm.generate(correction_prompt(first, attempts[-1]))
        attempts.append(Attempt(generation.text, tuple(check(code_of(generation.text), installed)), generation))

    best = min(attempts, key=lambda a: len(a.findings))  # the earliest of equals: no change without a gain
    total = Generation(
        text=best.text,
        tokens=sum(a.generation.tokens for a in attempts),
        seconds=sum(a.generation.seconds for a in attempts),
    )
    if len(attempts) > 1:
        log.info(
            "verify (%s): %d problems -> %d after %d corrections; %.1fs extra",
            "with RAG" if first.used_rag else "without RAG", len(attempts[0].findings), len(best.findings),
            len(attempts) - 1, total.seconds - first.generation.seconds,
        )  # fmt: skip
    return Verified(replace(first, text=best.text, generation=total), tuple(attempts))
