# Decision log

Architecture Decision Records: what was decided, why, and what else was considered. Numbered in
the order they were made; a decision is never deleted — when a later one replaces it, it is marked
*superseded* and points to its successor. The current design as a whole: [architecture.md](architecture.md).

| # | Decision | Status |
|---|---|---|
| 1 | [Local models through Ollama: qwen3:1.7b and nomic-embed-text](#adr-1) | Accepted |
| 2 | [Qdrant over its REST API](#adr-2) | Accepted; re-indexing superseded by 18 |
| 3 | [Chunking help pages](#adr-3) | Accepted |
| 4 | [Retrieval evaluation: hit@k and MRR](#adr-4) | Accepted |
| 5 | [Dependencies only when they add something real](#adr-5) | Superseded by 19 |
| 6 | [CPU or GPU as two commands](#adr-6) | Accepted |
| 7 | [All code in `src/`, by role](#adr-7) | Accepted |
| 8 | [No comparison with cloud models](#adr-8) | Accepted |
| 9 | [Observability: logging and MLflow](#adr-9) | Accepted |
| 10 | [Principles of answer verification](#adr-10) | Accepted |
| 11 | [Tests against a real Qdrant (testcontainers)](#adr-11) | Accepted |
| 12 | [Python only in Docker; only R on the user's computer](#adr-12) | Accepted |
| 13 | [Change detection hashes the input, not the vector](#adr-13) | Accepted |
| 14 | [Library sync from the host, triggered by changes](#adr-14) | Accepted; transitional bind mount superseded by 23 |
| 15 | [Thin R client, thick Python service](#adr-15) | Accepted |
| 16 | [Sync over HTTP from the start, no intermediate files](#adr-16) | Accepted |
| 17 | [Pydantic for data at the boundaries](#adr-17) | Accepted |
| 18 | [Incremental indexing: generations, activated at commit](#adr-18) | Accepted |
| 19 | [Dependencies: an industry standard or a real gain](#adr-19) | Accepted |
| 20 | [The HTTP API of the sync](#adr-20) | Accepted |
| 21 | [The R client over HTTP](#adr-21) | Accepted |
| 22 | [Tests by level: unit, integration, contract, e2e](#adr-22) | Accepted |
| 23 | [R client on the host; `init` / `doctor`; two modes](#adr-23) | Accepted |
| 24 | [Disappearing libraries: the client decides, only about its own](#adr-24) | Accepted |
| 25 | [`rag ask`: with and without RAG differ only in the prompt](#adr-25) | Accepted |
| 26 | [The version of the R reading code is part of the installation](#adr-26) | Accepted |
| 27 | [First answer comparison: version-dependent questions, graded by required code](#adr-27) | Accepted; reproducibility completed by 31 |
| 28 | [Function signatures from the documentation, checked against the code](#adr-28) | Accepted |
| 29 | [Checking the code of answers: tree-sitter, resolved as R resolves calls](#adr-29) | Accepted |
| 30 | [The verification loop, and four modes to measure it](#adr-30) | Accepted |
| 31 | [Reproducible runs: every answer computed from scratch](#adr-31) | Accepted |

---

<a id="adr-1"></a>
## 1. Local models through Ollama: qwen3:1.7b and nomic-embed-text

*2026-10 · Accepted*

**Context.** Everything must run locally, on ordinary hardware (a 6 GB GPU or a CPU).
**Decision.** Ollama serves both models. LLM `qwen3:1.7b` (~1.4 GB): fits next to the embedding
model on a 6 GB GPU and runs on CPU; larger sizes (4b, 8b) are for the comparison in M4. Thinking
is off (`think: false`): Qwen3's hidden reasoning is many times slower than the answer. Embeddings
`nomic-embed-text` (768 dimensions) with the `search_document:` / `search_query:` prefixes it was
trained with.
**Consequences.** Measured: ~30 tokens/s on CPU, ~97 tokens/s on a GTX 1660 Ti.

<a id="adr-2"></a>
## 2. Qdrant over its REST API

*2026-10 · Accepted; the re-indexing approach is superseded by [18](#adr-18)*

**Decision.** Qdrant in Docker, cosine distance, talked to over REST with a small client of our own
(see [5](#adr-5), [19](#adr-19)). Point ids are UUID5 of stable keys, so re-sending the same data
overwrites instead of duplicating.
**Originally,** re-indexing a package computed the embeddings first and only then replaced the old
points, so a failed embedding left the index intact. Generations ([18](#adr-18)) do this better.

<a id="adr-3"></a>
## 3. Chunking help pages

*2026-10 · Accepted*

**Decision.** The source is R's own text rendering of a help page (`tools::Rd2txt`), split into
sections. Every chunk starts with a header `package::topic - title` (+ aliases), so it makes sense
on its own. Sections are packed up to ~1500 characters; `Examples` get chunks of their own (code
answers different questions than prose); author sections are dropped; pages marked `internal` are
skipped at extraction.
**Consequences.** Chunking is an experimental variable (M5), so it lives in Python ([15](#adr-15)),
and its version is part of the index format ([13](#adr-13)).

<a id="adr-4"></a>
## 4. Retrieval evaluation: hit@k and MRR

*2026-10 · Accepted*

**Decision.** Each question lists the aliases of the pages that answer it; a hit is a chunk of a
topic with such an alias. Ranks are counted over chunks — what actually goes into the prompt — not
over unique topics.

<a id="adr-5"></a>
## 5. Dependencies only when they add something real

*2026-10 · Superseded by [19](#adr-19)*

HTTP to Ollama and Qdrant through `urllib`, without `httpx` / `requests` / `qdrant-client`: a few
simple JSON endpoints, so a library would only be a wrapper. This part still holds; the general
rule was broadened in [19](#adr-19).

<a id="adr-6"></a>
## 6. CPU or GPU as two commands

*2026-11 · Accepted*

**Context.** The Makefile used to detect a GPU by starting a trial container — it worked, but was
hard to read.
**Decision.** The choice is explicit: `make up` (CPU) and `make up-gpu`, which adds
`docker-compose.gpu.yml` (an NVIDIA reservation for Ollama). The GPU file is separate because on a
machine without NVIDIA the reservation makes `docker compose up` fail. A shell smoke test was
replaced by `rag check` in Python.

<a id="adr-7"></a>
## 7. All code in `src/`, by role

*2026-11 · Accepted*

**Decision.** `src/client/` is the R client (first called `src/extraction/`, renamed in
[23](#adr-23)); `src/rag/` is the Python package with subpackages by role: `ingestion/`,
`retrieval/`, `generation/`, `services/` (the only network I/O), `evaluation/`, `api/`.
Installed with uv (`uv_build`), run as `uv run rag`.
**Consequences.** The `src/` layout makes tests run against the installed package, not by accident
against files in the working directory. Keeping `services/` apart from the logic lets everything be
tested without the real services and lets a service be replaced without touching the rest.

<a id="adr-8"></a>
## 8. No comparison with cloud models

*2026-11 · Accepted*

Locality is a premise of the project. We compare local models of different sizes; a cloud model as
a reference point only if the supervisor asks for it.

<a id="adr-9"></a>
## 9. Observability: logging and MLflow

*2026-11 · Accepted*

**Decision.** Logs with the standard `logging` module (`print` only for the CLI's own output).
Traces of individual questions (MLflow Tracing) and experiments (MLflow Tracking) — one tool,
local, in compose. MLflow lives in a single module (`rag/observability/`); everything works without
it and the tests do not need it. Experiment results are also kept in `results/` (JSON, in git) —
the source of truth for the thesis.
**Alternatives.** Prometheus / Grafana / Langfuse — too much for one user on one machine.

<a id="adr-10"></a>
## 10. Principles of answer verification

*2026-11 · Accepted; details in `docs/design/verification.md` (M3)*

Deterministic checks first, the LLM only for corrections; the source of truth is the installed
version; a bounded loop (at most N corrections, time limits); code from the model runs only in an
isolated sandbox, never automatically in the user's session; every check gives a structured result
(metrics); the user sees what was checked and corrected. Functions and arguments are extracted with
R's parser, not with regular expressions.

<a id="adr-11"></a>
## 11. Tests against a real Qdrant (testcontainers)

*2026-11 · Accepted*

**Decision.** Integration tests use a real Qdrant in a container (testcontainers) instead of a fake
HTTP server or files on disk; one container and one shared collection per test run, emptied
between tests (creating a collection with its indexes takes seconds). Pure logic (parsing,
chunking, the sync protocol) is tested without Docker. Ollama is replaced by a deterministic fake
embedder — a real model means minutes of downloading and non-determinism.
**Consequences.** Without Docker, those tests are skipped, not failed.

<a id="adr-12"></a>
## 12. Python only in Docker; only R on the user's computer

*2026-11 · Accepted*

The user installs only R (and maybe RStudio) and Docker. During development Python also runs on the
host through `uv`; the milestones remove that need step by step (the service is in Docker since
[20](#adr-20), the R client on the host since [23](#adr-23)).

<a id="adr-13"></a>
## 13. Change detection hashes the input, not the vector

*2026-11 · Accepted*

**Context.** Embedding is by far the most expensive step; a re-index should embed only what changed.
**Decision.**
- Hashing a vector gains nothing: to compute it, the embedding must be computed first. The vector is
  a deterministic function of its input, so the input is hashed.
- **Package level:** the manifest `(package, Version, Built)` from `DESCRIPTION`. `Built` changes on
  every reinstall, even of the same version (e.g. from GitHub). Unchanged packages are skipped whole.
- **Chunk level:** `content_hash = sha256(embedder identity + text)` (the identity is the model and
  the document prefix: everything the vector depends on). Before embedding, a point with the same
  hash is looked up and its vector reused.
- **The chunker version is not part of the hash** but of the registry's `index_format` (chunker
  version + embedder identity + chunk size): a changed format makes every package be sent again,
  and the hashes keep the embedding to the chunks whose text actually changed.
- **The state of the index lives in Qdrant**, not in a file: a vectorless collection
  `<name>_packages`, one point per (library, package) — one source of truth that cannot drift from
  the index. (Qdrant supports collections without vectors; checked on v1.19.1.)

<a id="adr-14"></a>
## 14. Library sync from the host, triggered by changes

*2026-11 · Accepted; the transitional bind mount is superseded by [23](#adr-23)*

**Goal.** The user installs a package → the re-index starts by itself → the package is searchable.
**Decision (target, M2).** An R package on the host notices changes (session start,
`addTaskCallback()` after every command, a manual `sync()`) and sends the changed packages to the
API in Docker. R has no "after install" hook, but the callback checks the state of the libraries,
so it works the same for `install.packages`, `pak` and `renv`. The service never touches the
host's disk.
**Transitional (first version of M1):** the host libraries were bind-mounted read-only into the R
container. Replaced in [23](#adr-23): a mounted folder had to exist, and the set of folders was
fixed when compose started.
**Alternatives.** Extraction by the host's R, started from Python on the host — breaks [12](#adr-12).

<a id="adr-15"></a>
## 15. Thin R client, thick Python service

*2026-11 · Accepted*

**Context.** The author is not fluent in R, and has to understand and defend every line.
**Decision.** R does only what nothing else can: list the installed packages (`DESCRIPTION`) and
turn the compiled help database (`help/*.rdb`, R's internal format) into text; from M3 also the
symbol table. Every decision — what to send, batch size, chunking, hashes, embeddings,
consistency, removal, logging — is made in Python; the R client carries out the service's plan.
R code stays small and Python-like (named functions, `for` loops, lists), with `testthat` tests as
its specification. No parallelism in R until a measurement shows a bottleneck.
**Consequences.** Chunking can change (M5) without updating code on users' computers or
re-extracting every package.

<a id="adr-16"></a>
## 16. Sync over HTTP from the start, no intermediate files

*2026-11 · Accepted*

**Context.** The first plan wrote whole libraries to JSONL files, with an API to come later.
**Decision.** The final protocol right away: the client sends the manifest (a few KB), the service
answers with a plan (what to send, what it removed, the batch size), and each planned package goes
through `begin` → batches of pages → `commit`. Until `commit` the old version is current; an
interrupted transfer is simply asked for again. Each endpoint answers only after the batch is
stored — natural backpressure, with no job queue and no status polling.
**Alternatives.** Files: throw-away work, they grow with large libraries, and need tricks
(`.partial` files) so that an interrupted extraction does not look complete.

<a id="adr-17"></a>
## 17. Pydantic for data at the boundaries

*2026-11 · Accepted*

**Decision.** Everything that crosses a boundary of the system — what the R client sends, registry
entries, the service's answers — is a pydantic model in one file, `rag/schemas.py`. FastAPI
validates requests with them for free: a missing, empty or unknown field (e.g. a typo in the R
client) is a readable `422` before any of our code runs. The models are immutable and compare by
value, so the sync plan compares a reported installation with the stored one with a plain `==`.
Internal types that never leave the process (`Chunk`, `Point`, `Hit`) stay dataclasses.

<a id="adr-18"></a>
## 18. Incremental indexing: generations, activated at commit

*2026-11 · Accepted*

**Decision.**
- Each version of a package is its own *generation* of points (a hash of `built`, the extractor
  version and the index format), written as inactive.
- `commit` first activates the new generation, then deletes the old one: searches (`active: true`)
  see one version or, for a moment, both — never neither, never a mix.
- An interrupted transfer leaves the old generation active and the registry still naming it, so the
  next plan asks for the package again; `begin` removes inactive leftovers; a retried batch is
  harmless (same ids, vectors from the hashes).
- Payload indexes only for the fields that are filtered on (`library`, `package`, `generation`,
  `content_hash`, `aliases`, `active`): each costs ~0.5 s when a collection is created. Creating
  them without waiting does not help — it moves the cost to the first write (measured: 4 s).
**Alternatives.** Updating in place (the same ids for the new version) — during a transfer, and
after an interrupted one, the index would mix pages of two versions.

<a id="adr-19"></a>
## 19. Dependencies: an industry standard or a real gain

*2026-11 · Accepted; supersedes [5](#adr-5)*

**Decision.** An external library is used when it is an **industry standard** or **clearly makes
the job easier or faster** (pydantic, FastAPI, numpy, BM25, …). We do not rewrite by hand what a
mature library does well: a standard is understandable to others by definition. Only thin wrappers
that add nothing are avoided: the clients of Ollama and Qdrant stay on `urllib` (a few JSON
endpoints, easy to replace in tests). Every new dependency gets a note here.

<a id="adr-20"></a>
## 20. The HTTP API of the sync

*2026-11 · Accepted*

**Decision.**
- One endpoint per step of the indexer: `POST /sync`, `/packages/begin`, `/packages/pages`,
  `/packages/commit`, and `GET /health` (which also reports the `index_format`, so a client can see
  that a model change will force a full re-index). Request bodies are the models of `schemas.py`;
  every package step carries the whole installation, so the server keeps no session.
- Handlers are plain `def`, not `async`: indexing blocks on HTTP calls to Ollama and Qdrant, so
  FastAPI runs each handler in a worker thread.
- Errors: `422` naming the field (`extra="forbid"` catches typos in the client); `503` when Ollama
  or Qdrant is down (safe to retry); at most 500 pages per request.
- Logging: a middleware logs every request (method, path, status, time); `/health` only at DEBUG,
  since the health check polls it every 5 s. The indexer logs the details (plan, commit, batches).
- Run with `rag serve` (uvicorn); in Docker the `rag` service, built by the root `Dockerfile`
  (the build context needs `pyproject.toml` and `uv.lock`).
- Dependencies: **FastAPI** and **uvicorn** (the standard; validation and `/docs` for free); in
  tests, `TestClient` with **httpx2** (Starlette's recommended successor of `httpx`).
**Alternatives.** A server on the standard library's `http.server` — validation, error codes and
API documentation written by hand: exactly what FastAPI does well.

<a id="adr-21"></a>
## 21. The R client over HTTP

*2026-11 · Accepted*

**Decision.**
- Files by role: `extract.R` reads the installed packages (no network), `api.R` holds the
  conversation with the API. The client makes no decisions: it sends the manifest and does what the
  plan says.
- `api_post()` is the only place with `httr2`: JSON bodies, up to 3 attempts on `503` (safe, since
  the API is idempotent), and on an error the service's own explanation (e.g. which field is wrong).
- A package that fails: a message and on to the next one; with no `commit` the old version stays
  active and the next sync asks again. `sync` exits with an error if anything failed.
- `testthat` tests with `httr2::local_mocked_responses`: a fake API records the requests; the tests
  check the order of the conversation, the batch sizes and that the fields match the schemas,
  without Docker or Python.
**Consequences.** Nothing is written to disk on the way.

<a id="adr-22"></a>
## 22. Tests by level: unit, integration, contract, e2e

*2026-11 · Accepted*

**Decision.**
- A folder per level (`tests/unit`, `integration`, `contract`, `e2e`), Python and R together
  (`tests/<level>/r/` for testthat): the level shows in the path, not in the language. Every
  folder says in its `__init__.py` what it covers and what it needs.
- The contract between R and Python: shared example requests (`tests/contract/examples/*.json`).
  Python checks that the API accepts them; R checks that the client sends requests of the same
  shape (the same fields at every level). A change on one side that the other does not follow
  breaks a test instead of a user's sync.
- e2e on the real stack, but with its own API container and a throwaway collection, so the test
  never touches the user's index. Not part of `make test` (needs `make up`, takes ~30 s).
- The R tests run in their own container (`r-test`, the same image as the R client) that mounts
  only the code and the tests — no host libraries, no running services.
**Consequences.** Every new feature gets tests at every level it concerns.

<a id="adr-23"></a>
## 23. R client on the host; `init` / `doctor`; two modes

*2026-11 · Accepted; supersedes the bind mount of [14](#adr-14)*

**Context.** Bind-mounting the host's libraries into a container meant the folders had to exist
(the personal library appears only with the first `install.packages()`), and the set was fixed —
no way to point at any folder (an addin, `renv`) without changing `docker-compose.yml`.
**Decision.**
- **The R client runs on the host** (part of M2 moved into M1): the user's R sees every folder, and
  `.libPaths()` lists only libraries that exist. No container mounts host folders.
- **A library is its path** (absolute, with `/`). Chosen in `init` and saved as `RDOCS_LIBRARIES`
  (separated like `R_LIBS`: `:`, or `;` on Windows); if not chosen, `.libPaths()`. One place makes
  that choice (`selected_libraries()`), which the addin will replace.
- **`init` and `doctor` are the same checks** (`CHECKS` in `src/client/setup.R`): each returns a
  result, a hint and an optional fix. `doctor` reports; `init` offers the fixes. A new requirement =
  a new check and a row in the requirements table of [setup.md](setup.md).
- **Nothing without consent:** installing R or httr2 and starting the services only after a "yes";
  with no terminal, the answer is always "no".
- **The bootstrap is two small scripts** (`init.sh` for Linux and macOS, `init.ps1` for Windows),
  because no language is present everywhere before R is installed; they only check for R. The rest
  is R — the same on every system, and it moves straight into the R package (M2) and the addin (M6).
- **`GET /health` reports the dependencies** (Qdrant, Ollama, models), so every client — `doctor`,
  the addin, `curl` — sees the same thing. Always `200` while the API runs (Docker's health check),
  `degraded` with the reason.
- **Docker mode** (`make sync-docker`): the same client in a container, on the Docker library only,
  from a dated CRAN snapshot — for anyone without R, and as a **fixed evaluation corpus**, the same
  on every machine regardless of what anyone has installed.
- `src/extraction/` renamed to `src/client/`: it is the whole R client now.
- Configuration in the project's `.env` for now; in M2 it moves to `tools::R_user_dir("rdocs", "config")`.
**Alternatives.** Python for the bootstrap (breaks [12](#adr-12)); a single shell script (no shell on Windows).

<a id="adr-24"></a>
## 24. Disappearing libraries: the client decides, only about its own

*2026-11 · Accepted*

**Decision.**
- The service remembers the known libraries (collection `<name>_libraries`: path and origin); before
  a sync, the client checks whether their folders still exist (`dir.exists`) — only it can see its disk.
- **Origin** (`host:<computer>` or `docker`): a client judges only libraries it indexed itself.
  Otherwise a sync on the host would delete the Docker library (the evaluation corpus), since
  `/libraries/docker` does not exist on the host.
- Only a **folder that is gone** is dropped. A library that still exists but is no longer chosen is
  kept, with a message showing the `forget` command: with several projects on one computer each
  sees different libraries, so "not chosen here" does not mean "not needed".
**Alternatives.** The client sends the full list of its libraries and the service drops the rest —
projects would delete each other's libraries.

<a id="adr-25"></a>
## 25. `rag ask`: with and without RAG differ only in the prompt

*2026-11 · Accepted*

**Decision.** With RAG, the model gets the question and the `k` closest chunks of the documentation
of the **installed versions**, labelled `[package::topic] (package version)`, and is told to answer
from them and cite them. Without RAG, the question alone. The same model, the same question — so the
comparison measures exactly what the documentation adds (the research question). An empty search
result is an explicit "no documentation found" rather than an empty context, so the model says it
does not know instead of guessing. No verification yet ([10](#adr-10), M3).
**Consequences.** First example, `reframe()` from dplyr 1.1.4: without RAG the model invented what
the function does and an argument; with RAG it answered from the documentation and cited it.

<a id="adr-26"></a>
## 26. The version of the R reading code is part of the installation

*2026-11 · Accepted*

**Context.** The first real sync showed that pages running R code while rendering (`\Sexpr`, e.g.
`generics`) load their own package, which R finds only on `.libPaths()` — `generics` was indexed with
0 pages. After the fix, the registry still considered the package current: a change in the R reading
code changes the text without changing the installation.
**Decision.**
- The library being read is put on `.libPaths()` for the time of reading.
- `EXTRACTOR_VERSION` in `src/client/extract.R` is a field of the installation. Every request carries
  the installation anyway, so the server stays stateless and the "is it current" comparison works
  unchanged. It is part of the generation key: re-sending creates a new generation, and the old one
  stays searchable until `commit`.
- Registry entries from before this change read as version 0, so they are sent again.
**Consequences.** Measured: re-sending 11 packages (1183 chunks) with unchanged text took 14.3 s
instead of the 5 min 29 s of the first sync — not one vector had to be computed again.
**Alternatives.** The extractor version in the server's `index_format` — it is a version of the
client's code, which the server does not know.

<a id="adr-27"></a>
## 27. First answer comparison: version-dependent questions, graded by required code

*2026-11 · Accepted*

**Context.** The checkpoint needs a first number for the research question (does RAG improve the
answers?) before the full evaluation of M4, which needs executable tasks and expected results.
**Decision.**
- A question set (`eval/answers/versions.json`) of things added in recent versions of the indexed
  packages (dplyr 1.1, stringr 1.5, data.table 1.15, httr2 1.0): where knowing the *installed*
  version matters, and where a small model is least likely to know the answer.
- `rag compare` asks each question with and without RAG (the same prompt otherwise, [25](#adr-25)).
  An answer counts as correct if it contains every required piece of code (`mentions`, e.g.
  `pick(` or `.by`), matched as a whole name. For each answer with RAG it also records whether a help
  page that answers the question was retrieved, so a wrong answer is attributed either to retrieval
  or to the model.
- Generation is deterministic (temperature 0, fixed seed), so a run can be repeated and the two
  answers to a question differ only because of the documentation.
- Every answer is saved in full in `results/` (in git), to be read and judged by hand.
**Consequences.** A cheap, automatic, repeatable proxy. It can be fooled both ways: an answer that
names the function but uses it wrongly counts as correct; one that solves the task another way
counts as wrong. Hence the saved answers, and executable tasks in M4.
**Alternatives.** An LLM as the judge — another model's errors on top, and no local model strong
enough; grading by hand only — not repeatable as the set grows.

<a id="adr-28"></a>
## 28. Function signatures from the documentation, checked against the code

*2026-11 · Accepted; details in [design/verification.md](design/verification.md)*

**Context.** Checking answers for functions and arguments that do not exist (M3) needs the
exported functions of each installed package and their arguments. They are in the indexed help
pages, but only as text for similarity search, which cannot answer "does this exist".
**Decision.**
- The R client reads the signatures from the documentation without loading the package:
  `NAMESPACE` (`parseNamespaceFile`) and the Usage sections, parsed by the parser `R CMD check`
  uses. They travel with the help pages and are stored per generation, like the chunks.
- How far this is from the code is measured with `tools::codoc()`: a test on tricky cases, and the
  same check over the whole corpus as a number.
- The switch to reading the signatures from the code (variant b: `getNamespaceExports`, `formals`)
  is decided by hand, after reading the divergence report, and recorded in an ADR. Nothing
  switches automatically. Guideline, fixed before measuring: above about 5% of the exported
  functions rejected for a call the code accepts.
**Alternatives.** Reading from the code from the start: exact, but it loads every package (slower;
fails for packages built for another R version). Matching names in the indexed text: no structure,
so no reliable yes or no.
**Consequences.** Signatures describe what was documented. Measured with `make signatures` on the
host's R installation (43 packages, 5,496 exports): 0 functions whose documented arguments differ
from the code, and 333 exported functions without a Usage entry (aliases, operators), which can
only be checked for existence. `tools::codoc()` also found none in the Docker library. CRAN runs
this check on every package it accepts, so only packages from outside CRAN can diverge. Decided
after reading the report: variant (a). `EXTRACTOR_VERSION` becomes 3, so every package is sent
again once, with every vector reused.

<a id="adr-29"></a>
## 29. Checking the code of answers: tree-sitter, resolved as R resolves calls

*2026-11 · Accepted; details in [design/verification.md](design/verification.md)*

**Context.** To count hallucinated functions and arguments, the R code of an answer has to be
parsed ([ADR 10](#adr-10): a real parser) in the service, which has no R. Every call in the first
comparison was bare (`summarise()`, never `dplyr::summarise()`), so which package a call means has
to be decided first.
**Decision.**
- **Parser:** tree-sitter with its R grammar (`tree-sitter`, `tree-sitter-language-pack`), a
  widely used parser library. It parses incomplete code, which answers often are. In a spike on the
  30 answers of the first comparison, it agreed with R's parser on which blocks parse.
- **Resolving a call** (`rag/verification/calls.py`) as R does:
  - the packages attached with `library()`/`require()`, the last one first, then R's default
    packages;
  - masking follows from that order;
  - functions the code defines, and parameters of functions it defines, are skipped.
- **Kinds of result:**
  - a function no installed package has is a hallucination;
  - an argument the function does not have is a hallucination, unless the function takes `...`.
    An unambiguous abbreviation is accepted, as R accepts it;
  - a function that exists but whose package the code never attaches is counted separately
    (missing `library()`), not as a hallucination;
  - each problem counts once per answer.
- **Console output** pasted into a code block (`[1] ...`) is not code.

**Consequences.**
- The first check of the 30 saved answers found two bugs in the checker, both fixed:
  - base's primitives (`c`, `sum`, `list`) were missing from its exports. They are not in
    `base.rdx`. `EXTRACTOR_VERSION` 4 adds them from the documentation, including
    `\special{return(value)}`;
  - a repeated hallucination was counted on every call.
- After the fixes: answers with a hallucinated function or argument, 4 of 15 without RAG and 0 of 15
  with RAG.
- Known blind spot: a bare call is looked up in every installed package, so an answer using a
  function from another package that happens to have that name is not flagged. Examples are
  `invoke()`, which "is" `rlang::invoke`, and `parallel()`, which "is" `lattice::parallel`.

**Alternatives.**
- Regular expressions: miss nesting, strings, comments and definitions.
- R in the service's container: a second runtime only for parsing.
- Asking the R client to parse: answers are checked in the service.

<a id="adr-30"></a>
## 30. The verification loop, and four modes to measure it

*2026-12 · Accepted; details in [design/verification.md](design/verification.md#the-correction-loop)*

**Context.** The check of [ADR 29](#adr-29) finds hallucinated functions and arguments, missing
`library()` calls and code that does not parse, but the user still gets the faulty answer.
**Decision.**
- **The loop:** when the check finds a problem, the model gets the same prompt, its own answer and
  the problems, and answers again. At most 2 corrections.
- **The message says what exists instead:**
  - for an unknown argument, the function's arguments;
  - for an unknown function, the closest existing names (`difflib` from the standard library).
- **Which answer is kept:** the attempt with the fewest problems, the earliest of equals. A
  correction never makes the answer worse.
- **Measured in four modes:** without/with RAG × without/with verification. A verified mode starts
  from the same first answer as its unverified one, so the two differ only by the corrections. The
  cost (corrections and seconds per answer) is recorded.
- **What the fourth mode asks:** without RAG but with verification. Can checking against the
  installed signatures replace the documentation in the prompt, which is cheaper? Or is the
  documentation needed?

**Consequences.**
- First example, without RAG: with a bare "does not exist", the model replaced one invented
  function (`str_case_equal()`) with another (`str_compare()`). With the closest existing names,
  one correction gave the real `str_equal()`.
- What the loop cannot fix is meaning (the right function used wrongly); that needs running the
  code (M4).
- The first run with four modes (`results/compare-versions-20261212-075939Z.json`, before
  [ADR 31](#adr-31)):

  | Mode | Correct | Hallucinating | Missing `library()` | Seconds per answer |
  |---|---|---|---|---|
  | without RAG | 0% | 27% | 20% | 8.4 |
  | with RAG | 67% | 0% | 60% | 10.5 |
  | without RAG + verification | 0% | 7% | 7% | 16.5 |
  | with RAG + verification | 67% | 0% | 33% | 27.4 |

  - Verification removed most hallucinations even without the documentation: `join()`,
    `str_case_equal()`, and httr's `POST()`/`status_code()` became real httr2 functions.
  - It does not make an answer correct, because the required function is still unknown to the model.
  - Two fixes followed from what it did not correct:
    - similar names are now looked for also in R's default packages, as R searches them
      (`any_duplicated()` -> base's `anyDuplicated()`);
    - a missing `library()` is now worded as what to do ("Add `library(dplyr)` at the start of the
      code"). Five answers with RAG had kept ignoring the descriptive wording.
- After both fixes, in a reproducible run (`results/compare-versions-20261212-082316Z.json`), the
  missing `library()` calls with RAG went from 47% to 0%. Seconds per answer with RAG +
  verification fell from 27.4 to 16.4, because fewer corrections were needed and they worked.

**Alternatives.**
- More corrections: each costs a full generation, and the example shows the gain comes from what
  the message says, not from the number of attempts.
- Keeping the last attempt: it can be worse than an earlier one.

<a id="adr-31"></a>
## 31. Reproducible runs: every answer computed from scratch

*2026-12 · Accepted*

**Context.** [ADR 27](#adr-27) made generation deterministic (temperature 0, a fixed seed), and two
runs two weeks apart gave identical answers. A third run, with the verification loop, gave
different first answers for 29 of 30 questions. The model, its weights, the prompts and the
retrieved sources were all unchanged.

The cause, found by experiment: Ollama keeps the beginning of the previous prompt and does not
compute it again. A prompt that starts like the one before is computed differently, and rounding
differences change the answer:

| Right before the prompt | Same answer as the reference? |
|---|---|
| an unrelated prompt | yes |
| the same prompt | no |
| a prompt with the same beginning (the same instructions) | no |

The first two runs had the same history of requests. The third one had corrections, whose
prompts begin like the question, and a few manual questions before it. Ollama has no option to
turn this off: `cache_prompt` is rejected as an invalid option.

**Decision.** A reproducible run (`OllamaLLM(..., reproducible=True)`, used by `rag compare`) first
sends a short prompt that shares nothing with ours ("Reply with one word: ok.", one token). Every
answer is then computed from scratch. Checked: after this reset, the answer was identical whatever
came before it. `rag ask` does not do this, since it is not a measurement.

**Checked by a test** (`tests/e2e/test_reproducibility.py`, real model, about 4 minutes on a CPU):
- without the reset, the same prompt right after itself gets another answer. This shows the
  problem is real, so the test of the fix is not empty; if it ever stops failing, the reset may
  have become unnecessary;
- with the reset, the answer is the same right after itself and after a prompt with the same
  beginning;
- with the reset, the same questions in the opposite order get the same answers;
- a freshly loaded model gives the same answer after different histories of requests.

**Second step, from the next runs.** With the reset, two runs on the same day still differed in 3 of
15 first answers. Repeating those questions gave identical answers, and they matched the later run
every time, also right after reloading the model. The earlier run had used a model process that had
served many other requests before; a freshly loaded one answered like the later run. So
`rag compare` also starts by unloading the model (`keep_alive: 0`): every run begins from a freshly
loaded model, whatever it served before. This costs a few seconds per run.

**Checked across runs and hardware:**
- Two GPU runs gave the same 60 answers.
- Runs on the CPU gave the same answers, as did repeated questions after reloading the model.
- Between CPU and GPU the texts differ (different arithmetic), but the "correct" verdict was the
  same for all 60 answers.
- Results are therefore reproducible on the same hardware; a run records which hardware it used.
**Consequences.**
- A run's answers no longer depend on the order of the questions or on what ran before.
- The cost is one short request per answer, a fraction of a second.
- Runs from before this decision were each valid, but reproducible only with the same history of
  requests: `results/compare-versions-20261212-075939Z.json` is not comparable answer by answer
  with the earlier two.
- For the thesis: temperature 0 and a seed are not enough for reproducible LLM results; the
  serving engine's caching matters too.

**Alternatives.**
- Restarting the model before each answer: seconds per answer.
- Varying the prompts so that none shares a beginning: it changes what is measured.
- Accepting the variation and repeating runs: possible, but it measures noise rather than removing
  it.
