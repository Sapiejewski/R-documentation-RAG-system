"""Reproducible answers from the real model (ADR 31): the evidence that the workaround works.

Ollama keeps the beginning of the previous prompt and does not compute it again, so a prompt that
starts like the one before is computed differently and can get a different answer, even with
temperature 0 and a fixed seed. `OllamaLLM(reproducible=True)` first sends a short prompt sharing
nothing with ours, so every answer is computed from scratch.

These tests need the real model (a fake one cannot show how Ollama computes), so they belong to
e2e: `make up`, then `make test-e2e`. About four minutes on a CPU. They check both sides:

    the problem    without the workaround, the same prompt right after itself gets another answer
                   (if this ever stops failing, the workaround may have become unnecessary)
    the fix        with it, the same answer whatever came before, and whatever the order of questions
"""

import unittest

from rag.config import Settings
from rag.generation.answer import build_prompt
from rag.services.http import ServiceError, request_json
from rag.services.ollama import OllamaLLM

# The prompt whose answer changed in the experiment of ADR 31.
QUESTION = (
    "In dplyr, how do I summarise per group in a single summarise() call, without group_by() before it "
    "and ungroup() after it?"
)
SAME_BEGINNING = "What does the R function mean() do?"  # the same instructions, so the same first tokens
OTHER = "In stringr, how do I pad a string with zeros?"


class ReproducibilityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        settings = Settings.from_env()
        try:
            request_json("GET", f"{settings.ollama_url}/api/tags", timeout=3)
        except ServiceError:
            raise AssertionError("Ollama is not running: make up") from None
        cls.plain = OllamaLLM(settings.ollama_url, settings.llm_model)
        cls.reproducible = OllamaLLM(settings.ollama_url, settings.llm_model, reproducible=True)
        cls.prompt = build_prompt(QUESTION, None)

    def test_without_the_workaround_what_came_before_changes_the_answer(self):
        self.plain.generate("Name three colours.")  # nothing reusable before the first answer
        first = self.plain.generate(self.prompt).text
        right_after_itself = self.plain.generate(self.prompt).text
        self.assertNotEqual(
            first, right_after_itself,
            "the same prompt gave the same answer right after itself: Ollama may no longer reuse the "
            "previous prompt, and the reset of ADR 31 may be unnecessary",
        )  # fmt: skip

    def test_with_the_workaround_the_answer_is_the_same_whatever_came_before(self):
        reference = self.reproducible.generate(self.prompt).text
        self.assertEqual(self.reproducible.generate(self.prompt).text, reference, "right after itself")
        self.reproducible.generate(build_prompt(SAME_BEGINNING, None))
        self.assertEqual(self.reproducible.generate(self.prompt).text, reference, "after the same beginning")

    def test_a_freshly_loaded_model_answers_the_same_after_a_different_history(self):
        # A model that has served other requests can answer a little differently from a fresh one,
        # even with the reset; so a reproducible run starts from a fresh model. Two fresh starts with
        # different requests before them give the same answer.
        self.reproducible.unload()
        reference = self.reproducible.generate(self.prompt).text
        for other in (OTHER, SAME_BEGINNING, OTHER):
            self.reproducible.generate(build_prompt(other, None))
        self.reproducible.unload()
        self.assertEqual(self.reproducible.generate(self.prompt).text, reference)

    def test_with_the_workaround_the_order_of_questions_does_not_matter(self):
        questions = [build_prompt(QUESTION, None), build_prompt(OTHER, None)]
        forward = [self.reproducible.generate(p).text for p in questions]
        backward = [self.reproducible.generate(p).text for p in reversed(questions)]
        self.assertEqual(forward, list(reversed(backward)))


if __name__ == "__main__":
    unittest.main()
