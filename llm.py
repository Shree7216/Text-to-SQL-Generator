"""
rag/llm.py - A thin client for the LOCAL Ollama server.

WHY OLLAMA?
    Ollama runs open-source LLMs on your own laptop. Nothing leaves the
    machine, there is no API key and no cost - which is exactly what this
    project promises ("100% offline").

WHY 127.0.0.1 AND NOT "localhost"?
    On Windows, "localhost" can resolve to IPv6 (::1) while Ollama only
    listens on IPv4 (127.0.0.1). Using the IP directly avoids a very
    confusing "Ollama is not running" error.

WHY trust_env = False?
    If the machine has an HTTP proxy configured, `requests` would send even
    localhost traffic through it. Disabling that keeps the call local.
"""
import requests

# Default endpoints ---------------------------------------------------------
OLLAMA_URL = "http://127.0.0.1:11434"
OLLAMA_FALLBACK_URL = "http://localhost:11434"

# Models this project expects (the user pulls them with `ollama pull`)
EMBED_MODEL = "nomic-embed-text"          # for Schema-RAG / few-shot vectors
DEFAULT_SQL_MODEL = "llama3.2:latest"     # for writing SQL
CODING_SQL_MODEL = "qwen2.5-coder:1.5b"   # alternative, better at SQL

# One shared session that ignores system proxies.
SESSION = requests.Session()
SESSION.trust_env = False


class OllamaError(RuntimeError):
    """Raised when Ollama cannot be reached or returns an error."""


def _bases():
    """Try the IPv4 address first, then the hostname."""
    return (OLLAMA_URL, OLLAMA_FALLBACK_URL)


def get(path, timeout=10):
    """GET from Ollama, trying both addresses. Returns a Response or None."""
    for base in _bases():
        try:
            return SESSION.get(f"{base}{path}", timeout=timeout)
        except Exception:
            continue
    return None


def post(path, payload, timeout=300):
    """POST JSON to Ollama, trying both addresses. Returns a Response or None."""
    for base in _bases():
        try:
            return SESSION.post(f"{base}{path}", json=payload, timeout=timeout)
        except Exception:
            continue
    return None


# ---------------------------------------------------------------------------
# Status / model discovery
# ---------------------------------------------------------------------------
def is_running():
    """True if the Ollama server answers."""
    r = get("/api/tags", timeout=5)
    return r is not None and r.status_code == 200


def list_models():
    """Return the list of installed model names, e.g. ['llama3.2:latest']."""
    r = get("/api/tags", timeout=10)
    if r is None or r.status_code != 200:
        return []
    try:
        return [m.get("name", "") for m in r.json().get("models", [])]
    except Exception:
        return []


def has_model(name):
    """True if `name` (or its ':tag' variant) is installed."""
    names = list_models()
    if name in names:
        return True
    stem = name.split(":")[0]
    return any(n.split(":")[0] == stem for n in names)


def pick_sql_model(preferred=None):
    """Choose a sensible SQL model from what is actually installed.

    Order of preference: the requested model, then qwen2.5-coder, then any
    llama model, then whatever exists. This is why the app never breaks when
    the user has a different set of models.
    """
    installed = list_models()
    if not installed:
        raise OllamaError("No Ollama models found. Run: ollama pull llama3.2")

    def first_matching(substrings):
        for needle in substrings:
            for name in installed:
                if needle in name.lower():
                    return name
        return None

    for candidate in (preferred, DEFAULT_SQL_MODEL, CODING_SQL_MODEL):
        if candidate and has_model(candidate):
            for name in installed:
                if name.split(":")[0] == candidate.split(":")[0] or name == candidate:
                    return name

    return (first_matching(["qwen2.5-coder", "coder", "llama", "mistral", "phi"])
            or installed[0])


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------
def generate(prompt, model=None, temperature=0.0, num_predict=300,
             keep_alive="30m", timeout=300, stop=None):
    """Ask the model to complete `prompt`. Returns (text, meta).

    * temperature 0.0 -> deterministic, important for SQL.
    * num_predict   -> cap the answer length so a 3B model does not ramble
                       (faster on CPU).
    * keep_alive    -> keep the model in RAM between requests (avoids the
                       ~10s reload on every question).
    """
    model = model or pick_sql_model()
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "keep_alive": keep_alive,
        "options": {
            "temperature": temperature,
            "num_predict": num_predict,
            "top_p": 0.9,
        },
    }
    if stop:
        payload["options"]["stop"] = stop

    r = post("/api/generate", payload, timeout=timeout)
    if r is None:
        raise OllamaError("Could not reach Ollama. Is it running?")
    if r.status_code != 200:
        raise OllamaError(f"Ollama returned HTTP {r.status_code}")

    data = r.json()
    # Same numbers the streaming path reports, so both paths are comparable.
    meta = _chunk_stats(data, model)
    return data.get("response", "").strip(), meta


def stream_generate(prompt, model=None, temperature=0.0, num_predict=300,
                    keep_alive="30m", timeout=600, stats_out=None):
    """Yield text chunks as the model produces them (used for live streaming).

    If `stats_out` is a dict it is filled with the same token/latency numbers
    that generate() returns. Ollama sends them on the final (done) chunk, so
    the streaming path can still show the viva speed proof.
    """
    import json as _json
    model = model or pick_sql_model()
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": True,
        "keep_alive": keep_alive,
        "options": {"temperature": temperature, "num_predict": num_predict},
    }
    for base in _bases():
        try:
            with SESSION.post(f"{base}/api/generate", json=payload,
                              stream=True, timeout=timeout) as r:
                if r.status_code != 200:
                    continue
                for line in r.iter_lines():
                    if not line:
                        continue
                    chunk = _json.loads(line.decode("utf-8"))
                    if chunk.get("response"):
                        yield chunk["response"]
                    if chunk.get("done"):
                        if stats_out is not None:
                            stats_out.update(_chunk_stats(chunk, model))
                        return
                return
        except Exception:
            continue
    raise OllamaError("Could not stream from Ollama.")


def _chunk_stats(data, model):
    """Build the same stats dict as generate() from a streamed done-chunk."""
    prompt_tokens = data.get("prompt_eval_count", 0)
    output_tokens = data.get("eval_count", 0)
    prompt_ms = round(data.get("prompt_eval_duration", 0) / 1e6, 1)
    output_ms = round(data.get("eval_duration", 0) / 1e6, 1)
    return {
        "model": model,
        "total_duration_ms": round(data.get("total_duration", 0) / 1e6, 1),
        "eval_count": output_tokens,
        "prompt_tokens": prompt_tokens,
        "prompt_ms": prompt_ms,
        "output_ms": output_ms,
        "prompt_tokens_per_s": round(prompt_tokens / (prompt_ms / 1000), 1) if prompt_ms else 0,
        "output_tokens_per_s": round(output_tokens / (output_ms / 1000), 1) if output_ms else 0,
    }


def prewarm(model=None):
    """Load the model into RAM at startup so the first real question is fast."""
    try:
        model = model or pick_sql_model()
        generate("hi", model=model, num_predict=1, keep_alive="30m", timeout=180)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Embeddings (used by Schema-RAG and few-shot retrieval)
# ---------------------------------------------------------------------------
def embeddings_available():
    """True if an embedding model is installed."""
    return has_model(EMBED_MODEL)


def embed(texts, model=EMBED_MODEL, timeout=120):
    """Return a list of embedding vectors for a list of strings.

    Raises OllamaError if the embedding model is missing, so the caller can
    fall back to the TF-IDF vectoriser in rag/embeddings.py.
    """
    if isinstance(texts, str):
        texts = [texts]
    r = post("/api/embed", {"model": model, "input": texts}, timeout=timeout)
    if r is None or r.status_code != 200:
        # Older Ollama versions use /api/embeddings (one text at a time).
        vectors = []
        for t in texts:
            r2 = post("/api/embeddings", {"model": model, "prompt": t}, timeout=timeout)
            if r2 is None or r2.status_code != 200:
                raise OllamaError("Embedding model not available.")
            vectors.append(r2.json().get("embedding", []))
        return vectors
    return r.json().get("embeddings", [])
