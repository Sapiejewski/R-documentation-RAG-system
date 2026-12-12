"""Local Ollama server: text embeddings (`OllamaEmbedder`) and generation (`OllamaLLM`)."""

from dataclasses import dataclass

from rag.services.http import ServiceError, request_json


class OllamaEmbedder:
    def __init__(
        self,
        base_url: str,
        model: str,
        doc_prefix: str = "",
        query_prefix: str = "",
        batch_size: int = 16,
        timeout: float = 300.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.doc_prefix = doc_prefix
        self.query_prefix = query_prefix
        self.batch_size = batch_size
        self.timeout = timeout

    @property
    def identity(self) -> str:
        """Everything that determines the vectors: a different model or prefix gives different ones."""
        return f"ollama:{self.model}|{self.doc_prefix}"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = [self.doc_prefix + text for text in texts[start : start + self.batch_size]]
            vectors.extend(self._embed(batch))
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self._embed([self.query_prefix + text])[0]

    def _embed(self, inputs: list[str]) -> list[list[float]]:
        try:
            data = request_json(
                "POST",
                f"{self.base_url}/api/embed",
                {"model": self.model, "input": inputs},
                timeout=self.timeout,
            )
        except ServiceError as error:
            if "HTTP 404" in str(error):
                raise ServiceError(
                    f"{error}\nModel '{self.model}' may be missing. Try: make up "
                    f"(or: docker compose exec ollama ollama pull {self.model})"
                ) from error
            raise
        embeddings = data.get("embeddings")
        if not embeddings or len(embeddings) != len(inputs):
            raise ServiceError(f"Ollama returned {len(embeddings or [])} embeddings for {len(inputs)} inputs")
        return embeddings


@dataclass(frozen=True)
class Generation:
    text: str
    tokens: int
    seconds: float  # time spent generating, excluding model load

    @property
    def tokens_per_second(self) -> float:
        return self.tokens / self.seconds if self.seconds else 0.0


# A prompt sharing no beginning with ours (see `reproducible` below).
RESET_PROMPT = "Reply with one word: ok."


class OllamaLLM:
    def __init__(self, base_url: str, model: str, timeout: float = 300.0, reproducible: bool = False):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        # Ollama keeps the beginning of the previous prompt and does not compute it again. A prompt
        # that starts like the one before (the same instructions, or a correction of the same
        # answer) is then computed differently, and rounding differences can change the answer,
        # even with temperature 0. Measured: the same prompt gave a different answer right after
        # itself. Ollama has no option to turn that off, so a reproducible run first sends a short
        # prompt sharing nothing with ours (one token, a fraction of a second): every answer is
        # then computed from scratch, whatever came before it (ADR 31).
        self.reproducible = reproducible

    def processor(self) -> str:
        """Where the loaded model runs, as `ollama ps` shows it: "GPU", "CPU", or "x% GPU" when it
        is split; "not loaded" if it is not in memory. Recorded with each measurement, since speed
        and even the exact answers depend on it (ADR 31)."""
        models = request_json("GET", f"{self.base_url}/api/ps", timeout=self.timeout).get("models", [])
        for m in models:
            if m.get("name") == self.model or m.get("model") == self.model:
                size, vram = int(m.get("size", 0)), int(m.get("size_vram", 0))
                if vram == 0:
                    return "CPU"
                return "GPU" if vram >= size else f"{round(100 * vram / size)}% GPU"
        return "not loaded"

    def unload(self) -> None:
        """Drop the model from Ollama's memory; the next request loads it fresh. A model that has
        served other requests can, rarely, answer a little differently from a freshly loaded one
        even with the reset below, so a reproducible run starts from a fresh model (ADR 31)."""
        request_json(
            "POST", f"{self.base_url}/api/generate", {"model": self.model, "keep_alive": 0}, timeout=self.timeout
        )

    def _post(self, prompt: str, options: dict) -> dict:
        body = {"model": self.model, "prompt": prompt, "stream": False, "think": False, "options": options}
        return request_json("POST", f"{self.base_url}/api/generate", body, timeout=self.timeout)

    def generate(self, prompt: str) -> Generation:
        # "think": False stops reasoning models such as Qwen3 from writing a hidden
        # chain of thought first, which is many times slower than the answer itself.
        # temperature 0 and a fixed seed: the same prompt gives the same answer, so a comparison
        # (rag compare) can be repeated and two answers differ only because their prompts do.
        options = {"temperature": 0, "seed": 0}
        if self.reproducible:
            self._post(RESET_PROMPT, options | {"num_predict": 1})
        data = self._post(prompt, options)
        if "response" not in data:
            raise ServiceError(f"Ollama returned no text for model '{self.model}'")
        return Generation(
            text=data["response"].strip(),
            tokens=int(data.get("eval_count", 0)),
            seconds=int(data.get("eval_duration", 0)) / 1e9,
        )
