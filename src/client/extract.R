# Reading installed R packages: what is installed, and their help pages as text.
# No network here (that is api.R). Sourced by main.R.
#
# It reads files of an installed package (DESCRIPTION and the compiled help database
# help/<pkg>.rdb) without loading the package, which is why it works for packages installed
# by a different R version than the one running here. The one exception: a page that runs R
# code while rendering (\Sexpr, e.g. in generics) loads its package; if that fails, only that
# page is skipped, with a message.

# Bump when a change in this file changes what is read from the same installed package (the
# text of a page, which pages are kept): the service then asks for every package again.
#   1  first version
#   2  the library being read is put on .libPaths(), so pages that load their package render
#   3  function signatures (exports, Usage) are sent too
#   4  base's exports include its primitives (c, sum, list, ...), which base.rdx does not list
EXTRACTOR_VERSION <- 4L

tools::Rd2txt_options(underline_titles = FALSE, width = 80)

# All pieces of x as one string, with runs of whitespace collapsed to one space.
squish <- function(x) trimws(gsub("[[:space:]]+", " ", paste(unlist(x), collapse = "")))

# The Rd tag of one element of a help page (e.g. "\\title"), or "" if it has none.
tag_of <- function(element) {
  tag <- attr(element, "Rd_tag")
  if (is.null(tag)) "" else tag
}

# Packages installed in one library folder, read straight from their DESCRIPTION files:
# a data frame with columns package, version, built.
# (Not installed.packages(): its "Built" column holds only the R version, not the
# build timestamp, so it cannot tell a reinstall of the same version apart.)
library_manifest <- function(lib) {
  files <- Sys.glob(file.path(lib, "*", "DESCRIPTION"))
  fields <- c("Package", "Version", "Built")
  rows <- lapply(files, function(f) read.dcf(f, fields = fields)[1, ])
  rows <- Filter(function(row) !anyNA(row), rows) # source folders etc. without a "Built" field
  data.frame(
    package = vapply(rows, `[[`, "", "Package"),
    version = vapply(rows, `[[`, "", "Version"),
    built = vapply(rows, `[[`, "", "Built"),
    stringsAsFactors = FALSE
  )
}

# Title and description of a package, from its DESCRIPTION.
package_overview <- function(pkg, lib) {
  desc <- utils::packageDescription(pkg, lib.loc = lib)
  list(title = squish(desc$Title), description = squish(desc$Description))
}

# One help page as plain text, the way R's help() shows it in a terminal.
render_help_page <- function(rd, pkg) {
  out <- tempfile(fileext = ".txt")
  on.exit(unlink(out))
  tools::Rd2txt(rd, out = out, package = pkg, outputEncoding = "UTF-8")
  paste(readLines(out, encoding = "UTF-8", warn = FALSE), collapse = "\n")
}

# Every help page of a package (skipping pages marked `internal`), as a list of
# list(name, title, aliases, keywords, text) -- the HelpPage schema of the rag API.
help_pages <- function(pkg, lib) {
  # Some pages run R code while rendering (\Sexpr), which loads the package itself (e.g. generics
  # lists its methods). R finds packages only on .libPaths(), so put this library first for now.
  old_paths <- .libPaths()
  .libPaths(c(lib, old_paths))
  on.exit(.libPaths(old_paths))

  pages <- list()
  db <- tools::Rd_db(pkg, lib.loc = lib)
  for (file_name in names(db)) {
    rd <- db[[file_name]]
    elements <- unclass(rd)
    tags <- vapply(elements, tag_of, character(1))
    texts <- function(tag) unique(vapply(elements[tags == tag], squish, character(1), USE.NAMES = FALSE))
    keywords <- texts("\\keyword")
    if ("internal" %in% keywords) next
    text <- tryCatch(render_help_page(rd, pkg), error = function(e) {
      message("  ", pkg, ": skipped ", file_name, " (", conditionMessage(e), ")")
      NULL
    })
    if (is.null(text)) next
    pages[[length(pages) + 1]] <- list(
      name = squish(elements[tags == "\\name"]),
      title = squish(elements[tags == "\\title"]),
      aliases = I(texts("\\alias")), # I(): stays a JSON array even with one alias
      keywords = I(keywords),
      text = text
    )
  }
  pages
}

# --- function signatures: what a package exports and with which arguments ------------------------
# Read from the documentation (the Usage section of each help page) and the NAMESPACE file,
# without loading the package. Checked against the code: tests/unit/r/test-signatures.R.

# The argument names of a call as written in Usage: `f(x, n = 5, ...)` -> c("x", "n", "...").
# An argument without a default has no name in the call, only a value (the symbol x).
argument_names <- function(call) {
  arguments <- as.list(call)[-1]
  names <- names(arguments)
  if (is.null(names)) names <- rep("", length(arguments))
  for (i in seq_along(arguments)) {
    if (names[i] == "") names[i] <- paste(deparse(arguments[[i]]), collapse = "")
  }
  names
}

# One Usage entry as list(name, arguments, dots, method_for), or NULL if it documents no function.
#   f(x, ...)                    -> name "f"
#   \method{print}{factor}(x)    -> name "print", method_for "factor" (an S3 method of print)
#   names(x) <- value            -> name "names<-", arguments x, value (a replacement function)
#   iris                         -> NULL (a dataset, not a call)
signature_of <- function(entry) {
  if (!is.call(entry)) return(NULL)
  name <- paste(deparse(entry[[1]]), collapse = "")
  arguments <- argument_names(entry)
  if (name == "<-") {
    target <- entry[[2]]
    if (!is.call(target)) return(NULL)
    name <- paste0(paste(deparse(target[[1]]), collapse = ""), "<-")
    arguments <- c(argument_names(target), "value")
  }
  method_for <- ""
  method <- regmatches(name, regexec("^\\\\S?[34]?method\\{([^}]+)\\}\\{([^}]+)\\}$", name))[[1]]
  if (length(method) == 3) {
    name <- method[2]
    method_for <- method[3]
  }
  list(name = name, arguments = I(arguments), dots = "..." %in% arguments, method_for = method_for)
}

# The functions documented on one help page, from its Usage section.
usage_signatures <- function(rd) {
  usage <- tools:::.Rd_get_section(rd, "usage")
  if (length(usage) == 0) return(list())
  # The parser of R CMD check: turns \usage{} into R calls; what it cannot parse it leaves out.
  entries <- tryCatch(tools:::.parse_usage_as_much_as_possible(usage), error = function(e) list())
  # That parser skips \special{...}, meant for syntax such as `function( arglist ) expr`. Some
  # of it is a plain call, e.g. base's \special{return(value)}: keep what parses as one.
  for (element in usage) {
    if (tag_of(element) != "\\special") next
    entry <- tryCatch(str2lang(paste(unlist(element), collapse = "")), error = function(e) NULL)
    if (is.call(entry) && !identical(entry[[1]], as.name("function"))) entries <- c(entries, list(entry))
  }
  signatures <- list()
  for (entry in entries) {
    signature <- signature_of(entry)
    if (!is.null(signature)) signatures[[length(signatures) + 1]] <- signature
  }
  signatures
}

# Names of every object in a package, from the index of its R code (R/<pkg>.rdx), not loading it.
package_objects <- function(pkg, lib) {
  index <- file.path(lib, pkg, "R", paste0(pkg, ".rdx"))
  if (!file.exists(index)) return(character(0))
  names(readRDS(index)$variables)
}

# The names a package exports: the export() list of NAMESPACE, plus the objects matching its
# exportPattern(). A package without NAMESPACE (base) exports every object.
package_exports <- function(pkg, lib) {
  if (!file.exists(file.path(lib, pkg, "NAMESPACE"))) return(sort(package_objects(pkg, lib)))
  namespace <- parseNamespaceFile(pkg, lib)
  exports <- namespace$exports
  if (length(namespace$exportPatterns) > 0) {
    objects <- package_objects(pkg, lib)
    for (pattern in namespace$exportPatterns) exports <- c(exports, grep(pattern, objects, value = TRUE))
  }
  sort(unique(exports))
}

# Everything the service needs to check calls against this package: list(exports, signatures).
# Signatures come from every help page, also those marked `internal` (their text is not indexed,
# but the functions they document can still be called).
package_signatures <- function(pkg, lib) {
  signatures <- list()
  db <- tools::Rd_db(pkg, lib.loc = lib)
  for (rd in db) signatures <- c(signatures, usage_signatures(rd))
  exports <- package_exports(pkg, lib)
  if (!file.exists(file.path(lib, pkg, "NAMESPACE"))) {
    # base: no NAMESPACE, so everything is exported -- also its primitives (c, sum, list, ...),
    # which are built into R and so missing from base.rdx, but documented like any function.
    for (signature in signatures) {
      if (signature$method_for == "") exports <- c(exports, signature$name)
    }
    exports <- sort(unique(exports))
  }
  list(exports = I(exports), signatures = signatures)
}

# Experiments: install packages into the Docker-only library from the image's
# dated CRAN snapshot, so the same versions come back on every machine.
install_packages <- function(packages, lib = "/libraries/docker") {
  if (length(packages) == 0) stop("usage: main.R install <package>...")
  utils::install.packages(packages, lib = lib)
  missing <- setdiff(packages, rownames(utils::installed.packages(lib.loc = lib)))
  if (length(missing)) stop("Could not install: ", paste(missing, collapse = ", "), ". Is the name correct?")
}
