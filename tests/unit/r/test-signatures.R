# Function signatures read from the documentation (extract.R), and how they compare with the code
# (divergence.R). The fixture package tests/fixtures/r/sigpkg has every tricky case, and two
# functions whose documentation differs from their code on purpose.

FIXTURE_LIB <- tempfile("sigpkg-lib-")
dir.create(FIXTURE_LIB)
fixture <- normalizePath(file.path("..", "..", "fixtures", "r", "sigpkg"))
status <- system2(file.path(R.home("bin"), "R"), c("CMD", "INSTALL", "--no-test-load", "-l", FIXTURE_LIB, fixture),
                  stdout = FALSE, stderr = FALSE)
if (status != 0) stop("could not install the fixture package ", fixture)

SIGNATURES <- package_signatures("sigpkg", FIXTURE_LIB)

# The signature of one function (not a method), or NULL.
signature_named <- function(name) {
  for (s in SIGNATURES$signatures) if (s$name == name && s$method_for == "") return(s)
  NULL
}

test_that("several functions on one page each get their arguments", {
  expect_equal(as.character(signature_named("pad")$arguments), c("x", "width", "side", "..."))
  expect_equal(as.character(signature_named("pad_both")$arguments), c("x", "width"))
})

test_that("a function taking ... is marked, so that any named argument is allowed", {
  expect_true(signature_named("pad")$dots)
  expect_false(signature_named("pad_both")$dots)
})

test_that("an S3 method is recorded under its generic, with the class it is for", {
  methods <- Filter(function(s) s$method_for != "", SIGNATURES$signatures)
  expect_length(methods, 1)
  expect_equal(methods[[1]]$name, "print")
  expect_equal(methods[[1]]$method_for, "padded")
  expect_equal(as.character(methods[[1]]$arguments), c("x", "digits", "..."))
})

test_that("a replacement function `label(x) <- value` is the function label<-", {
  expect_equal(as.character(signature_named("label<-")$arguments), c("x", "value"))
})

test_that("a page marked internal still gives its signature", {
  expect_false(is.null(signature_named("hidden_helper")))
})

test_that("a dataset is documented, but it is not a function", {
  expect_null(signature_named("sizes"))
})

test_that("exports are the export() list plus what matches exportPattern(), nothing else", {
  exports <- as.character(SIGNATURES$exports)
  expect_true(all(c("pad", "label<-", "fmt_number", "fmt_date", "undocumented") %in% exports))
  expect_false("not_exported" %in% exports)
  expect_false("print.padded" %in% exports) # registered as an S3 method, not exported
})

test_that("the divergence check finds exactly what differs from the code, on purpose", {
  found <- signature_divergences("sigpkg", FIXTURE_LIB)
  found <- found[order(found$`function`), ]
  expect_equal(found$`function`, c("documented_less", "documented_more", "undocumented"))
  expect_equal(found$kind, c("argument only in the code", "argument only in the docs", "exported, no Usage"))
  expect_equal(found$detail, c("extra", "gone", ""))
})

test_that("on a real package the signatures read from the docs match the code", {
  lib <- dirname(find.package("httr2")) # installed in the test image
  found <- signature_divergences("httr2", lib)
  expect_equal(nrow(found[found$kind != "exported, no Usage", ]), 0)
  expect_true(length(package_signatures("httr2", lib)$signatures) > 100)
})

test_that("base's exports include its primitives, which are built in rather than in base.rdx", {
  exports <- as.character(package_signatures("base", .Library)$exports)
  expect_true(all(c("c", "sum", "list", "return", "mean") %in% exports))
})
