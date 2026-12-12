# `init` and `doctor`: is everything the project needs in place? Sourced by main.R.
#
#   doctor  runs every check and prints it; a failed check also prints what to do.
#   init    the guided first setup: runs the checks, offers to fix what fails (asking first),
#           asks which R libraries to index and saves the answer in .env.
#
# Each check is a function returning check_result(ok, detail, hint, fix): `hint` tells the
# user what to do, `fix` (optional) does it. A new requirement = one new check in CHECKS,
# plus a row in the table of docs/setup.md, which also describes the flow on each system.

# --- talking to the user -------------------------------------------------------------------

# Where answers come from. main.R sets it to the terminal; tests set it to prepared answers.
STDIN <- stdin()

# Ask a question. The answer ("" for just Enter), or NA when nobody can answer (no terminal,
# e.g. init run from a script).
ask <- function(question) {
  cat(question)
  answer <- readLines(STDIN, n = 1)
  if (length(answer) == 0) {
    cat("(no answer)\n")
    return(NA_character_)
  }
  trimws(answer)
}

# Enter takes the default; with nobody to answer it is always "no": nothing is installed or
# started without a person agreeing.
ask_yes_no <- function(question, default = TRUE) {
  answer <- tolower(ask(paste0(question, if (default) " [Y/n] " else " [y/N] ")))
  if (is.na(answer)) return(FALSE)
  if (answer == "") default else answer %in% c("y", "yes", "t", "tak")
}

# The command for a step, as the user types it on this system (Windows usually has no make).
COMMANDS <- list(
  init = c(make = "make init", windows = ".\\init.ps1"),
  up = c(make = "make up", windows = ".\\init.ps1"),
  sync = c(make = "make sync", windows = "Rscript src/client/main.R sync")
)
command_for <- function(step) {
  COMMANDS[[step]][[if (.Platform$OS.type == "windows") "windows" else "make"]]
}

# How to drop one library from the index, as typed on this system.
forget_command <- function(lib) {
  if (.Platform$OS.type == "windows") sprintf('Rscript src/client/main.R forget "%s"', lib)
  else sprintf('make forget LIB="%s"', lib)
}

# --- the checks --------------------------------------------------------------------------------

check_result <- function(ok, detail, hint = "", fix = NULL) {
  list(ok = ok, detail = detail, hint = hint, fix = fix)
}

MIN_R_VERSION <- "4.1.0" # httr2 needs R 4.1

check_r <- function() {
  version <- paste(R.version$major, R.version$minor, sep = ".")
  if (package_version(version) >= MIN_R_VERSION) return(check_result(TRUE, version))
  check_result(FALSE, version, hint = paste0("R ", MIN_R_VERSION, " or newer is needed: https://cloud.r-project.org"))
}

# On Linux, R compiles packages from source, and httr2's dependencies (the R packages curl and
# openssl) need the development files of two system libraries. Which are missing, as far as
# pkg-config can tell (no pkg-config, or another system: nothing to report).
missing_system_libraries <- function() {
  if (Sys.info()[["sysname"]] != "Linux" || Sys.which("pkg-config") == "") return(character(0))
  needed <- c("libcurl", "openssl")
  found <- vapply(needed, function(lib) system2("pkg-config", c("--exists", lib)) == 0, TRUE)
  needed[!found]
}

LINUX_LIBRARIES_HINT <- paste(
  "install them first -- Debian/Ubuntu/Mint: sudo apt-get install -y libcurl4-openssl-dev libssl-dev;",
  "Fedora: sudo dnf install -y libcurl-devel openssl-devel"
)

# The R packages the client needs. jsonlite reads the API's JSON answers; httr2 only "suggests"
# it, so installing httr2 alone does not bring it.
CLIENT_PACKAGES <- c("httr2", "jsonlite")

missing_client_packages <- function() {
  CLIENT_PACKAGES[!vapply(CLIENT_PACKAGES, requireNamespace, TRUE, quietly = TRUE)]
}

# (`absent`, `missing`: tests pass their own.)
check_httr2 <- function(absent = missing_client_packages(), missing = missing_system_libraries()) {
  if (length(absent) == 0) {
    versions <- vapply(CLIENT_PACKAGES, function(p) paste(p, utils::packageVersion(p)), "")
    return(check_result(TRUE, paste(versions, collapse = ", ")))
  }
  detail <- paste("not installed:", paste(absent, collapse = ", "))
  if ("httr2" %in% absent && length(missing) > 0) {
    # Installing would compile for minutes and then fail: say what is missing instead. Not fixed
    # here, since installing system libraries needs administrator rights (sudo).
    detail <- paste0(detail, "; compiling httr2 needs system libraries: ", paste(missing, collapse = ", "))
    return(check_result(FALSE, detail, hint = LINUX_LIBRARIES_HINT))
  }
  hint <- sprintf("in R: install.packages(c(%s))", paste0('"', absent, '"', collapse = ", "))
  check_result(FALSE, detail, hint = hint, fix = function() install_client_packages(absent))
}

# Install the client's packages into the personal library (no admin rights needed). R creates
# that folder only when asked, so create it first.
install_client_packages <- function(packages = missing_client_packages()) {
  lib <- path.expand(strsplit(Sys.getenv("R_LIBS_USER"), .Platform$path.sep, fixed = TRUE)[[1]][1])
  dir.create(lib, recursive = TRUE, showWarnings = FALSE)
  .libPaths(c(lib, .libPaths()))
  utils::install.packages(packages, lib = lib, repos = "https://cloud.r-project.org")
}

# The output of `docker <args>`, or NULL if docker is missing or the command failed.
run_docker <- function(args) {
  if (Sys.which("docker") == "") return(NULL)
  output <- suppressWarnings(system2("docker", args, stdout = TRUE, stderr = TRUE))
  if (!is.null(attr(output, "status"))) return(NULL)
  output
}

check_docker <- function() {
  if (Sys.which("docker") == "") {
    return(check_result(FALSE, "not installed",
                        hint = "install Docker: https://docs.docker.com/get-docker/ (Windows, macOS: Docker Desktop)"))
  }
  compose <- run_docker(c("compose", "version", "--short"))
  if (is.null(compose)) {
    return(check_result(FALSE, "Compose v2 missing", hint = "https://docs.docker.com/compose/install/"))
  }
  if (is.null(run_docker(c("info", "--format", "{{.ServerVersion}}")))) {
    return(check_result(FALSE, "installed, but not running (or no permission)",
                        hint = "start Docker Desktop (Linux: the docker service; your user in the docker group)"))
  }
  check_result(TRUE, paste("Compose", compose[[1]]))
}

# One line per library: its path and how many packages it holds.
describe_libraries <- function(libraries, numbered = FALSE) {
  counts <- vapply(libraries, function(lib) nrow(library_manifest(lib)), 0)
  labels <- if (numbered) paste0(seq_along(libraries), ". ") else ""
  sprintf("%s%s  (%d packages)", labels, libraries, counts)
}

check_libraries <- function() {
  libraries <- selected_libraries()
  if (length(libraries) == 0) {
    return(check_result(FALSE, "no R library to index", hint = paste("choose them:", command_for("init"))))
  }
  source <- if (Sys.getenv("RDOCS_LIBRARIES") == "") "R's .libPaths(), not chosen yet" else "RDOCS_LIBRARIES in .env"
  check_result(TRUE, paste(c(source, describe_libraries(libraries)), collapse = "\n"))
}

# Can Ollama run on the GPU here? An NVIDIA card, and Docker able to give it to a container.
gpu_usable <- function() {
  nvidia_gpu() != "" && (.Platform$OS.type == "windows" || docker_has_nvidia_runtime())
}

# Start the services and pull the models: what `make up` does, or `make up-gpu` when the GPU
# can be used (the compose files: docs/setup.md, "CPU or GPU").
start_services <- function() {
  files <- c("-f", "docker-compose.yml")
  if (gpu_usable()) files <- c(files, "-f", "docker-compose.gpu.yml")
  cat(if (gpu_usable()) "Starting the services, Ollama on the GPU (make up-gpu).\n"
      else "Starting the services, Ollama on the CPU (make up).\n")
  docker_compose(c(files, "up", "-d", "--wait", "--build", "qdrant", "ollama", "rag"))
  docker_compose(c("run", "--rm", "ollama-init"))
}

docker_compose <- function(args) {
  status <- system2("docker", c("compose", args)) # its output goes straight to the console
  if (status != 0) stop("docker compose ", paste(args, collapse = " "), " failed")
}

# The API's own report (GET /health), or NULL if it does not answer.
# The answer of GET /health, or the error message (a string) if there is no answer.
api_health <- function() {
  tryCatch(api_get("/health"), error = function(e) conditionMessage(e))
}

check_api <- function() {
  if (length(missing_client_packages()) > 0) return(check_result(FALSE, "not checked: needs httr2 and jsonlite"))
  health <- api_health()
  if (is.character(health)) {
    return(check_result(FALSE, paste0("no answer at ", rag_url(), " (", health, ")"),
                        hint = paste("start the services:", command_for("up")), fix = start_services))
  }
  check_result(TRUE, paste(rag_url(), "-", health$status))
}

check_services <- function() {
  if (length(missing_client_packages()) > 0) return(check_result(FALSE, "not checked: needs httr2 and jsonlite"))
  health <- api_health()
  if (is.character(health)) return(check_result(FALSE, "not checked: the API does not answer"))
  details <- vapply(health$services, function(s) paste0(s$name, ": ", s$detail), "")
  ok <- all(vapply(health$services, function(s) isTRUE(s$ok), TRUE))
  hint <- if (ok) "" else paste("start the services and pull the models:", command_for("up"))
  check_result(ok, paste(details, collapse = "\n"), hint = hint, fix = if (ok) NULL else start_services)
}

# Every check, in the order they depend on each other.
# --- GPU (optional) ---------------------------------------------------------------------------

# The NVIDIA card of this computer, as nvidia-smi names it ("NVIDIA GeForce GTX 1660 Ti, 6144 MiB"),
# or "" if there is none (or no driver).
nvidia_gpu <- function() {
  if (Sys.which("nvidia-smi") == "") return("")
  output <- suppressWarnings(system2("nvidia-smi", c("--query-gpu=name,memory.total", "--format=csv,noheader"),
                                     stdout = TRUE, stderr = FALSE))
  if (!is.null(attr(output, "status")) || length(output) == 0) return("")
  output[[1]]
}

# Can Docker give a container the NVIDIA card? On Linux that takes the NVIDIA Container Toolkit,
# which adds the runtime "nvidia" to Docker.
docker_has_nvidia_runtime <- function() {
  # shQuote: system2 passes its arguments through the shell, which would split at the space.
  runtimes <- run_docker(c("info", "--format", shQuote("{{json .Runtimes}}")))
  !is.null(runtimes) && grepl('"nvidia"', paste(runtimes, collapse = ""), fixed = TRUE)
}

# Never a failure: without a GPU everything runs on the CPU, only slower. It says which of
# `make up` / `make up-gpu` fits, and what is missing for the GPU. (Arguments: tests pass their own.)
check_gpu <- function(gpu = nvidia_gpu(), runtime = docker_has_nvidia_runtime(),
                      windows = .Platform$OS.type == "windows") {
  if (gpu == "") return(check_result(TRUE, "no NVIDIA card: Ollama runs on the CPU (make up)"))
  if (windows) return(check_result(TRUE, paste(gpu, "- Docker Desktop passes it through WSL2: make up-gpu")))
  if (runtime) return(check_result(TRUE, paste(gpu, "- Docker can use it: make up-gpu")))
  check_result(TRUE, paste0(
    gpu, " - but Docker cannot use it yet, so Ollama runs on the CPU (make up)\n",
    "for the GPU: install the NVIDIA Container Toolkit (docs/setup.md, \"CPU or GPU\"), then make up-gpu"
  ))
}

CHECKS <- list(
  R = check_r,
  httr2 = check_httr2,
  Docker = check_docker,
  GPU = check_gpu,
  libraries = check_libraries,
  API = check_api,
  services = check_services
)

# --- running them ------------------------------------------------------------------------

print_check <- function(name, result) {
  lines <- strsplit(result$detail, "\n", fixed = TRUE)[[1]]
  cat(sprintf("%-4s  %-10s %s\n", if (result$ok) "OK" else "FAIL", name, lines[1]))
  for (line in lines[-1]) cat(sprintf("%16s %s\n", "", line))
  if (!result$ok && result$hint != "") cat(sprintf("%16s -> %s\n", "", result$hint))
}

# Run the named checks and print them; with `fix`, offer the fix of each failed one first.
# TRUE if all of them pass. (`checks`: tests pass their own.)
run_checks <- function(names, fix = FALSE, checks = CHECKS) {
  all_ok <- TRUE
  for (name in names) {
    result <- checks[[name]]()
    if (!result$ok && fix && !is.null(result$fix)) {
      if (ask_yes_no(sprintf("%s: %s. Fix it now?", name, result$detail))) {
        result$fix()
        result <- checks[[name]]() # check again: did the fix work?
      }
    }
    print_check(name, result)
    all_ok <- all_ok && result$ok
  }
  all_ok
}

doctor <- function() {
  ok <- run_checks(names(CHECKS))
  cat(if (ok) "\nEverything is in place.\n" else "\nSome checks failed; each says what to do (README.md).\n")
  ok
}

# --- init ----------------------------------------------------------------------------------------

# "1 3" -> c(1, 3); "" (Enter) or NA (no answer) -> all of them. Numbers outside 1..n are ignored.
parse_choice <- function(answer, n) {
  if (is.na(answer) || answer == "") return(seq_len(n))
  numbers <- suppressWarnings(as.integer(strsplit(answer, "[ ,]+")[[1]]))
  unique(numbers[!is.na(numbers) & numbers >= 1 & numbers <= n])
}

# Ask which libraries to index and save them in .env (RDOCS_LIBRARIES).
choose_libraries <- function() {
  if (Sys.getenv("RDOCS_LIBRARIES") != "") {
    cat("Libraries to index (RDOCS_LIBRARIES in .env):\n")
    cat(paste0("  ", describe_libraries(selected_libraries()), "\n"), sep = "")
    if (!ask_yes_no("Change them?", default = FALSE)) return(invisible(NULL))
  }
  found <- unique(normalize_library(.libPaths()))
  cat("R libraries on this computer (.libPaths()):\n")
  cat(paste0("  ", describe_libraries(found, numbered = TRUE), "\n"), sep = "")
  chosen <- found[parse_choice(ask("Which to index? Numbers separated by spaces, Enter = all: "), length(found))]
  repeat {
    folder <- ask("Another folder to index (e.g. a project's renv library), Enter = done: ")
    if (is.na(folder) || folder == "") break
    folder <- normalize_library(folder)
    if (dir.exists(folder)) chosen <- c(chosen, folder) else cat("  no such folder:", folder, "\n")
  }
  if (length(chosen) == 0) {
    cat("Nothing chosen; using all of them.\n")
    chosen <- found
  }
  set_env_value("RDOCS_LIBRARIES", paste(unique(chosen), collapse = .Platform$path.sep))
  cat("Saved in .env as RDOCS_LIBRARIES (run init again to change it).\n\n")
}

init <- function() {
  cat("Checking what the project needs (README.md).\n\n")
  if (!run_checks(c("R", "httr2", "Docker", "GPU"), fix = TRUE)) {
    stop("fix the problems above, then run ", command_for("init"), " again", call. = FALSE)
  }
  cat("\n")
  choose_libraries()
  if (!run_checks(c("libraries", "API", "services"), fix = TRUE)) {
    stop("fix the problems above, then run ", command_for("init"), " again", call. = FALSE)
  }
  cat("\nReady. Index your libraries:", command_for("sync"), "\n")
}
