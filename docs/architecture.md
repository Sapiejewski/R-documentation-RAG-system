# Architecture

How the system is built, how its parts work together, and why. How to install and run it:
[setup.md](setup.md). The reasoning behind individual choices: [decisions.md](decisions.md).

Terms (R's own): a **package** is e.g. `stringr`; a **library** is a folder of installed packages
(e.g. `/usr/lib/R/library`, `~/R/<platform>/<version>`, a project's `renv` library). In R,
`.libPaths()` lists the libraries of a session.

## Overview

```
YOUR COMPUTER                                   DOCKER (127.0.0.1 only)
┌────────────────────────────────┐   HTTP      ┌───────────────────────────────────────────┐
│ R client  (src/client)         │ ──────────► │ rag  (src/rag, FastAPI)                   │
│   init / doctor: checks, setup │             │   sync protocol: plan, store, commit      │
│   sync: manifest, help pages   │ ◄────────── │   chunking, change detection, search, ask │
└────────────────────────────────┘   answers   │        │                     │            │
                                               │        ▼                     ▼            │
                                               │   Ollama (embeddings,   Qdrant (chunks,   │
                                               │   answers)              registry)         │
                                               └───────────────────────────────────────────┘
```

Design principles:
- **Thin R client, thick Python service.** R does only what nothing else can: list the installed
  packages and render their compiled help pages as text. Every decision — what to send, chunking,
  hashing, embedding, consistency, removal, logging — is made in Python.
- **Stateless HTTP API.** Every request carries everything it needs (e.g. the whole installation
  description), so the service keeps no session between requests and a request can be retried.
- **Everything local.** No cloud service; ports are published on `127.0.0.1` only.
- **The index is the single source of truth.** The record of what is indexed lives in Qdrant next
  to the index itself, so the two cannot drift apart.

## Components

| Component | Where | Responsibility |
|---|---|---|
| R client | `src/client/` — your R (host mode) or the `r-extract` container (Docker mode) | `init` and `doctor` (requirements, choice of libraries); `sync`: report what is installed, send the help pages the service asks for, drop libraries whose folder is gone |
| `rag` service | `src/rag/`, container `rag` | HTTP API; sync protocol (`Indexer`); chunking; change detection; search; answers (`rag ask`); evaluation; service status |
| Ollama | container `ollama` | embedding model (`nomic-embed-text`) and language model (`qwen3:1.7b`) |
| Qdrant | container `qdrant` | vector index of the chunks; registry of indexed packages and known libraries |

Inside the R client:

| File | Role |
|---|---|
| `main.R` | commands: `init`, `doctor`, `sync`, `forget`, `install` (Docker mode) |
| `config.R` | `.env`, the API address, the client's origin, which libraries to index (`selected_libraries()`) |
| `setup.R` | the checks (`CHECKS`: check + optional fix), `doctor()`, `init()`, questions to the user |
| `extract.R` | library manifest from `DESCRIPTION` files; help pages as text (`tools::Rd2txt`); function signatures from Usage and `NAMESPACE`; no network |
| `api.R` | the conversation with the API over `httr2` |
| `divergence.R` | `make signatures`: how far the function signatures read from the docs are from the code; the only part that loads packages |

Inside the Python package `rag`:

| Subpackage | Role |
|---|---|
| `api/` | FastAPI app: one endpoint per sync step, request logging, error mapping |
| `ingestion/` | help-page text → sections → chunks (`rdtext`, `chunking`); registry; `Indexer` |
| `retrieval/` | `VectorStore` protocol, in-memory store for tests, search |
| `generation/` | answers with and without the retrieved documentation |
| `verification/` | the R code of an answer: calls parsed with tree-sitter, resolved as R resolves them, checked against the installed signatures; the correction loop |
| `services/` | clients of Ollama and Qdrant — the only network I/O — and their status |
| `evaluation/` | retrieval metrics (hit@k, MRR); answers with vs without RAG |
| `schemas.py` | pydantic models of everything that crosses a boundary (requests, answers, registry) |

## Sync protocol

One library at a time, driven by the service:

```
R client                                    rag service
  POST /sync {library, origin, extractor,      compare with the registry; drop packages that
              packages: [(package, version,    were uninstalled; record the library as known
              built)]}                    ──►
                                          ◄──  plan: {send: [...], removed: [...], batch_size}
  for each package in `send`:
    POST /packages/begin  {installation, title, description,    clear leftovers, store overview
                           exports, signatures}                  and function signatures
    POST /packages/pages  {installation, pages: [...]}  × n     chunk, embed new texts, store
    POST /packages/commit {installation}                        switch searches to this version
```

Before syncing, the client asks `GET /libraries` and drops (`POST /libraries/forget`) every library
of **its own origin** whose folder no longer exists.

- **Backpressure without a queue:** each endpoint answers only once its work is stored, so the
  client cannot send faster than embeddings are computed.
- **Errors:** invalid data → `422` naming the field; Ollama or Qdrant down → `503`. Retrying is
  safe: requests are idempotent (stable point ids, content hashes).
- **A failed package** is simply not committed: its previous version stays searchable and the next
  sync asks for it again.

## Data in Qdrant

| Collection | One point per | Holds |
|---|---|---|
| `<name>` (default `r_docs`) | chunk | vector + payload: `package`, `version`, `topic`, `title`, `aliases`, `section`, `text`, `library`, `built`, `generation`, `active`, `content_hash` |
| `<name>_packages` | indexed package (library, package) | the installation (`version`, `built`, `extractor`), `index_format`, chunk count; no vector |
| `<name>_libraries` | known library | path and origin (`host:<computer>` or `docker`); no vector |
| `<name>_signatures` | function (or S3 method) of an indexed package | `name`, `arguments`, `dots`, `method_for`, `exported`, `documented`, `package`, `version`, `library`, `generation`, `active`; no vector. Read from the docs ([ADR 28](decisions.md#adr-28)), for checking answers |

Change detection works on three levels, each cheaper than the next step it saves:

| Level | Identity | When it changes, |
|---|---|---|
| package installation | `(version, built, extractor)` — `built` changes on every reinstall; `extractor` is the version of the R reading code | the package is sent again |
| index format | chunker version + embedder identity (model, prefix) + chunk size | every package is sent again |
| chunk text | `content_hash = sha256(embedder identity + text)` | the chunk is embedded; an unchanged text reuses the stored vector |

**Generations:** each version of a package is stored as its own generation of points (chunks and
signatures alike)
(`generation` = hash of `built`, extractor version and index format), written as inactive. `commit`
first activates the new generation, then deletes the old one, so searches (`active: true`) see one
version or — for a moment — both, never neither, and never a mix.

Measured on CPU with 11 packages (1183 chunks): first sync 5 min 29 s, almost all of it embedding;
sync with no changes 2.7 s; re-sending every package with unchanged text 14.3 s, since every vector
was reused.

## Answering a question

`rag ask` (CLI): the question is embedded, the `k` closest active chunks are retrieved, and the
model gets them with their labels (`[package::topic] (package version)`) and the instruction to
answer from them and cite them. `--no-rag` asks the same model the same question without the
documentation. The two prompts differ only in the documentation, so comparing the answers measures
exactly what the documentation adds. `rag compare` (`make compare`) does this for a whole question set
(`eval/answers/`): which answers contain the required code, whether the right help page was
retrieved, and every answer saved in `results/`. Verification of answers is the next milestone (M3).

## Runtime view

| Service | Image | Port | Role |
|---|---|---|---|
| `qdrant` | `qdrant/qdrant:v1.19.1` | 6333 | vector database (volume `qdrant_data`) |
| `ollama` | `ollama/ollama:0.33.3` | 11434 | models (volume `ollama_data`); GPU via `docker-compose.gpu.yml` |
| `rag` | `Dockerfile` (repository root; Python 3.14, dependencies from `uv.lock`) | 8000 | the HTTP API; interactive docs at `/docs` |
| `ollama-init` | `ollama/ollama` | — | one-off: pulls the models named in `.env` |
| `r-extract` | `src/client/Dockerfile` (`rocker/r-ver:4.5.1`) | — | the R client in Docker mode; its library is the volume `r_docker_lib` |
| `r-test` | same image | — | the R tests; mounts only the code and the tests |

No container mounts a folder of the host's R libraries: in host mode the R client runs in your R
and sends the pages over HTTP.

## Why reading works across R versions

The client does not load packages; it reads files: the compiled help database (`help/*.rdb`) and
`DESCRIPTION`. Checked: R 4.5.1 in the container reads and renders the documentation of packages
installed by R 4.3.3 on the host. The R version, compiled code and package dependencies do not matter.

The one exception: a page that runs R code while rendering (`\Sexpr`, e.g. the list of methods in
`generics`) loads its own package. The library being read is therefore put on `.libPaths()` for the
time of reading; if the package cannot be loaded, only that page is skipped, with a message.

## Current state and target

Today:
- The `rag` service runs in Docker (`make up`); the R client runs on the host (`make sync`) or in
  Docker mode (`make sync-docker`).
- Development tools — the `rag` CLI (`search`, `ask`, `evaluate`, `compare`) and the tests — still run on the
  host through `uv`.

Target:
- The user's computer needs only **R (and RStudio)** and Docker; Python runs only in Docker.
- The R client becomes an R package (M2) that syncs by itself after `install.packages()` (session
  start, `addTaskCallback()`, manual `sync()`), and an RStudio addin (M6) asks questions through
  the same API.
