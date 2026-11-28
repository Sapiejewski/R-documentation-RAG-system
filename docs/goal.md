# Goals and research questions

**A local assistant for R programmers, built on retrieval-augmented generation (RAG) over the
documentation of R and of the packages installed on the user's computer, integrated with RStudio —
and an evaluation of how much it improves the answers of language models to questions about R.**

Everything runs locally (Ollama and Qdrant in Docker): no API costs, no user code sent anywhere,
reproducible results. Locality is a premise of the project, not an option: we compare local models
of different sizes, not cloud models.

**What sets it apart:** the assistant knows the documentation of the **versions installed by the
user** and keeps itself up to date — installing a package triggers a re-index, and the package is
available to the assistant right away. General-purpose LLMs confuse versions (arguments added or
removed between releases); this system should not.

## Research questions

1. **Retrieval** — how well does the system find the right documentation pages?
   Metrics: hit@k and MRR on a hand-made set of questions.
2. **Answers** — does RAG make answers more correct and reduce hallucinations (functions or
   arguments that do not exist) compared with the model alone? How does that depend on model size
   (e.g. qwen3 1.7b / 4b / 8b)?
   An advantage of the domain: R code can be **executed**, so answers can be judged automatically —
   does the code run, is the result right, do the functions it uses exist.
3. **Usability** — does the RStudio integration actually make working with R easier?
   A small user study: tasks, time, success rate, opinions.

## Measures of gain

The thesis has to show a **visible, measurable gain**. Every roadmap milestone ends with one of these numbers:

| Gain | Measure | Comparison |
|---|---|---|
| Better retrieval | hit@k, MRR | retrieval variants (chunking, embeddings, BM25, reranker) |
| Index freshness | time from installing a package to it being searchable; sync time | full re-index vs incremental |
| More correct answers | % of answers whose code runs and gives the right result | without RAG vs with RAG |
| Fewer hallucinations | % of answers with a non-existent function or argument | without RAG vs with RAG |
| Cheaper hardware | quality of a small model with RAG vs a large one without | qwen3 1.7b / 4b / 8b |
| Speed and resources | response time, tokens/s, memory (RAM/VRAM) | CPU vs GPU, model sizes |
| Easier work | time to solve a task, success rate | with the assistant vs without |

The strongest possible result: *a small local model with RAG answers questions about R at least
as well as a model several times its size without RAG* — the same effect on an ordinary laptop.

## Challenges to address

Problems that the measures above depend on, found along the way.

- **Which function does a bare call mean?** Answers call functions without their package
  (`summarise(...)`, not `dplyr::summarise(...)`): all 171 calls in the first comparison were
  bare. Checking an answer against the installed versions therefore has to resolve a call the way
  R does:
  - the packages the answer attaches (`library()`), the last one first, then R's default ones;
  - masking (`filter()` is `dplyr::filter` after `library(dplyr)`, otherwise `stats::filter`);
  - functions the answer defines itself.

  It also has to tell apart a function that does not exist (a hallucination) from one that exists
  but needs a `library()` call the answer left out. Without this the hallucination measure is not
  trustworthy: it would either hide errors or report false ones. Design:
  [design/verification.md](design/verification.md#resolving-a-bare-call).
- **Dependencies in the index.** Most indexed packages are dependencies the user never installed
  on purpose; they cost sync time and add noise to retrieval. See [roadmap.md](roadmap.md) (M5).

## Scope

- In scope: the documentation of base R, the recommended packages, selected popular packages
  (tidyverse, data.table, …) and the packages installed by the user.
- Out of scope (for now): vignettes, Stack Overflow, books; training or fine-tuning models.

## Deliverables

- A working system (CLI, HTTP API, RStudio addin); the user's computer needs only R and Docker.
- Full logging and observability: logs of every step, traces of individual questions and a history
  of experiments (MLflow) — what the system does, how long it takes and why it answered as it did.
- Evaluation sets (retrieval and answers) with the experiment results in `results/`.
- The thesis text (separately, later).
