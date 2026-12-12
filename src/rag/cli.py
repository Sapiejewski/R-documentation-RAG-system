"""Command line interface:  python -m rag <command> ..."""

import argparse
import json
import logging
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from rag.config import Settings
from rag.evaluation import answers
from rag.evaluation.retrieval import evaluate, load_cases
from rag.generation.answer import answer
from rag.ingestion.indexing import Indexer
from rag.retrieval.search import format_hit, search
from rag.services.http import ServiceError
from rag.services.ollama import OllamaEmbedder, OllamaLLM
from rag.services.qdrant import QdrantPackageRegistry, QdrantStore, signature_records
from rag.verification.check import Installed, load_installed
from rag.verification.loop import verify

log = logging.getLogger(__name__)


def _embedder(settings: Settings) -> OllamaEmbedder:
    return OllamaEmbedder(
        settings.ollama_url,
        settings.embedding_model,
        doc_prefix=settings.doc_prefix,
        query_prefix=settings.query_prefix,
    )


def _store(settings: Settings) -> QdrantStore:
    return QdrantStore(settings.qdrant_url, settings.collection, settings.qdrant_api_key)


def _indexer(settings: Settings) -> Indexer:
    registry = QdrantPackageRegistry(settings.qdrant_url, settings.collection, settings.qdrant_api_key)
    signatures = signature_records(settings.qdrant_url, settings.collection, settings.qdrant_api_key)
    return Indexer(store=_store(settings), signatures=signatures, registry=registry, embedder=_embedder(settings))


def cmd_serve(args, settings: Settings) -> int:
    """Run the HTTP API (rag/api) until stopped. In Docker this is the `rag` service."""
    import uvicorn  # only this command needs the web server

    from rag.api.app import create_app
    from rag.services.status import service_status

    app = create_app(_indexer(settings), settings.collection, lambda: service_status(settings))
    # log_config=None: keep our logging setup; access_log=False: the app logs each request itself.
    uvicorn.run(app, host=args.host, port=args.port, log_config=None, access_log=False)
    return 0


def cmd_search(args, settings: Settings) -> int:
    hits = search(args.query, embedder=_embedder(settings), store=_store(settings), k=args.k, package=args.package)
    if not hits:
        print("No results. Has anything been indexed? Try: make sync")
        return 1
    for rank, hit in enumerate(hits, start=1):
        print(format_hit(rank, hit))
    return 0


def _installed(settings: Settings) -> Installed:
    """The signatures of every indexed package: what the code of answers is checked against."""
    registry = QdrantPackageRegistry(settings.qdrant_url, settings.collection, settings.qdrant_api_key)
    packages = {p for lib in registry.libraries() for p in registry.indexed(lib.library)}
    signatures = signature_records(settings.qdrant_url, settings.collection, settings.qdrant_api_key)
    installed = load_installed(signatures, packages)
    log.info("checking code against %d packages, %d signatures", len(installed.exports), len(installed.signatures))
    return installed


def cmd_ask(args, settings: Settings) -> int:
    """Answer a question with the local model; --no-rag: without the documentation, to compare;
    --verify: check the answer's code and let the model correct it."""
    llm = OllamaLLM(settings.ollama_url, settings.llm_model)
    result = answer(
        args.question,
        llm=llm,
        embedder=_embedder(settings),
        store=_store(settings),
        use_rag=not args.no_rag,
        k=args.k,
        package=args.package,
    )
    if args.verify:
        verified = verify(result, llm=llm, installed=_installed(settings))
        for number, attempt in enumerate(verified.attempts[:-1], start=1):
            print(f"--- attempt {number}: {len(attempt.findings)} problems, given back to the model:")
            for finding in attempt.findings:
                print(f"    - {finding.message}")
        problems = len(min(verified.attempts, key=lambda a: len(a.findings)).findings)
        print(f"--- answer ({verified.corrections} corrections; {problems} problems left):\n")
        result = verified.answer
    print(result.text)
    print()
    if result.used_rag:
        print(f"Documentation given to the model: {', '.join(result.sources) or 'none found (try: make sync)'}")
    else:
        print("Without RAG: the model answered from what it knows by itself.")
    g = result.generation
    print(f"{settings.llm_model}: {g.tokens} tokens in {g.seconds:.1f}s; retrieval {result.retrieval_seconds:.2f}s")
    return 0


def cmd_evaluate(args, settings: Settings) -> int:
    cases_path = Path(args.cases) if args.cases else Path("eval") / "retrieval" / f"{args.package}.json"
    cases = load_cases(cases_path)
    report = evaluate(cases, embedder=_embedder(settings), store=_store(settings), package=args.package, k=args.k)
    for result in report.results:
        rank = f"#{result.rank}" if result.rank else "miss"
        print(f"{rank:>5}  {result.case.question}")
        print(f"       expected: {', '.join(result.case.expected)}")
        print(f"       got:      {', '.join(result.top_topics)}")
    print()
    print(
        f"{len(cases)} questions | hit@1 {report.hit_at(1):.0%} | hit@3 {report.hit_at(3):.0%} | "
        f"hit@5 {report.hit_at(5):.0%} | MRR {report.mrr:.3f}"
    )
    if report.hit_at(5) < args.min_hit5:
        print(f"hit@5 is below the required {args.min_hit5:.0%}.")
        return 1
    return 0


def cmd_compare(args, settings: Settings) -> int:
    """Ask every question of a set with and without RAG; print a table, save every answer."""
    cases = answers.load_answer_cases(Path(args.cases))
    # reproducible: each answer computed from scratch, so it does not depend on the order of questions
    llm = OllamaLLM(settings.ollama_url, settings.llm_model, reproducible=True)
    llm.unload()  # and from a freshly loaded model, whatever it served before (ADR 31)
    log.info("compare: %s unloaded, so the run starts from a freshly loaded model", settings.llm_model)
    embedder, store = _embedder(settings), _store(settings)

    def ask(question: str, use_rag: bool):
        return answer(question, llm=llm, embedder=embedder, store=store, use_rag=use_rag, k=args.k)

    def progress(i: int, result: answers.Comparison) -> None:
        log.info(
            "compare %d/%d (%s): without RAG %s, with RAG %s",
            i, len(cases), result.case.package,
            "correct" if result.without_rag.correct else "wrong", "correct" if result.with_rag.correct else "wrong",
        )  # fmt: skip

    installed = _installed(settings)

    def verified(first):
        return verify(first, llm=llm, installed=installed)

    started = time.perf_counter()
    results = answers.compare(cases, ask, installed, progress, verify=None if args.no_verify else verified)
    summary = answers.summary(results)
    run = {
        "question_set": args.cases,
        "model": settings.llm_model,
        "processor": llm.processor(),  # where the model ran: speed and exact answers depend on it
        "embedding_model": settings.embedding_model,
        "k": args.k,
        "seconds": round(time.perf_counter() - started, 1),
        "summary": summary,
        "answers": answers.to_record(results),
    }
    out = Path(args.out) / f"compare-{Path(args.cases).stem}-{datetime.now(UTC):%Y%m%d-%H%M%SZ}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(run, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(answers.table(results))
    print()
    print(f"{summary['questions']} questions, {settings.llm_model}, k={args.k}; "
          f"documentation retrieved for {summary['docs_retrieved']:.0%}")  # fmt: skip
    print("| mode | correct | hallucinating | missing library() | unparsable | corrections/answer | s/answer |")
    print("|---|---|---|---|---|---|---|")
    for mode in summary["modes"]:
        print(
            f"| {answers.SHORT[mode]} | {summary[f'correct_{mode}']:.0%} | {summary[f'hallucinating_{mode}']:.0%} | "
            f"{summary[f'missing_library_{mode}']:.0%} | {summary[f'unparsable_{mode}']:.0%} | "
            f"{summary[f'corrections_per_answer_{mode}']:.1f} | {summary[f'seconds_per_answer_{mode}']:.1f} |"
        )
    print(f"Every answer: {out}")
    return 0


def cmd_inspect(args, settings: Settings) -> int:
    """Show how a help topic was chunked, as stored in the index."""
    where = {"package": args.package, "active": True}
    chunks = sorted(_store(settings).find(where, "aliases", [args.topic]), key=lambda p: p.payload["chunk_index"])
    if not chunks:
        print(f"No topic or alias '{args.topic}' indexed for package '{args.package}'.")
        return 1
    for point in chunks:
        p = point.payload
        print(
            f"{'-' * 72}\n{p['library']}/{p['package']} {p['version']} | {p['section']} | "
            f"chunk {p['chunk_index'] + 1}/{p['chunk_count']} | {len(p['text'])} chars"
        )
        print(p["text"])
    return 0


def cmd_stats(args, settings: Settings) -> int:
    store = _store(settings)
    print(
        f"collection '{settings.collection}': {store.count({'active': True})} active chunks, {store.count()} in total"
    )
    if args.package:
        print(f"package '{args.package}': {store.count({'package': args.package, 'active': True})} active chunks")
    return 0


def cmd_check(args, settings: Settings) -> int:
    """One real embedding, one real generation and a look at Qdrant: does the stack work, and how fast?"""
    print(f"Ollama at {settings.ollama_url}, Qdrant at {settings.qdrant_url}")
    print("(the first request after startup also loads the model from disk, which is the slow part)")

    started = time.perf_counter()
    vector = _embedder(settings).embed_query("What does lm() return?")
    print(f"embedding   {settings.embedding_model:<20} OK  dim={len(vector)}  {time.perf_counter() - started:.1f}s")

    started = time.perf_counter()
    answer = OllamaLLM(settings.ollama_url, settings.llm_model).generate(
        "In one sentence, what does the R function lm() do?"
    )
    print(
        f"generation  {settings.llm_model:<20} OK  {answer.tokens} tokens at {answer.tokens_per_second:.0f} tok/s"
        f"  {time.perf_counter() - started:.1f}s"
    )
    print(f"            {answer.text[:300]}")

    store = _store(settings)
    stored = (
        f"{store.count({'active': True})} active chunks"
        if store.exists()
        else "collection not created yet (run: make sync)"
    )
    print(f"qdrant      {settings.collection:<20} OK  {stored}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m rag", description="RAG over R package documentation.")
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("serve", help="run the HTTP API the R client syncs through")
    p.add_argument("--host", default="127.0.0.1", help="0.0.0.0 inside Docker")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(run=cmd_serve)

    p = commands.add_parser("search", help="retrieve the chunks closest to a question")
    p.add_argument("query")
    p.add_argument("-k", type=int, default=5)
    p.add_argument("--package", help="restrict to one package")
    p.set_defaults(run=cmd_search)

    p = commands.add_parser("ask", help="answer a question with the local model, from the documentation")
    p.add_argument("question")
    p.add_argument("--no-rag", action="store_true", help="without the documentation, to compare")
    p.add_argument("-k", type=int, default=5, help="chunks of documentation given to the model")
    p.add_argument("--package", help="only documentation of this package")
    p.add_argument("--verify", action="store_true", help="check the answer's code; the model corrects what is wrong")
    p.set_defaults(run=cmd_ask)

    p = commands.add_parser("evaluate", help="measure retrieval quality on a question set")
    p.add_argument("package")
    p.add_argument("--cases", help="JSON question set (default: eval/retrieval/<package>.json)")
    p.add_argument("-k", type=int, default=10)
    p.add_argument("--min-hit5", type=float, default=0.0, help="exit 1 if hit@5 is below this (0-1)")
    p.set_defaults(run=cmd_evaluate)

    p = commands.add_parser("compare", help="answers with vs without RAG on a question set")
    p.add_argument("--cases", default="eval/answers/versions.json", help="JSON question set")
    p.add_argument("-k", type=int, default=5, help="chunks of documentation given to the model")
    p.add_argument("--out", default="results", help="folder for the JSON with every answer")
    p.add_argument("--no-verify", action="store_true", help="only without/with RAG, no verified modes (faster)")
    p.set_defaults(run=cmd_compare)

    p = commands.add_parser("inspect", help="show the stored chunks of one help topic")
    p.add_argument("package")
    p.add_argument("topic", help="topic name or alias, e.g. str_pad")
    p.set_defaults(run=cmd_inspect)

    p = commands.add_parser("stats", help="count what is stored in Qdrant")
    p.add_argument("--package")
    p.set_defaults(run=cmd_stats)

    p = commands.add_parser("check", help="check that Ollama and Qdrant answer, and how fast")
    p.set_defaults(run=cmd_check)
    return parser


def configure_logging(level: str) -> None:
    """Logs go to stderr, so they never mix with the command's own output on stdout."""
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
        force=True,
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = Settings.from_env()
        configure_logging(settings.log_level)
        return args.run(args, settings)
    except (ServiceError, FileNotFoundError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
