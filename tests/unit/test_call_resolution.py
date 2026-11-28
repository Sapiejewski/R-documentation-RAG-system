"""Which function a call in an answer means: the cases the resolver (M3) must get right.

Answers call functions without their package (`summarise(...)`, never `dplyr::summarise(...)`:
all 171 calls in the first comparison were bare), so checking them against the installed versions
means resolving each call the way R does: the packages attached with library() (the last one
first), then R's default packages; masking; functions the answer defines itself. A function that
does not exist must be told apart from one that exists but needs a library() call the answer left
out. Design: docs/design/verification.md, "Resolving a bare call".

The resolver does not exist yet, so these tests are marked xfail: they run, fail, and are listed
at the end of every test run as open. When it is written (it takes the code of an answer and the
exported functions of the installed packages, and gives, for each call, its kind and the package
it resolves to), they pass, and the xfail mark must go (strict: a passing xfail is an error).
"""

import unittest

import pytest

# Installed packages and what they export (a small stand-in for the signatures in the index).
INSTALLED = {
    "base": {"c", "mean", "sum", "function", "library", "require", "lapply", "print"},
    "stats": {"filter", "lm", "quantile", "rnorm"},
    "utils": {"head"},
    "dplyr": {"filter", "mutate", "pick", "summarise", "n", "across", "select"},
    "data.table": {"data.table", "fifelse", "fcase"},
}

# (code of an answer, the call checked, expected kind, the package it resolves to)
CASES = [
    # explicit package
    ("dplyr::pick(a, b)", "pick", "found", "dplyr"),
    ("dplyr::invoke(f)", "invoke", "unknown_function", "dplyr"),
    ("tidyr::pivot_longer(df)", "pivot_longer", "package_not_installed", "tidyr"),
    # defined in the answer itself
    ("my_func <- function(df) df\nmy_func(x)", "my_func", "defined_in_answer", None),
    # attached by the answer
    ("library(dplyr)\npick(a, b)", "pick", "found", "dplyr"),
    ('library("dplyr")\npick(a, b)', "pick", "found", "dplyr"),
    # base R, attached by default
    ("quantile(x, 0.5)", "quantile", "found", "stats"),
    ("mean(x)", "mean", "found", "base"),
    # masking: the package attached last wins, as in R
    ("library(dplyr)\nfilter(df, x > 1)", "filter", "found", "dplyr"),
    ("filter(x, rep(1, 3))", "filter", "found", "stats"),
    # installed, but the answer forgot library(): exists, would fail as is -- not a hallucination
    ("mutate(df, y = 1)", "mutate", "not_attached", "dplyr"),
    # in no installed package: a hallucination
    ("library(dplyr)\ninvoke(f, x)", "invoke", "unknown_function", None),
    # internal function
    ("dplyr:::dplyr_internal()", "dplyr_internal", "internal", "dplyr"),
]

# Not plain calls of a named function: not checked at all.
NOT_CHECKED = ["obj$method(1)", "(function(x) x)(1)", "lapply(x, mean)  # mean: passed, not called"]


@pytest.mark.xfail(reason="OPEN (M3): resolving bare calls in answers -- docs/design/verification.md")
class CallResolutionTest(unittest.TestCase):
    def test_each_call_resolves_as_r_would(self):
        from rag.verification.calls import resolve  # does not exist yet

        for code, call, kind, package in CASES:
            with self.subTest(code=code):
                resolved = {r.name: r for r in resolve(code, INSTALLED)}
                self.assertEqual((resolved[call].kind, resolved[call].package), (kind, package))

    def test_what_is_not_a_plain_call_is_not_checked(self):
        from rag.verification.calls import resolve

        self.assertEqual([r.name for r in resolve(NOT_CHECKED[0], INSTALLED)], [])
        self.assertEqual([r.name for r in resolve(NOT_CHECKED[1], INSTALLED)], [])
        self.assertEqual([r.name for r in resolve(NOT_CHECKED[2], INSTALLED)], ["lapply"])


if __name__ == "__main__":
    unittest.main()
