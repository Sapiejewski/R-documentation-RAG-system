"""The verification loop (rag/verification/loop.py): the model corrects what the check finds."""

import unittest

from rag.evaluation.answers import MODES, compare, summary, table, to_record
from rag.generation.answer import Answer
from rag.retrieval.vector_store import Hit
from rag.schemas import AnswerCase
from rag.services.ollama import Generation
from rag.verification.check import Installed, Signature
from rag.verification.loop import correction_prompt, verify

INSTALLED = Installed(
    exports={"base": frozenset({"library", "c"}), "stringr": frozenset({"str_detect", "regex"})},
    signatures={("stringr", "str_detect"): Signature(("string", "pattern", "negate"), dots=False, documented=True)},
)
WRONG = '```r\nlibrary(stringr)\nstr_detect(x, "a", ignore_case = TRUE)\n```'
RIGHT = '```r\nlibrary(stringr)\nstr_detect(x, regex("a", ignore_case = TRUE))\n```'
WORSE = '```r\nlibrary(stringr)\nstr_detect(x, "a", ignore_case = TRUE)\nstr_case_equal(a, b)\n```'


class ScriptedLLM:
    """Answers the correction prompts with the given texts, in order, and keeps every prompt."""

    def __init__(self, *texts: str) -> None:
        self.texts = list(texts)
        self.prompts: list[str] = []

    def generate(self, prompt: str) -> Generation:
        self.prompts.append(prompt)
        return Generation(self.texts.pop(0), tokens=10, seconds=1.0)


def first_answer(text: str, *topics: str) -> Answer:
    hits = tuple(
        Hit(t, 1.0, {"topic": t, "package": "stringr", "version": "1.5.2", "text": f"doc of {t}"}) for t in topics
    )
    return Answer("How do I match ignoring case?", text, bool(topics), (), hits, 0.1, Generation(text, 20, 2.0))


class LoopTest(unittest.TestCase):
    def test_an_answer_without_problems_is_left_alone(self):
        llm = ScriptedLLM()
        verified = verify(first_answer(RIGHT), llm=llm, installed=INSTALLED)
        self.assertEqual((verified.corrections, verified.answer.text, llm.prompts), (0, RIGHT, []))

    def test_the_model_gets_the_problem_and_corrects_it(self):
        llm = ScriptedLLM(RIGHT)
        verified = verify(first_answer(WRONG), llm=llm, installed=INSTALLED)

        self.assertEqual((verified.corrections, verified.answer.text), (1, RIGHT))
        prompt = llm.prompts[0]
        self.assertIn("How do I match ignoring case?", prompt)  # the same question
        self.assertIn(WRONG, prompt)  # its own answer
        self.assertIn("has no argument `ignore_case`; its arguments are: string, pattern, negate", prompt)
        self.assertEqual([len(a.findings) for a in verified.attempts], [1, 0])

    def test_with_rag_the_correction_keeps_the_documentation(self):
        first = first_answer(WRONG, "str_detect")
        prompt = correction_prompt(first, verify(first, llm=ScriptedLLM(RIGHT), installed=INSTALLED).attempts[0])
        self.assertIn("doc of str_detect", prompt)

    def test_it_stops_after_two_corrections(self):
        llm = ScriptedLLM(WRONG, WRONG, RIGHT)
        verified = verify(first_answer(WRONG), llm=llm, installed=INSTALLED)
        self.assertEqual((verified.corrections, len(llm.prompts)), (2, 2))
        self.assertEqual(llm.texts, [RIGHT])  # never asked for the third

    def test_a_worse_correction_does_not_replace_the_answer(self):
        verified = verify(first_answer(WRONG), llm=ScriptedLLM(WORSE, WORSE), installed=INSTALLED)
        self.assertEqual(verified.answer.text, WRONG)  # 1 problem beats 2

    def test_the_cost_of_every_attempt_is_counted(self):
        verified = verify(first_answer(WRONG), llm=ScriptedLLM(RIGHT), installed=INSTALLED)
        self.assertEqual((verified.answer.generation.tokens, verified.answer.generation.seconds), (30, 3.0))


class FourModesTest(unittest.TestCase):
    CASE = AnswerCase(package="stringr", since="1.5.0", question="q", docs=["str_detect"], mentions=["regex("])

    def setUp(self):
        self.asked: list[bool] = []

        def ask(question: str, use_rag: bool) -> Answer:
            self.asked.append(use_rag)
            return first_answer(RIGHT if use_rag else WRONG, *(["str_detect"] if use_rag else []))

        def verified(first: Answer):
            return verify(first, llm=ScriptedLLM(RIGHT), installed=INSTALLED)

        self.results = compare([self.CASE], ask, INSTALLED, verify=verified)

    def test_verified_modes_start_from_the_same_first_answers(self):
        self.assertEqual(sorted(self.asked), [False, True])  # two first answers for four modes
        self.assertEqual(list(self.results[0].modes), list(MODES))

    def test_verification_corrects_the_plain_answer(self):
        s = summary(self.results)
        self.assertEqual((s["hallucinating_without_rag"], s["hallucinating_without_rag_verified"]), (1.0, 0.0))
        self.assertEqual((s["correct_without_rag"], s["correct_without_rag_verified"]), (0.0, 1.0))
        self.assertEqual(
            (s["corrections_per_answer_without_rag_verified"], s["corrections_per_answer_with_rag_verified"]),
            (1.0, 0.0),
        )

    def test_record_and_table_show_every_mode(self):
        record = to_record(self.results)[0]
        self.assertEqual(record["without_rag_verified"]["corrections"], 1)
        header = table(self.results).splitlines()[0]
        for name in ("correct plain", "correct RAG", "correct plain+V", "correct RAG+V", "halluc. RAG+V"):
            self.assertIn(name, header)


if __name__ == "__main__":
    unittest.main()
