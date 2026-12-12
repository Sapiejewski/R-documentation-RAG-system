"""Checking the R code of an answer against the installed signatures (rag/verification/check.py)."""

import unittest

from rag.verification.check import Installed, Problem, Signature, accepts, check, code_of, installed_from_records

INSTALLED = Installed(
    exports={
        "base": frozenset({"c", "library", "mean", "sum"}),
        "stats": frozenset({"filter", "quantile"}),
        "stringr": frozenset({"str_pad", "str_detect", "str_c"}),
        "dplyr": frozenset({"filter", "mutate", "summarise", "n"}),
    },
    signatures={
        ("stringr", "str_pad"): Signature(("string", "width", "side", "pad", "use_width"), dots=False, documented=True),
        ("stringr", "str_detect"): Signature(("string", "pattern", "negate"), dots=False, documented=True),
        ("dplyr", "summarise"): Signature((".data", "...", ".by", ".groups"), dots=True, documented=True),
        ("stringr", "str_c"): Signature((), dots=False, documented=False),  # exported, no Usage
    },
)


def problems(code: str) -> list[tuple[Problem, str]]:
    return [(f.problem, f.function) for f in check(code, INSTALLED)]


class CheckTest(unittest.TestCase):
    def test_correct_code_has_no_problems(self):
        self.assertEqual(problems('library(stringr)\nstr_pad(x, width = 5, pad = "0")'), [])

    def test_a_function_no_package_has_is_a_hallucination(self):
        findings = check("library(dplyr)\ninvoke(f, x)", INSTALLED)
        self.assertEqual([(f.problem, f.function, f.line) for f in findings], [(Problem.UNKNOWN_FUNCTION, "invoke", 2)])
        self.assertTrue(findings[0].problem.is_hallucination)

    def test_an_argument_the_function_does_not_have_is_a_hallucination(self):
        # From the first comparison: str_detect() has no ignore_case (it belongs to regex()).
        findings = check("library(stringr)\nstr_detect(x, 'a', ignore_case = TRUE)", INSTALLED)
        self.assertEqual([(f.problem, f.function) for f in findings], [(Problem.UNKNOWN_ARGUMENT, "str_detect")])
        self.assertIn("its arguments are: string, pattern, negate", findings[0].message)

    def test_a_function_taking_dots_accepts_any_named_argument(self):
        self.assertEqual(problems("library(dplyr)\nsummarise(df, total = sum(x), .by = g)"), [])

    def test_an_unambiguous_abbreviation_is_accepted_as_r_does(self):
        signature = INSTALLED.signatures[("stringr", "str_pad")]
        self.assertTrue(accepts(signature, "wid"))  # width
        self.assertFalse(accepts(signature, "s"))  # string or side: ambiguous, R refuses it
        self.assertFalse(accepts(signature, "padding"))

    def test_without_usage_only_the_existence_is_checked(self):
        self.assertEqual(problems("library(stringr)\nstr_c('a', 'b', sep = '-')"), [])

    def test_a_missing_library_is_its_own_problem_not_a_hallucination(self):
        findings = check("mutate(df, y = 1)", INSTALLED)
        self.assertEqual([(f.problem, f.package) for f in findings], [(Problem.MISSING_LIBRARY, "dplyr")])
        self.assertFalse(findings[0].problem.is_hallucination)

    def test_arguments_are_checked_even_when_the_library_call_is_missing(self):
        self.assertIn((Problem.UNKNOWN_ARGUMENT, "str_pad"), problems("str_pad(x, 5, padding = '0')"))

    def test_a_function_passed_in_as_a_parameter_is_not_a_hallucination(self):
        self.assertEqual(problems("apply_to <- function(f, x) f(x)\napply_to(mean, 1)"), [])

    def test_code_that_does_not_parse_is_reported(self):
        self.assertEqual(problems("mean(c(1, 2)"), [(Problem.SYNTAX, "")])


class CodeOfTest(unittest.TestCase):
    def test_code_blocks_of_a_markdown_answer(self):
        answer = "Use this:\n\n```r\nlibrary(dplyr)\n```\n\nand\n\n```{r}\nmutate(df)\n```\n"
        self.assertEqual(code_of(answer), "library(dplyr)\nmutate(df)")

    def test_console_output_is_not_code(self):
        answer = "```r\nx <- c(1, 2)\nmean(x)\n[1] 1.5\n```"
        self.assertEqual(code_of(answer), "x <- c(1, 2)\nmean(x)")
        self.assertEqual(problems(code_of(answer)), [])

    def test_an_answer_without_code(self):
        self.assertEqual(code_of("Use str_pad()."), "")
        self.assertEqual(check("", INSTALLED), [])


class RecordsTest(unittest.TestCase):
    def test_installed_from_the_stored_records(self):
        records = [
            {"package": "stringr", "name": "str_pad", "arguments": ["string", "width"], "dots": False,
             "method_for": "", "exported": True, "documented": True},
            {"package": "stringr", "name": "print", "arguments": ["x", "..."], "dots": True,
             "method_for": "stringr_view", "exported": False, "documented": True},
            {"package": "stringr", "name": "str_internal", "arguments": ["x"], "dots": False,
             "method_for": "", "exported": False, "documented": True},
        ]  # fmt: skip
        installed = installed_from_records(records)
        self.assertEqual(installed.exports, {"stringr": frozenset({"str_pad"})})
        self.assertEqual(installed.signatures[("stringr", "str_pad")].arguments, ("string", "width"))
        self.assertNotIn(("stringr", "print"), installed.signatures)  # methods go through their generic


class EachProblemOnceTest(unittest.TestCase):
    def test_a_hallucination_repeated_in_the_code_counts_once(self):
        code = "library(stringr)\nstr_case_equal(a, b)\nstr_case_equal(c, d)\nstr_case_equal(e, f)"
        findings = check(code, INSTALLED)
        self.assertEqual([(f.function, f.line) for f in findings], [("str_case_equal", 2)])


class SimilarNamesTest(unittest.TestCase):
    def test_an_unknown_function_comes_with_the_existing_ones_closest_to_it(self):
        installed = Installed(exports={"base": frozenset({"library"}), "stringr": frozenset({"str_equal", "str_pad"})})
        findings = check("library(stringr)\nstr_case_equal(a, b)", installed)
        self.assertIn("Similar functions that exist: `str_equal()`.", findings[0].message)

    def test_nothing_similar_means_no_suggestion(self):
        findings = check("library(stringr)\nfrobnicate(x)", INSTALLED)
        self.assertNotIn("Similar", findings[0].message)


class WhereSuggestionsComeFromTest(unittest.TestCase):
    def test_suggestions_include_r_default_packages_as_r_would_search_them(self):
        installed = Installed(exports={"base": frozenset({"library", "anyDuplicated"}), "dplyr": frozenset({"mutate"})})
        findings = check("library(dplyr)\nany_duplicated(x)", installed)
        self.assertIn("`anyDuplicated()`", findings[0].message)

    def test_a_missing_library_says_what_to_do(self):
        installed = Installed(exports={"base": frozenset({"library"}), "dplyr": frozenset({"reframe"})})
        self.assertTrue(check("reframe(df)", installed)[0].message.startswith("Add `library(dplyr)` at the start"))


if __name__ == "__main__":
    unittest.main()
