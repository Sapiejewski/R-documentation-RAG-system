# Roadmap

A living document: order and scope change when a better idea comes up or results show something
unexpected. No dates — what matters is the order.

Principles:
- **Measure first, then improve.** Retrieval improvements follow from evaluation results, not hunches.
- **Every milestone ends with a number** that can be shown at the defence (see "Gain"; the measures:
  [goal.md](goal.md#measures-of-gain)).
- **Direction of the architecture:** the user's computer eventually needs only R and Docker
  ([architecture.md](architecture.md)).
- **Logging and observability are a goal of the whole project, not one milestone.** Every new
  feature logs what it did and how long it took (`logging`); from M3 on, every step of a question
  is also traced (MLflow: traces and experiments).
- **Tests grow with the code**, at every level they concern: unit, integration, contract, e2e.
- One task = one branch = one or a few small commits.

## M0 — Foundations ✅

Pipeline (R extraction → chunking → embeddings → Qdrant → search), retrieval evaluation (hit@k,
MRR), `src/` layout, a simple Makefile (CPU/GPU), `rag check`, pytest, ruff.

**Gain:** retrieval baseline on stringr — 16 questions, hit@1 94%, MRR 0.938.

## M1 — Library sync over an HTTP API ✅ (except the items below)

The final protocol from the start, with no intermediate files: a thin R client sends only what the
service asks for. What was built:

- **First run in one command:** `make init` / `.\init.ps1` — the bootstrap finds R (installs it
  only with consent); the rest in R: checks with fixes, choice of libraries, starting the services;
  `make doctor` — the same checks as a report ([setup.md](setup.md)).
- **R client on the host** (`make sync`), libraries identified by path, chosen in `init`
  (default `.libPaths()`); **Docker mode** (`make sync-docker`) for anyone without R and as a fixed
  evaluation corpus. No container mounts host folders.
- **`rag` service** in Docker with an HTTP API (FastAPI): `/sync`, `/packages/{begin,pages,commit}`,
  `/libraries`, `/libraries/forget`, `/health` (with the state of Qdrant, Ollama and the models).
- **Change detection on three levels:** package installation `(version, built, extractor)`, index
  format, chunk text (`content_hash`) — embedding only for texts not seen before.
- **Consistency per package:** generations, the old version searchable until `commit`; an
  interrupted transfer is asked for again on the next sync.
- **Libraries that disappear** are dropped by the next sync — only those of the client's own origin.
- **Logging** of every API request and every synced package (`make logs`, `LOG_LEVEL`).
- **Tests by level** in `tests/` (unit, integration with a real Qdrant via testcontainers, contract
  checked from both the R and the Python side, e2e on the whole stack in both client modes).

Measured on CPU, Docker mode, stringr + dplyr + data.table with dependencies (11 packages,
386 pages, 1183 chunks):

| Sync | Time |
|---|---|
| first sync | 5 min 29 s (embedding ≈ 3.6 chunks/s — almost all of the time) |
| no changes | 2.7 s |
| every package re-sent, text unchanged (new extractor version) | 14.3 s — every vector reused (≈ 23×) |

Measured on CPU, host mode (R 4.3.3 on Linux Mint 22.3): base R and the personal library
(43 packages, ≈ 10 360 new chunks):

| Sync | Time |
|---|---|
| first sync | 43 min 23 s (≈ 4.0 chunks/s; the R client used under 1 min of CPU — the rest is embedding) |
| no changes | 1.0 s |
| one package installed (`praise`: 2 help pages, 4 chunks) | 1.4 s |
| that package removed | 1.0 s — dropped from the index |
| every package re-sent, text unchanged (extractor 3: + function signatures) | 1 min 41 s — every vector reused; 7,230 signatures stored. Now the R client is most of it (1 min 8 s of CPU): rendering help pages as text (`base`: 8.2 s for 433 pages), reading the signatures (`base`: 1.4 s for 1,158) |

The largest packages dominate the first sync (`stats` 1158 chunks ≈ 5 min, `utils` 591,
`survival` 429). End-to-end tests pass in both client modes (`make test-e2e`, 55 s).

Still open:
- [x] Host mode live: base R and the personal library; install and remove a package → sync, timed
- [ ] Check `init.ps1` and the whole flow on Windows; check the flow on macOS
- [x] GPU vs CPU, on the charger, the same power profile (balanced), NVIDIA GTX 1660 Ti 6 GB vs the
      laptop's CPU (8 threads):

      | | CPU | GPU | Gain |
      |---|---|---|---|
      | embedding (the same 300 chunks) | 3.3 chunks/s | 6.8 chunks/s | 2× |
      | generation (qwen3:1.7b) | 28 tokens/s | 136 tokens/s | 4.9× |
      | `make compare`, four modes, 15 questions | 8 min 10 s | 2 min 22 s | 3.5× |
      | seconds per answer, RAG + verification | 15.7 | 3.0 | 5.2× |

      - Embedding gains less: the model is small, and with batches of 50 the requests take a large
        share of the time.
      - On battery the card stays in power state P5 (memory at 810 MHz) and is no faster than the
        CPU. Speed measurements need the charger.
      - Runs: CPU `results/compare-versions-20261212-091609Z.json`; GPU `...-092713Z.json` and
        `...-092952Z.json` (from now on each run records its processor itself).
      - Reproducibility ([ADR 31](decisions.md#adr-31)): two GPU runs gave the same 60 answers, and so
        do runs on the CPU. Between CPU and GPU the texts differ (different arithmetic), but the
        "correct" verdict was the same for all 60, and so were the shares of correct answers.
      - The hallucination share without RAG was 27% on the CPU and 13% on the GPU, i.e. 4 answers vs 2
        out of 15: with 15 questions, a few answers move such a share a lot. One more reason for
        the larger question set of M4.

**Gain:** sync time — full re-index vs package level vs package + chunk level; where the bottleneck
is (R extraction, transport, embedding): embedding.

## Checkpoint `v0.1.0`: demo for the supervisor

Show the working flow and the **first answer to the research question** (does RAG improve the
answers?), then agree with the supervisor on the direction (methodology of M4, scope of M6).

- [x] `rag ask` with `--no-rag`: an answer from the documentation with sources (`package::topic`)
      vs the model alone — a slice of M3 without verification. First example: `reframe()` (dplyr 1.1) —
      without RAG the model invents what it does and an argument; with RAG it answers from the
      documentation and cites it
- [x] 15 questions where the package version matters (`eval/answers/versions.json`) and `make compare`:
      a with/without-RAG table, every answer saved in `results/` ([ADR 27](decisions.md#adr-27))
- [x] The first run of `make compare`: the numbers, and a read through the answers (below)
- [x] [`docs/demo.md`](demo.md): the demo script, preparation (warming up the models), questions for the supervisor

First run (qwen3:1.7b on CPU, k = 5, deterministic; `results/compare-versions-20261115-130658Z.json`):

| | Without RAG | With RAG |
|---|---|---|
| answers with the required code | 0 / 15 (0%) | 11 / 15 (73%) |
| seconds per answer | 9.1 | 11.2 |

Reading the answers:
- Without RAG the model never named the function that was asked about, and it often answered with
  confident inventions: `summarize()` as a different function from `summarise()`, a non-existent
  `invoke()` in dplyr, `case_when()` for a data.table question.
- Of the 4 wrong answers with RAG, 2 are retrieval misses: `pick()` was 6th (just outside k = 5);
  `fcase()` was 19th, because the question mentions `fifelse()` and pulls in that page and dplyr's
  `if_else()`. In 2 the right page was given to the model: once it still answered wrongly (`.by`,
  it suggested `reframe()` instead), and once the question proved ambiguous (`let()`: the model's
  functional form `` `:=`(...) `` is also an answer to it).
- In 1 the answer was correct although the expected page was not retrieved: `reframe()` is also
  described on the `summarise()` page, which was.
- Caveats: 15 questions, one small model, an automatic proxy for correctness, and questions chosen
  where the installed version matters — the case this project is built for.

**Gain:** the first measurable with/without-RAG difference on examples that show what sets the
project apart (installed versions); the supervisor's decisions on methodology before M4.

## M2 — R package on the host: automatic sync

- [ ] The R client as an R package (`rdocs`): `setup()`, `doctor()`, `sync()`; configuration in
      `tools::R_user_dir()` instead of `.env`
- [ ] Triggers: session start, `addTaskCallback()` (after every command; a cheap check for changes),
      manual `sync()`
- [ ] Sending in a background R process — does not block the user's console
- [ ] Project libraries (`renv`)

**Gain:** time from `install.packages()` to the package being searchable.

## M3 — Answers with a verification loop

- [x] A design document [`docs/design/verification.md`](design/verification.md) (levels of checks,
      function signatures, measures) before code
- [x] Function signatures at extraction: exported functions and their arguments in the installed
      version, from the documentation (`NAMESPACE` + Usage), stored per generation in
      `<name>_signatures`; `make signatures` compares them with the code: 0 of 5,496 exports differ
      ([ADR 28](decisions.md#adr-28))
- [x] Hallucination measure in `rag compare`: unknown functions and arguments in the answers, with
      vs without RAG — before the loop, so that the loop has a number to improve. Calls resolved
      as R does ([ADR 29](decisions.md#adr-29)). `make compare` (7 min 44 s on CPU,
      `results/compare-versions-20261128-131317Z.json`):

      | | Without RAG | With RAG |
      |---|---|---|
      | answers with the required code | 0 / 15 | 11 / 15 |
      | answers with a hallucinated function or argument | 4 / 15 (5 in all) | 0 / 15 |
      | answers missing a `library()` call | 3 / 15 | 8 / 15 |
      | code that does not parse (console output aside) | 0 / 15 | 0 / 15 |

      All 30 answers are identical to those of the first run two weeks earlier. That held because
      both runs had the same history of requests; since [ADR 31](decisions.md#adr-31) every answer is
      computed from scratch, so a run no longer depends on what ran before it
- [x] Verification loop: syntax → calls → do they exist in the installed version; a correction with
      the concrete problem and what exists instead, at most 2 corrections; the best attempt is kept
      ([ADR 30](decisions.md#adr-30)); `rag ask --verify`
- [x] `make compare` with four modes: without/with RAG × without/with verification (11 min 12 s on
      CPU, reproducible per [ADR 31](decisions.md#adr-31), `results/compare-versions-20261212-082316Z.json`):

      | Mode | Correct | Hallucinating | Missing `library()` | Corrections/answer | Seconds/answer |
      |---|---|---|---|---|---|
      | without RAG | 0% | 33% | 20% | — | 8.7 |
      | with RAG | 73% | 0% | 47% | — | 10.9 |
      | without RAG + verification | 0% | 13% | 0% | 0.7 | 16.3 |
      | with RAG + verification | 73% | 0% | 0% | 0.5 | 16.4 |

      - RAG makes answers correct and removes hallucinations; verification removes most remaining
        problems but cannot make an answer correct.
      - Left after verification without RAG: httr's `POST()`/`status_code()`, which have no
        similarly named httr2 function (the model does not know the newer API at all), and an `in()`
        whose suggested names (`sin()`, `min()`) were noise.
- [ ] An API endpoint for questions (`POST /ask`); `rag ask` from the checkpoint as the CLI
- [ ] MLflow Tracing: a trace of every question (retrieval, generation, verification)

**Gain:** a working assistant; how many hallucinations verification catches; what it costs in time.

## M4 — Evaluation of answers — the main results

- [ ] A set of tasks with executable R code and expected results (`eval/answers/`)
- [ ] Questions that depend on the package version (arguments added or removed between versions)
- [ ] Comparison: the four modes (without/with RAG × without/with verification) × several sizes of a local model
- [ ] MLflow Tracking for the runs; results also in `results/` (JSON, in git)

**Gain:** how much RAG and verification raise the share of correct answers and reduce
hallucinations; whether **a small model with RAG matches a large one without it** (cheaper
hardware, less memory, faster).

## M5 — Retrieval optimisation

- [ ] Chosen from the M4 results: hybrid with BM25, a reranker, other chunking, other embeddings
- [ ] Every improvement as a before/after experiment
- [ ] **Dependencies in the index.** `install.packages("dplyr")` also installs its dependencies
      (tibble, vctrs, rlang, pillar, …), and today every package in a library is indexed. Most
      indexed packages are such dependencies: 8 of the 11 in the Docker library, 12 of the 14 in
      the personal library used for the host-mode measurements. This costs:
      - first-sync time, since embedding is almost all of it;
      - index size;
      - noise in retrieval: a data.table question about `fcase()` retrieved `vctrs::vec_if_else`.

      R does not record which packages were installed on purpose, so it has to be inferred. And
      some dependencies are used directly (`tibble()`, `rlang::abort()`).

      Proposed solution: **leaves first**. A leaf is a package that no other installed package
      depends on, which approximates "installed on purpose".
      - The R client adds each package's `Depends`/`Imports` (from `DESCRIPTION`) to the manifest.
        The service computes the leaves (the decision stays in Python).
      - Two variants: index only the leaves, or index everything but sync the leaves first and
        rank dependencies lower in retrieval.
      - Measure before choosing: full index vs leaves only, on hit@k, `make compare`, sync time and
        chunk count. Keep the full index if it is not worse.

      This needs no M4 results and can be done earlier, with the current question sets.

**Gain:** the gain in hit@k / answer correctness per improvement, with its cost (time, memory).

## M6 — RStudio addin

- [ ] UI on top of the R package from M2: a question about the selected code or the last error
- [ ] The answer in a panel (Shiny gadget) with sources and the verification result

**Gain:** the demo for the defence; the assistant where R programmers actually work.

## M7 — Usability study

- [ ] A task scenario, a few participants, with and without the assistant
- [ ] Freezing the results

**Gain:** time to solve a task and the share of solved tasks, with the assistant vs without.

## M8 — Writing

## Deployment beyond the local one (optional, but a priority among the optional items)

These are optional, but they matter: next after the main plan, they are the first to take up. The
project runs locally, and that stays the main mode: no cloud service, and the user's code and
list of packages never leave the computer ([goal.md](goal.md), [ADR 8](decisions.md#adr-8)). Two
further ways to serve the same backend, if time allows. Neither replaces the local one.

- [ ] **An MCP server.**
  - What it is: MCP (Model Context Protocol) is an open standard by which AI assistants call
    outside tools. Clients include Claude Desktop, Claude Code, Copilot in VS Code, Positron
    Assistant, Cline and Continue.
  - What it would expose: the service's abilities as tools, e.g. `search_r_docs` (documentation of
    the installed versions) and `check_r_code` (calls checked against the installed signatures, with
    what exists instead). Any MCP client would then gain them.
  - Cost: a thin layer over what exists, in Python, in the `rag` container, with the official `mcp`
    library.
  - Limit: the model on the other side has to use tools well, which takes a larger model than
    qwen3:1.7b. It answers a different question than the measured pipeline (the model decides when
    to look things up), so it is a demo of reach, not a result.
  - Related work: Posit's `mcptools` and `btw` already give MCP clients R documentation. They have
    no index of versions, no sync and no checking of code.
- [ ] **A remote server** (a university or team server, or a cloud machine).
  - The code mostly allows it already: the service is in Docker behind HTTP, and the R client takes
    the API address from `RAG_URL`.
  - Still needed:
    - authentication and HTTPS (today the API has none, because it listens on 127.0.0.1 only);
    - an index per user (today all libraries share one, so users' packages would mix in search);
    - backups of the volumes.
  - Hosting cost, approximate: without a GPU, tens of dollars a month, but as slow as a laptop's
    CPU. With a GPU running all the time, hundreds of dollars a month, less if it runs only when
    used.
  - Main cost: the user's code and packages leave the computer. It makes sense for a team that
    shares a server it trusts, not as the default.

## Ideas (to consider, outside the plan)

- Agentic RAG: the model calls tools itself (`search_docs`, `get_help`, `run_r`) — compared with the fixed pipeline.
- Positron (Posit's IDE with VS Code-style extensions) instead of, or next to, the RStudio addin.
- Watching library folders (polling) as another sync trigger.
- Sending batches in parallel from the R client — only if measurements show it is the bottleneck
  (so far: embedding is).
