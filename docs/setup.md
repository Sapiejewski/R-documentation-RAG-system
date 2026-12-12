# Setup and operations

What the user runs, what happens step by step, and where it is in the code — on Linux, macOS and
Windows — plus configuration, hardware and troubleshooting. Whenever a requirement or a setup step
changes, this document changes with the code.

## In short

- On the user's computer: **R** (usually there already — the user is an R programmer) and **Docker**.
  Everything else (Python, Qdrant, Ollama) runs in Docker.
- First run: **`init`** — one command that checks the requirements, offers fixes (always asking),
  asks which R libraries to index and starts the services.
- Diagnosis at any time: **`doctor`** — the same checks, as a report with hints.
- Indexing: **`sync`** — sends only new and changed packages to the service.

| | Linux / macOS | Windows (PowerShell) |
|---|---|---|
| first run | `make init` | `.\init.ps1` |
| diagnosis | `make doctor` | `Rscript src/client/main.R doctor` |
| indexing | `make sync` | `Rscript src/client/main.R sync` |
| drop a library from the index | `make forget LIB="<folder>"` | `Rscript src/client/main.R forget "<folder>"` |
| start / stop the services | `make up` / `make down` | `docker compose up -d --wait --build qdrant ollama rag` / `docker compose down` |

Windows usually has no `make`; every Makefile target is one or two plain commands, so they can be
typed by hand (the Makefile shows which).

## Two modes of the R client

The R client (`src/client/`) is one piece of code, run in two ways. The modes differ only in where
R runs and which libraries it sees (`selected_libraries()` in `config.R`).

| Mode | Where R runs | Which libraries | For whom |
|---|---|---|---|
| **host** (default) | the user's R | chosen in `init` (`RDOCS_LIBRARIES`); by default `.libPaths()` | R programmers — the actual users |
| **Docker** | the `r-extract` container | only the Docker library (volume `r_docker_lib`, filled by `make install`) | anyone without R (a reviewer, a demo); **a fixed evaluation corpus** |

Docker mode needs neither R on the host nor any host folder. Its packages come from the dated CRAN
snapshot of the `rocker` image, so evaluation results are reproducible on every machine.

## Requirements

Every requirement has a row here, a check in `doctor` (`CHECKS` in `src/client/setup.R`) and a
clear error where it is used. A new requirement means a new row and a new check.

| Requirement | Mode | Minimum | Check (`doctor`) | Fixed by `init`? | By hand |
|---|---|---|---|---|---|
| R (`Rscript`) | host | 4.1 (needed by httr2) | `R` (and before it, `init.sh` / `init.ps1`: is there R at all) | installs with consent: apt/dnf (Linux), brew (macOS), winget (Windows) | <https://cloud.r-project.org> |
| Linux: development files of libcurl and OpenSSL (R compiles `httr2`'s dependencies from source) | host | — | `httr2` (via `pkg-config`, before compiling) | no — needs `sudo`; the check prints the command | `sudo apt-get install -y libcurl4-openssl-dev libssl-dev` (Fedora: `libcurl-devel openssl-devel`) |
| R packages `httr2` and `jsonlite` (`httr2` only suggests `jsonlite`, which reads the JSON answers, so it is not installed with it) | host | — | `httr2` | yes, with consent: `install.packages(...)` of the missing ones into the personal library (creating it) | `install.packages(c("httr2", "jsonlite"))` in R |
| Docker with Compose v2, running | both | Compose v2 | `Docker` | no — a hint only | Linux: Docker Engine; macOS, Windows: Docker Desktop (started!) |
| optional: an NVIDIA GPU Docker can use (`make up-gpu`) | both | NVIDIA driver; Linux: NVIDIA Container Toolkit | `GPU` (never a failure: without it, the CPU) | no — needs `sudo`; the check says what is missing | see [CPU or GPU](#cpu-or-gpu) |
| R libraries to index | host | at least one exists | `libraries` | asks and saves the answer in `.env` | `RDOCS_LIBRARIES` in `.env` |
| the `rag` API answers | both | — | `API` | yes, with consent: starts the services | `make up` |
| Qdrant and Ollama ready, models pulled | both | — | `services` (from `GET /health`) | yes, with consent: starts the services, pulls the models | `make up` |

Python and `uv` are not user requirements; they are needed only for development (tests, the `rag` CLI).

## What `init` does, step by step

The same on every system from step 2 on: it is R code (`init()` in `src/client/setup.R`).

```
1. bootstrap (init.sh / init.ps1)    is there R? no -> show the install command, ask [y/N]
                                     declined -> instructions + Docker mode, stop
2. checks R, httr2, Docker, GPU      a failed check with a fix -> "Fix it now? [Y/n]"
                                     still failing -> what to do, stop
                                     (GPU never fails: it says whether Docker can use an NVIDIA card)
3. choice of libraries               .libPaths() with package counts; numbers, or Enter = all;
                                     then any other folders (e.g. a project's renv library)
                                     -> RDOCS_LIBRARIES saved in .env (no .env yet: a copy of .env.example)
4. checks libraries, API, services   API not answering / models missing -> "Fix it now?" ->
                                     docker compose up + pull the models: what make up-gpu does
                                     if Docker can use the GPU, otherwise what make up does
5. done                              "Ready. Index your libraries: make sync"
```

Rules:
- **Nothing is installed or started without asking.** Enter on a yes/no question takes the
  default (shown in capitals: `[Y/n]`).
- **`init` can be run again** — e.g. to change the libraries (it asks "Change them?").
- **With no terminal (a script, a test) nobody can answer**: every yes/no is "no" — `init` then
  installs and starts nothing, only reports; libraries: all of `.libPaths()`.

## Linux

```bash
git clone <repo> && cd R-documentation-RAG-system
make init      # or: sh init.sh
make sync
```

- No R: `init.sh` offers `sudo apt-get install -y r-base` (Debian/Ubuntu) or
  `sudo dnf install -y R` (Fedora). Other distributions: the instructions on CRAN.
- R compiles packages from source on Linux. `httr2` needs the development files of libcurl and
  OpenSSL; without them its dependency `curl` fails after minutes of compiling. `init` checks this
  first and prints the command: `sudo apt-get install -y libcurl4-openssl-dev libssl-dev`.
  (Found on a fresh Linux Mint 22.3: `libssl-dev` was there, `libcurl4-openssl-dev` was not.)
- Docker: Docker Engine with the Compose plugin. If `doctor` says "installed, but not running (or no
  permission)": `sudo systemctl start docker`, and the user must be in the `docker` group
  (`sudo usermod -aG docker $USER`, then log in again).
- Typical libraries: `/usr/lib/R/library` (base R), `/usr/lib/R/site-library`,
  `~/R/x86_64-pc-linux-gnu-library/<version>` (personal; created by the first package install).

## macOS

```bash
make init      # or: sh init.sh
make sync
```

- No R: `init.sh` offers `brew install --cask r` (if Homebrew is there); otherwise the `.pkg`
  installer from CRAN.
- Docker: Docker Desktop. **It must be running** (the whale icon) — otherwise `doctor` reports
  "installed, but not running".
- Typical libraries: `/Library/Frameworks/R.framework/Versions/<version>/Resources/library`,
  `~/Library/R/<arch>/<version>/library`.

## Windows

In PowerShell, in the project folder:

```powershell
.\init.ps1
# if scripts are blocked:
powershell -ExecutionPolicy Bypass -File init.ps1

Rscript src/client/main.R sync
```

- No R: `init.ps1` offers `winget install --exact --id RProject.R`; without winget, the installer from CRAN.
- **The R installer does not add R to PATH.** `init.ps1` finds `Rscript.exe` itself in
  `Program Files\R\R-*\bin` and `%LOCALAPPDATA%\Programs\R` (newest version). To type `Rscript` by
  hand (sync, doctor), add `...\R\R-<version>\bin` to PATH or use the full path.
- Docker: Docker Desktop with the WSL2 backend, running.
- No `make`: use the commands from "In short".
- `RDOCS_LIBRARIES` separates folders with a semicolon (`;`), since `C:/...` contains a colon.
- Typical libraries: `C:/Program Files/R/R-<version>/library`,
  `%LOCALAPPDATA%/R/win-library/<version>` (personal).
- **Status: `init.ps1` has not been run on Windows yet** (development happens on Linux); checking
  it is a task on the roadmap.

## Without R: Docker mode

```bash
make up                       # the services
make install PKG=stringr      # install a package into the Docker library (CRAN snapshot)
make sync-docker              # index the Docker library
```

Windows: `docker compose run --rm --no-deps r-extract install stringr`, then
`docker compose run --rm r-extract sync`.

## Libraries that disappear or are no longer wanted

A library in the index is its folder (full path) plus an **origin**: `host:<computer name>` or
`docker`. Before every `sync` the client asks the service for the known libraries (`GET /libraries`):

| Situation | What `sync` does |
|---|---|
| the folder of a library of this client no longer exists (a deleted `renv` project, an old R version) | drops it from the index with its packages: `...: the folder no longer exists; removed from the index (N packages)` |
| the folder exists, but the library is no longer chosen (changed in `init`) | keeps it; the message shows the `forget` command |
| a library of another origin (e.g. `docker` seen from the host, another computer) | leaves it alone — its folders are elsewhere, so "not here" says nothing about it |

Thanks to the origin, a sync on the host never deletes the evaluation corpus of Docker mode
(`/libraries/docker` does not exist on the host), and two projects on one computer never delete
each other's libraries. By hand: `forget` drops any library at once.

## Configuration

One place: `.env` in the project folder (the reference, with every variable explained:
`.env.example`). It is read by Docker Compose, the Python service (`rag/config.py`) and the R client
(`load_env_file()` in `config.R`). A variable set in the environment wins over `.env`.

| Variable | Used by | Set by |
|---|---|---|
| `RDOCS_LIBRARIES` | R client (host mode) | `init` (the library question); can be edited by hand |
| `RAG_HOST_PORT` / `RAG_URL` | R client: where the API is | default `http://localhost:8000` |
| `RDOCS_ORIGIN` | R client: the origin of its libraries | default `host:<computer name>`; Docker mode: `docker` (compose) |
| models, ports, `LOG_LEVEL` | the services in Docker | `.env.example` |

Target (M2, the R package): the client's settings move to R's standard location,
`tools::R_user_dir("rdocs", "config")` — the same on every system and independent of the project folder.

## CPU or GPU

| Command | Compose files | When |
|---|---|---|
| `make up` | `docker-compose.yml` | any computer; Ollama on CPU |
| `make up-gpu` | `docker-compose.yml` + `docker-compose.gpu.yml` | an NVIDIA card; Ollama on GPU |

`docker-compose.gpu.yml` only adds a GPU reservation for the `ollama` service. It is a separate
file because on a machine without NVIDIA that reservation makes the start fail. `make doctor`
(check `GPU`) says whether this computer has an NVIDIA card and whether Docker can use it.

What the GPU needs, besides the NVIDIA driver (`nvidia-smi` works):

- **Linux:** the NVIDIA Container Toolkit, which lets Docker give a container the card. Once, with
  `sudo` ([NVIDIA's guide](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)):

  ```bash
  # Debian, Ubuntu, Linux Mint: NVIDIA's package repository, then the toolkit
  curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
    | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
  curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
    | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
    | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
  sudo apt-get update && sudo apt-get install -y nvidia-container-toolkit
  # Fedora instead:
  #   curl -fsSL https://nvidia.github.io/libnvidia-container/stable/rpm/nvidia-container-toolkit.repo \
  #     | sudo tee /etc/yum.repos.d/nvidia-container-toolkit.repo && sudo dnf install -y nvidia-container-toolkit

  # Every distribution: register the runtime with Docker and restart it
  sudo nvidia-ctk runtime configure --runtime=docker
  sudo systemctl restart docker
  ```

  `make doctor` should then say `Docker can use it: make up-gpu`.
- **Windows:** Docker Desktop with the WSL2 backend passes the card through by itself (a current
  NVIDIA driver for Windows is enough).
- **macOS:** Docker cannot use the Mac's GPU, so `make up` (CPU) is the only option.

To check, after using a model: `docker compose exec ollama ollama ps` → `PROCESSOR 100% GPU`.
For scale: qwen3:1.7b runs at about 30 tokens/s on CPU and about 97 tokens/s on a GTX 1660 Ti.
To switch: `make down`, then the other `make up…`.

## The `rag` service

`make up` builds the image (from `uv.lock`, so the same versions as in development) and starts it
after Ollama. Dependencies are a separate image layer: a code change rebuilds in seconds.
`.dockerignore` lets only `pyproject.toml`, `uv.lock`, `README.md` and `src/rag` into the image —
`.env` never ends up in it; settings come through `env_file` in compose.

- Interactive API documentation: <http://localhost:8000/docs>
- Log: `make logs` — one line per request (method, path, status, time); level from `LOG_LEVEL`.
  Each synced package and each answer also gets a line (what was done, how long it took).
- Without Docker (debugging): `uv run rag serve` — the same API on the host.

## `doctor`: an example

```
OK    R          4.3.3
FAIL  httr2      not installed: httr2, jsonlite
                 -> in R: install.packages(c("httr2", "jsonlite"))
OK    Docker     Compose 2.29.7
OK    libraries  RDOCS_LIBRARIES in .env
                 /usr/lib/R/library  (29 packages)
                 /home/me/R/x86_64-pc-linux-gnu-library/4.3  (12 packages)
FAIL  API        not checked: needs httr2 and jsonlite
FAIL  services   not checked: needs httr2 and jsonlite

Some checks failed; each says what to do (README.md).
```

Exit code 1 when something fails, so it can be used in scripts. `services` shows what the service
reports in `GET /health` (Qdrant, Ollama, pulled models) — the same report the addin will show.

## Troubleshooting

- `Cannot reach ... Try: make up` — the services are not running: `make up`, then `make check`.
- The API answers `503` — Ollama or Qdrant is down; nothing of that request was committed, and the
  client may retry it. Details in `make logs`.
- The API answers `422` — the client sent invalid data; the answer names the field (`loc`).
- `Model ... may be missing` — `make up` pulls the models again.
- `vector size` while indexing — the embedding model was changed; delete the collection and its
  registry (`r_docs`, `r_docs_packages`, `r_docs_libraries`, `r_docs_signatures`:
  `curl -X DELETE http://localhost:6333/collections/<name>`) or set another `QDRANT_COLLECTION`.
- `make down` stops the services and keeps the data in the volumes; `docker compose down -v` deletes it.

## What is tested where

| Part | Test | Where |
|---|---|---|
| checks, questions, fixes, choice of libraries, writing `.env` | unit (R) | `tests/unit/r/test-setup.R`, `test-config.R` |
| function signatures from the docs; their divergence from the code | unit (R), on a fixture package and on httr2 | `tests/unit/r/test-signatures.R`, `tests/fixtures/r/sigpkg/` |
| reproducible answers from the real model (the problem, and the fix of ADR 31) | e2e, ~5 min | `tests/e2e/test_reproducibility.py` |
| resolving calls in answers; hallucinated functions and arguments | unit | `tests/unit/test_call_resolution.py`, `tests/unit/test_verification.py` |
| signatures stored per generation | unit + integration + e2e | `tests/unit/test_indexing.py`, `tests/integration/test_qdrant.py`, `tests/e2e/test_sync.py` |
| `GET /health` with the service status | contract + integration | `tests/contract/test_api.py`, `tests/integration/test_status.py` |
| tidying libraries (gone folder, other origin, not chosen) | contract (R) + unit (Python) | `tests/contract/r/test-api.R`, `tests/unit/test_indexing.py` |
| sync in Docker mode (with removing a package and a whole library) | e2e | `tests/e2e/test_sync.py` (`DockerModeTest`) |
| sync in host mode | e2e (fails, saying so, without httr2 and jsonlite on the host) | `tests/e2e/test_sync.py` (`HostModeTest`) |
| what is not built yet | `xfail` tests with the reason, listed at the end of every `make test` | e.g. `tests/unit/test_call_resolution.py` |
| `init.sh` without R | by hand (Linux) | PATH without `Rscript`: install offered, declined → instructions |
| `init.ps1` | **not tested yet** | to do on Windows (roadmap) |
| macOS | **not tested yet** | to do (roadmap) |

## Extending

- **A new requirement:** a check function in `CHECKS` (`setup.R`), optionally a `fix`, a row in the
  requirements table above, a test in `tests/unit/r/test-setup.R`.
- **M2 (R package):** `init()` becomes `rdocs::setup()`, `doctor()` becomes `rdocs::doctor()`;
  configuration in `tools::R_user_dir()`. The bootstrap (`init.sh` / `init.ps1`) stays only to check
  that R is there.
- **M6 (RStudio addin):** the same functions, but the questions are asked by the addin's window
  instead of the console (replacing `ask()`), and "Diagnostics" shows the result of `doctor`.
