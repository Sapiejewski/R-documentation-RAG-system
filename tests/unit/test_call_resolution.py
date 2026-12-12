"""Which function a call in an answer means: the cases the resolver (M3) must get right.

Answers call functions without their package (`summarise(...)`, never `dplyr::summarise(...)`:
all 171 calls in the first comparison were bare), so checking them against the installed versions
means resolving each call the way R does: the packages attached with library() (the last one
first), then R's default packages; masking; functions the answer defines itself. A function that
does not exist must be told apart from one that exists but needs a library() call the answer left
out. Design: docs/design/verification.md, "Resolving a bare call". Code: rag/verification/calls.py.
"""

import unittest

from rag.verification.calls import Kind, read_code, resolve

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


class CallResolutionTest(unittest.TestCase):
    def test_each_call_resolves_as_r_would(self):
        for code, call, kind, package in CASES:
            with self.subTest(code=code):
                resolved = {r.name: r for r in resolve(code, INSTALLED)}
                self.assertEqual((resolved[call].kind, resolved[call].package), (kind, package))

    def test_what_is_not_a_plain_call_is_not_checked(self):
        self.assertEqual([r.name for r in resolve(NOT_CHECKED[0], INSTALLED)], [])
        self.assertEqual([r.name for r in resolve(NOT_CHECKED[1], INSTALLED)], [])
        self.assertEqual([r.name for r in resolve(NOT_CHECKED[2], INSTALLED)], ["lapply"])

    def test_the_package_attached_last_masks_the_earlier_one(self):
        both = {**INSTALLED, "plyr": {"mutate", "summarise"}}
        code = "library(plyr)\nlibrary(dplyr)\nmutate(df, y = 1)"
        self.assertEqual(resolve(code, both)[-1].package, "dplyr")
        code = "library(dplyr)\nlibrary(plyr)\nmutate(df, y = 1)"
        self.assertEqual(resolve(code, both)[-1].package, "plyr")

    def test_require_attaches_too_and_a_package_not_installed_attaches_nothing(self):
        self.assertEqual(resolve("require(dplyr)\npick(a)", INSTALLED)[-1].kind, Kind.FOUND)
        self.assertEqual(resolve("library(tidyr)\nmutate(df)", INSTALLED)[-1].kind, Kind.NOT_ATTACHED)


class ReadCodeTest(unittest.TestCase):
    def test_named_arguments_and_the_line_of_each_call(self):
        calls = read_code('x <- 1\nstr_pad(x, 5, pad = "0", "side" = "left")').calls
        self.assertEqual([(c.name, c.arguments, c.line) for c in calls], [("str_pad", ("pad", "side"), 2)])

    def test_backquoted_names_and_namespaces(self):
        calls = read_code("`:=`(a, 1)\ndplyr::pick(a)\ndplyr:::f()").calls
        self.assertEqual([(c.name, c.package, c.internal) for c in calls],
                         [(":=", None, False), ("pick", "dplyr", False), ("f", "dplyr", True)])  # fmt: skip

    def test_every_way_of_defining_a_function(self):
        code = "a <- function(x) x\nb = function() 1\nc <<- function() 2\nfunction(z) z -> d"
        # `-> d` binds inside the function body, as in R; the parameters x and z may be functions passed in.
        self.assertEqual(read_code(code).defined, {"a", "b", "c", "x", "z"})

    def test_console_output_in_a_code_block_does_not_parse_but_the_code_around_it_is_read(self):
        code = "x <- c(1, 2)\nmean(x)\n[1] 1.5\nsum(x)"
        read = read_code(code)
        self.assertFalse(read.parses)
        self.assertIn("mean", [c.name for c in read.calls])


if __name__ == "__main__":
    unittest.main()
