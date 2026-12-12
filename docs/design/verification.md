# Design: verifying answers (M3)

The principles are in [ADR 10](../decisions.md#adr-10). This document turns them into a design,
starting with what is built first: **function signatures** of the installed versions and a
**hallucination measure** in `rag compare`. The correction loop comes after them, once there is a
number to show what it gains.

## What we want to catch, and what we cannot

The first comparison (`results/compare-versions-20261115-130658Z.json`) showed two kinds of wrong
answers:

| Kind | Example | Can a signature check catch it? |
|---|---|---|
| a function that does not exist | `invoke(my_func, ...)` "in dplyr" | yes |
| an argument that does not exist | `str_pad(x, 5, padding = "0")` (the argument is `pad`) | yes, unless the function takes `...` |
| a function or argument from another version | `pick()` with dplyr 1.0 installed | yes: the check uses the installed version |
| real functions, wrong meaning | `fifelse(x > 2, "a", x > 3, "b", "c")` | no: needs running the code (M4) |
| the right page given, a wrong answer anyway | `.by`: the model suggested `reframe()` | only if the suggestion uses a function wrongly |

A signature check is cheap, deterministic and specific to the installed versions, but it does not
judge meaning. It complements running the code (M4) and is not a substitute for it.

## Levels of checks

Applied in order. Each one gives a structured result, so it can be counted and shown.

1. **Syntax.** Does every R code block in the answer parse?
2. **Calls.** Which functions are called (`f(...)`, `pkg::f(...)`) and with which named arguments.
3. **Existence in the installed version.** Is each called function exported by an installed
   package (or defined in the answer itself)? Does it have each named argument?
4. **Grounding** (later). Is a function the answer relies on in the documentation it was given?
5. **Execution in a sandbox** (M4). Does the code run, and is the result right?

Levels 1–3 come first. They need the function signatures.

## Function signatures

### What is stored

One record per exported function of each indexed installation:

```
package  version  function       arguments                                       dots
stringr  1.5.2    str_pad        string, width, side, pad, use_width             no
dplyr    1.1.4    summarise      .data, ..., .by, .groups                        yes
httr2    1.3.0    req_retry      req, max_tries, max_seconds, retry_on_failure,  no
                                 is_transient, backoff, after, ...
```

`dots` means the function takes `...`, so any named argument is allowed: for such a function only
its existence is checked.

### Where it comes from: the documentation (variant a)

The R client reads two files of each installed package. It does not load the package, the same as
the rest of the extraction (that is why it works across R versions):

- **`NAMESPACE`**, through `parseNamespaceFile()`: the exported names and export patterns. A
  pattern is matched against the names of the package's objects, which the index of its R code
  (`R/<pkg>.rdx`) lists without loading it. `base` has no `NAMESPACE`: all its objects are exported.
- **The Usage section of each help page**: `tools:::.parse_usage_as_much_as_possible()`, the
  parser `R CMD check` uses, turns `\usage{}` into R calls with their argument names.

A function's signature is its usage on the page that documents it. Exported functions that no
page documents are listed without arguments, and only their existence is checked.

This describes what the authors **documented**, which can differ from the code:
- an argument in the code but not in the Usage section;
- S3 methods (`\method{print}{foo}(x, ...)`);
- several functions on one page;
- `exportPattern()` instead of a list of names.

Hence the next section. The cases above are handled as follows:
- an S3 method (`\method{print}{factor}`) is recorded under its generic, with the class it is for;
- a replacement function (`names(x) <- value`) is recorded as `names<-` with arguments `x, value`;
- a dataset is documented but is not a function, so it is left out;
- a page marked `internal` is not indexed as text, but its signatures are read: the functions it
  documents can still be called.

### The divergence test, and when to switch to the code (variant b)

The alternative is to read the signatures from the code: load the namespace, then use
`getNamespaceExports()` and `formals()`. That is exact, but it loads the package, which is slower
and fails for a package built for another R version.

We start with variant (a) and measure how far it is from the code. R has this check built in:
`tools::codoc()`, the code/documentation check of `R CMD check`.

- **A test** (R, in the `r-test` container, where packages can be loaded). It runs on fixed
  packages and on the tricky cases (S3 methods, several functions on one page, `exportPattern`,
  `...`). It reports, per package:
  - functions exported but not documented;
  - arguments in the code missing from the Usage section;
  - arguments in the Usage section missing from the code.
- **The same code as a measurement** over the whole indexed corpus (`make` target), reported as a
  number: **the share of exported functions whose documented signature would reject a call the
  code accepts** (a false "does not exist").
- **The decision is made by hand, after reading the report.** Nothing switches automatically. The
  report lists the divergences by kind and by package, with examples, so that we can see what
  they actually are before deciding.
- As a guideline, fixed now so that it is not chosen after seeing the result: above about **5%**,
  variant (b) is worth its cost (loading packages), keeping (a) for packages that cannot be loaded.
  The measured number, what the divergences turned out to be, and the decision go into an ADR.

### Measured: the documentation matches the code

`make signatures` (`src/client/divergence.R`) loads each package and compares the signatures read
from its documentation with its code. On the host's R 4.3.3 installation (43 packages, 5,496
exports) it ran in 11 s:

| Divergence | Functions |
|---|---|
| argument in the code, not in the Usage section | 0 |
| argument in the Usage section, not in the code | 0 |
| exported function with no Usage entry (only its existence can be checked) | 333 |

`tools::codoc()` found no divergence in the 11 packages of the Docker library either. The reason:
CRAN runs this same check (`R CMD check`) on every package it accepts. A divergence is possible
only in packages from outside CRAN (GitHub, local). The fixture package with divergences planted
on purpose (`tests/fixtures/r/sigpkg`) shows that the check finds all three kinds.

The exported functions with no Usage entry are mostly aliases documented on another function's
page (29 in magrittr), operators (`!!`, `:=` in rlang), and in `base` the methods of operators
(`-.Date`) and internal objects.

**Decision:** variant (a). Variant (b) would only add loading every package.

### How it travels and where it is stored

- **Sent once per package in `/packages/begin`:** the exports and the signatures of every page,
  including the pages marked `internal`, whose text is not sent. A new or reinstalled package
  brings its signatures; a removed one takes them along.
- **Stored in Qdrant**, in a vectorless collection `<name>_signatures`. Each record has the
  package, version, library and generation, and is activated at `commit` like the chunks. Searches
  and checks therefore always see one version of a package.
- **`EXTRACTOR_VERSION` becomes 3:** every package is sent again once. The text is unchanged, so
  every vector is reused (measured: 14 s for 11 packages, [ADR 26](../decisions.md#adr-26)).

## Checking an answer

- **Code blocks:** the fenced R blocks of the answer (```` ```r ````), plus inline code that looks
  like a call.
- **Parsing:** ADR 10 requires a real parser, not regular expressions. The service runs in Python
  without R, so the parser is **tree-sitter** with its R grammar (`tree-sitter-language-pack`, a
  widely used parser library). It parses incomplete code too, which model answers often are.
- **Spike on the 30 answers of the first comparison:**
  - tree-sitter found 171 calls, their named arguments, the functions the answers define, and
    their `library()` calls;
  - it caught two real hallucinations: `invoke()` "in dplyr", and `str_detect(..., ignore_case =)`
    (`str_detect()` has no such argument);
  - 4 code blocks did not parse. In all 4 the model had put console output (`[1] 1 1 2 ...`) into
    the code block, and R's own parser rejects exactly those blocks too. So output blocks have to be
    told apart from code before counting unparsable code;
  - **all 171 calls were bare** (`summarise(...)`, never `dplyr::summarise(...)`). Resolving a bare
    call is therefore the central problem, not a detail (next section).

### Resolving a bare call

R itself decides which function a bare `f()` means by searching the attached packages in order:
the packages attached with `library()` (the last one first), then the ones R attaches at start
(`stats`, `graphics`, `grDevices`, `utils`, `datasets`, `methods`, `base`). The check should give
the same answer R would, so a call is classified, not just found or not found:

| Case | Example | Result |
|---|---|---|
| explicit package | `dplyr::pick(a, b)` | look it up in that package only |
| defined in the answer | `my_func <- function(df) ...; my_func(x)` | skipped |
| attached by the answer | `library(dplyr); pick(a, b)` | look it up in dplyr |
| base R, attached by default | `quantile(x)`, `lm(y ~ x)` | look it up in the default packages |
| masking | `library(dplyr); filter(df, x > 1)` | dplyr's, since it is attached last; without `library(dplyr)`: `stats::filter` |
| installed, but not attached | `mutate(dt, y = 1)` without `library(dplyr)` | exists, but the code would fail: "needs `library(dplyr)`" -- its own kind, not a hallucination |
| in no installed package | `invoke(f)` | unknown function: a hallucination |
| exists, but only in a newer version | `sort_by()` (R 4.4) with R 4.3 | unknown in the installed version: a hallucination for this user |
| internal | `dplyr:::f()` | exists, but not exported: its own kind |
| not a plain call | `obj$method()`, `(function(x) x)(1)`, `lapply(x, mean)` | not checked |

What a call resolves to decides which signature its arguments are checked against, so masking
matters for arguments too. These cases are the unit tests of the resolver
(`tests/unit/test_call_resolution.py`, skipped until it exists).
- **Result per answer:** the calls checked, and for each problem its kind (unknown function,
  unknown argument, syntax error), the package and version, and what exists instead. For example:
  "`str_pad()` has no argument `padding`; its arguments are string, width, side, pad, use_width".
  This sentence is also the feedback for the correction loop.

## Measures

New columns in `rag compare`, with and without RAG:

| Measure | Definition |
|---|---|
| answers with a hallucination | share of answers with at least one unknown function or argument |
| hallucinations per answer | unknown functions + unknown arguments per answer |
| unparsable code | share of answers whose R code does not parse |

The hallucination measure is the one missing from [goal.md](../goal.md#measures-of-gain).

## The correction loop

`rag/verification/loop.py`, [ADR 30](../decisions.md#adr-30):

- **When it runs:** levels 1–3 found a problem.
- **What the model gets:** the same prompt as before, its own answer, and the problems as `check`
  words them. An unknown function comes with the closest names that exist (`str_case_equal()` →
  "similar functions that exist: `str_equal()`"). An unknown argument comes with the function's
  arguments.
- **The loop:** the model answers again, at most 2 corrections.
- **Which answer is kept:** the attempt with the fewest problems. A correction replaces the answer
  only if it is better.
- **What the user sees:** what was corrected and what is left (`rag ask --verify`, ADR 10).

**Measuring it:** `rag compare` has four modes, without/with RAG × without/with verification.
- A verified mode starts from the same first answer as its unverified one, so the two differ only
  by the corrections.
- The cost (corrections per answer, seconds per answer) is part of the result.

**A first example** (without RAG): "how do I test whether two strings are equal, ignoring case?"
1. The first answer used `str_case_equal()`, which does not exist.
2. A message saying only "does not exist" made the model try another invented name
   (`str_compare()`).
3. With the closest existing names added to the message, one correction gave `str_equal()`, with
   no problem left.
4. Its example still claims `str_equal("Hello", "HELLO")` is `TRUE`, which needs
   `ignore_case = TRUE`. The names are real now, the meaning is not: what only running the code
   (M4) can catch.

## Tests

| Level | What |
|---|---|
| unit (Python) | parsing calls from answers, incl. incomplete code; resolving calls; grading |
| unit (R) | usage → signatures on fixed pages (S3 methods, several functions per page, `...`) |
| contract | `HelpPage.usage` from both sides, a new example in `tests/contract/examples/` |
| integration | signatures stored per generation, activated at commit, removed with the package |
| e2e | sync, then the signatures of a real package can be looked up |
| R, with loading | the divergence test (`codoc`) |

## Open questions

- Is tree-sitter's R grammar close enough to R's parser? Decided by a test while implementing.
- Answers often leave out `library()` (the question names the package, so the model assumes it).
  Decided: a missing `library()` is reported as its own kind, and only unknown functions and
  arguments count as hallucinations; both numbers are shown. In the first comparison, 8 of 15
  answers with RAG left it out, against 3 of 15 without.
- A bare call is looked up in every installed package when nothing attached has it. That hides
  some errors: `invoke()` in a dplyr answer "is" `rlang::invoke`, and `parallel()` "is"
  `lattice::parallel`. Restricting the lookup to the packages the question is about would catch
  them, at the cost of false alarms on helpers from other packages. To be measured on more answers.
