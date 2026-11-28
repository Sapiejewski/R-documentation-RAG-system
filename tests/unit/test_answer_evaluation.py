"""Comparing answers with and without RAG (rag/evaluation/answers): grading, the loop, the report,
and the question set in eval/answers/."""

import unittest
from pathlib import Path

import pytest

from rag.evaluation.answers import compare, grade, load_answer_cases, mentions_in, summary, table, to_record
from rag.generation.answer import Answer
from rag.retrieval.vector_store import Hit
from rag.schemas import AnswerCase
from rag.services.ollama import Generation

REPO = Path(__file__).resolve().parents[2]

CASE = AnswerCase(
    package="dplyr", since="1.1.0", question="Columns inside mutate()?", docs=["pick"], mentions=["pick("]
)


def reply(text: str, *topics: str) -> Answer:
    """An answer as answer() returns it; `topics`: the retrieved chunks (with RAG), best first."""
    hits = tuple(Hit(t, 1.0, {"topic": t, "aliases": [t], "package": "dplyr"}) for t in topics)
    return Answer("q", text, bool(topics), tuple(f"dplyr::{t}" for t in topics), hits, 0.1, Generation(text, 10, 1.0))


class MentionsTest(unittest.TestCase):
    def test_a_mention_is_found_only_as_a_whole_name(self):
        self.assertEqual(mentions_in("df |> mutate(m = f(pick(a, b)))", ["pick("]), ("pick(",))
        self.assertEqual(mentions_in("use repick(a)", ["pick("]), ())
        self.assertEqual(mentions_in("let(x = 1)", ["let("]), ("let(",))
        self.assertEqual(mentions_in("outlet(x = 1)", ["let("]), ())

    def test_an_argument_name_is_not_found_inside_a_longer_name(self):
        self.assertEqual(mentions_in("summarise(n = n(), .by = g)", [".by"]), (".by",))
        self.assertEqual(mentions_in("x.by or .byte", [".by"]), ())
        self.assertEqual(mentions_in("ignore_case = TRUE", ["ignore_case"]), ("ignore_case",))
        self.assertEqual(mentions_in("x %notin% y", ["%notin%"]), ("%notin%",))

    def test_only_what_is_found_is_returned(self):
        self.assertEqual(mentions_in("req_retry(req)", ["req_retry(", "max_tries"]), ("req_retry(",))


class GradeTest(unittest.TestCase):
    def test_correct_needs_every_mention(self):
        both = AnswerCase(**{**CASE.model_dump(), "mentions": ["join_by(", "between("]})
        self.assertTrue(grade(both, reply("join_by(between(d, s, e))")).correct)
        self.assertFalse(grade(both, reply("join_by(d >= s)")).correct)

    def test_retrieval_rank_of_the_first_page_that_answers(self):
        self.assertEqual(grade(CASE, reply("x", "across", "pick")).retrieval_rank, 2)
        self.assertIsNone(grade(CASE, reply("x", "across")).retrieval_rank)  # missed
        self.assertIsNone(grade(CASE, reply("x")).retrieval_rank)  # without RAG: nothing retrieved


class CompareTest(unittest.TestCase):
    def setUp(self):
        def ask(question: str, use_rag: bool) -> Answer:
            self.asked.append((question, use_rag))
            return reply("Use pick(a, b).", "pick") if use_rag else reply("Use across(a:b).")

        self.asked: list[tuple[str, bool]] = []
        self.results = compare([CASE, CASE], ask)

    def test_every_question_is_asked_with_and_without_rag(self):
        self.assertEqual(self.asked, [(CASE.question, True), (CASE.question, False)] * 2)

    def test_summary_gives_the_share_of_correct_answers_per_mode(self):
        s = summary(self.results)
        self.assertEqual((s["questions"], s["correct_with_rag"], s["correct_without_rag"]), (2, 1.0, 0.0))
        self.assertEqual(s["docs_retrieved"], 1.0)
        self.assertAlmostEqual(s["seconds_per_answer_with_rag"], 1.1)

    def test_the_record_keeps_every_answer_for_reading(self):
        record = to_record(self.results)[0]
        self.assertEqual(record["question"], CASE.question)
        self.assertEqual(record["with_rag"]["text"], "Use pick(a, b).")
        self.assertEqual(record["with_rag"]["sources"], ["dplyr::pick"])
        self.assertFalse(record["without_rag"]["correct"])

    def test_the_table_has_a_row_per_question(self):
        lines = table(self.results).splitlines()
        self.assertEqual(len(lines), 2 + 2)
        self.assertIn("| 1 | dplyr | `pick(` (1.1.0) | no | yes | #1 |", lines)


class HallucinationMeasureTest(unittest.TestCase):
    """What `compare` must report once answers are checked against the signatures (M3)."""

    @pytest.mark.xfail(reason="OPEN (M3): compare reports a missing library() apart from hallucinations")
    def test_a_missing_library_call_is_reported_apart_from_hallucinations(self):
        # "mutate(df, y = 1)" without library(dplyr): the function exists, but the code would fail
        # as is. It is its own number, not a hallucination (docs/design/verification.md).
        s = summary(self.results_of("Use mutate(df, y = 1)."))
        self.assertEqual((s["answers_with_hallucination"], s["answers_missing_library"]), (0.0, 1.0))

    @pytest.mark.xfail(reason="OPEN (M3): compare reports unknown functions and arguments")
    def test_an_unknown_function_is_a_hallucination(self):
        s = summary(self.results_of("library(dplyr)\ninvoke(f, x)"))
        self.assertEqual(s["answers_with_hallucination"], 1.0)

    def results_of(self, text: str):
        return compare([CASE], lambda question, use_rag: reply(text, "pick") if use_rag else reply(text))


class QuestionSetTest(unittest.TestCase):
    def test_the_question_sets_are_valid(self):
        paths = sorted((REPO / "eval" / "answers").glob("*.json"))
        self.assertTrue(paths)
        for path in paths:
            cases = load_answer_cases(path)  # raises on a missing field or an empty list
            self.assertEqual(len({c.question for c in cases}), len(cases), f"{path.name}: a question repeats")

    def test_a_missing_question_set_is_a_clear_error(self):
        with self.assertRaises(FileNotFoundError):
            load_answer_cases(REPO / "eval" / "answers" / "nope.json")


if __name__ == "__main__":
    unittest.main()
