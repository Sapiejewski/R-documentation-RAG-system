# How far the function signatures read from the documentation (extract.R) are from the code.
# Used only by the divergence report (`main.R signatures`) and its tests: unlike the rest of the
# client, this loads packages, to read their code (docs/design/verification.md, ADR 28).

# One package: a data frame with one row per divergence (package, function, kind, detail).
#   argument only in the code   a call using it would be rejected although it works
#   argument only in the docs   a call using it would be accepted although it fails
#   exported, no Usage          only its existence can be checked (e.g. a re-export from another package)
signature_divergences <- function(pkg, lib) {
  old_paths <- .libPaths()
  .libPaths(c(lib, old_paths)) # the package's dependencies may be in the same library
  on.exit(.libPaths(old_paths))
  namespace <- loadNamespace(pkg, lib.loc = lib)
  documented <- package_signatures(pkg, lib)

  rows <- list()
  add <- function(name, kind, detail) {
    rows[[length(rows) + 1]] <<- data.frame(package = pkg, `function` = name, kind = kind, detail = detail,
                                            check.names = FALSE)
  }
  documented_names <- character(0)
  for (signature in documented$signatures) {
    if (signature$method_for != "") {
      # An S3 method is called through its generic; it is documented, under its full name too.
      documented_names <- c(documented_names, paste0(signature$name, ".", signature$method_for))
      next
    }
    documented_names <- c(documented_names, signature$name)
    if (!exists(signature$name, envir = namespace, inherits = FALSE)) next
    code <- get(signature$name, envir = namespace)
    if (!is.function(code) || is.primitive(code)) next # primitives have no formals to compare
    in_code <- names(formals(code))
    only_in_code <- setdiff(in_code, signature$arguments)
    only_in_docs <- setdiff(signature$arguments, in_code)
    if (length(only_in_code) > 0) add(signature$name, "argument only in the code", paste(only_in_code, collapse = ", "))
    if (length(only_in_docs) > 0) add(signature$name, "argument only in the docs", paste(only_in_docs, collapse = ", "))
  }
  for (name in setdiff(documented$exports, documented_names)) {
    if (!is.function(get0(name, envir = namespace, inherits = FALSE))) next # a constant, not a function
    add(name, "exported, no Usage", "")
  }

  if (length(rows) == 0) {
    return(data.frame(package = character(0), `function` = character(0), kind = character(0),
                      detail = character(0), check.names = FALSE))
  }
  do.call(rbind, rows)
}

# The report over whole libraries (`make signatures`): one line per package with divergences, then
# the totals. A package that cannot be loaded (e.g. built for another R version) is listed as such.
divergence_report <- function(libraries) {
  all_rows <- list()
  checked <- 0
  exports <- 0
  failed <- character(0)
  for (lib in libraries) {
    for (pkg in library_manifest(lib)$package) {
      rows <- tryCatch(signature_divergences(pkg, lib), error = function(e) {
        failed <<- c(failed, paste0(pkg, " (", conditionMessage(e), ")"))
        NULL
      })
      if (is.null(rows)) next
      checked <- checked + 1
      exports <- exports + length(package_exports(pkg, lib))
      all_rows[[length(all_rows) + 1]] <- rows
      arguments <- rows[rows$kind != "exported, no Usage", ]
      no_usage <- rows$`function`[rows$kind == "exported, no Usage"]
      if (nrow(arguments) > 0 || length(no_usage) > 0) {
        cat(sprintf("%-14s arguments differ: %d  without Usage: %d", pkg, nrow(arguments), length(no_usage)))
        if (nrow(arguments) > 0) cat("  e.g.", paste0(arguments$`function`, " (", arguments$kind, ": ", arguments$detail, ")")[1])
        cat("\n")
      }
    }
  }
  rows <- do.call(rbind, all_rows)
  cat(sprintf("\n%d packages, %d exports: %d functions whose arguments differ from the code, %d functions without Usage\n",
              checked, exports, length(unique(rows$`function`[rows$kind != "exported, no Usage"])),
              sum(rows$kind == "exported, no Usage")))
  if (length(failed) > 0) cat("Could not be loaded, so not checked:", paste(failed, collapse = "; "), "\n")
  invisible(rows)
}
