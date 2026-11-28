# Demo: checkpoint `v0.1.0`

A script for showing the project at its first checkpoint: what works, the first answer to the
research question, and the decisions needed before the main evaluation (M4). About 20 minutes,
then discussion.

## Preparation (before the meeting, ~10 minutes)

```bash
make up        # the services
make doctor    # every check OK; the index is not empty
make check     # one real embedding and one generation: loads both models into memory
```

- Ollama unloads a model after about 5 minutes without use, and the first request after that is
  slow. Run `make check` again just before starting.
- On battery the CPU may be throttled. Keep the laptop plugged in.
- If something fails live, use the saved run in `results/compare-versions-20261115-130658Z.json`
  (step 4) and the measurements in [roadmap.md](roadmap.md).

## 1. The problem: the model alone (2 min)

```bash
uv run rag ask "What does dplyr's reframe() do?" --no-rag
```

`reframe()` was added in dplyr 1.1.0. Without the documentation the small local model invents what
the function does. This is the failure the project addresses: language models do not know the
package versions a user actually has.

## 2. The same question with RAG (2 min)

```bash
uv run rag ask "What does dplyr's reframe() do?"
```

This time the answer comes from the help pages of the installed version and cites them
(`[dplyr::reframe]`). The prompt is the same as before except for the documentation
([ADR 25](decisions.md#adr-25)), so the difference between the two answers is what the
documentation adds.

## 3. Keeping up with installed packages (3 min)

```bash
Rscript -e 'install.packages("praise")'
time make sync                    # ~1.4 s: only the new package is read and embedded
uv run rag ask "How do I generate a random compliment with the praise package?"
Rscript -e 'remove.packages("praise")'
time make sync                    # ~1 s: the package is dropped from the index
```

Things to point out:
- The R client reports what is installed. The service decides what to fetch, and an unchanged
  package costs nothing.
- The first sync of a whole R installation (43 packages, about 10 000 chunks) takes 43 minutes on
  a CPU, almost all of it embedding. After that a sync takes about a second.

## 4. The first result: 15 version-dependent questions (5 min)

Do not run this live: it takes 8 minutes. Show the saved run instead.

| | Without RAG | With RAG |
|---|---|---|
| answers with the required code | 0 / 15 | 11 / 15 |
| seconds per answer | 9.1 | 11.2 |

- **What was asked:** each question concerns something added in a recent version (dplyr 1.1,
  stringr 1.5, data.table 1.15, httr2 1.0). The question does not name the function.
- **Without RAG:** the model never named the right function, and it often invented one (for
  example `invoke()` in dplyr).
- **The 4 failures with RAG have different causes:**
  - in 2, retrieval missed the right page;
  - in 1, the model was given the right page and still answered wrongly;
  - 1 question was ambiguous.

  Each cause points to a different improvement (see [roadmap.md](roadmap.md#checkpoint-v010-demo-for-the-supervisor)).
- **Caveats:**
  - correctness is an automatic proxy: the answer must contain the required code;
  - 15 questions and one model;
  - the questions were chosen where the installed version matters.

## 5. How it is built (3 min)

The diagram and the sync protocol in [architecture.md](architecture.md):
- a thin R client and a Python service in Docker;
- everything runs locally;
- the index is the single record of what is indexed;
- incremental at the level of both the package and the chunk.

## Questions for the supervisor

The decisions that shape the next milestones:

1. **How answers are judged (M4).** The current proxy is "contains the required code". Options:
   - executable tasks with expected results: the code is run and its result checked;
   - checks for hallucinated functions and arguments against the installed version;
   - grading by hand.

   Which of these, or which combination, is convincing for the thesis?
2. **Where the questions come from.** Hand-written now. A systematic source could be the packages'
   `NEWS.md` files: every function or argument added or changed between versions becomes a
   question. This also makes the selection less arbitrary. Is that acceptable as a method?
3. **How many questions, and which statistics.** Each question is answered by both modes, so the
   results are paired; McNemar's test is the natural choice. What size of question set and what
   level of rigour are expected?
4. **Which models.** The plan is qwen3 at 1.7b, 4b and 8b, all local. The hoped-for result is
   that a small model with RAG matches a larger one without it. Is the comparison without cloud
   models ([ADR 8](decisions.md#adr-8)) acceptable?
5. **Verification before evaluation (M3).** Should the main results include the verification loop
   (checking that the functions and arguments used exist, a corrected second attempt), or should
   it be evaluated separately?
6. **Integration and user study (M6, M7).** Is an RStudio addin the right target, or Positron? Is
   a small user study with students feasible, and is it needed for the thesis?
7. **The thesis.** Expected structure and length; how much of the engineering (sync, the API,
   setup on each OS) belongs in the text and how much in an appendix.
