"""
rag/embeddings.py - Turn text into vectors (numbers) so we can measure similarity.

TWO BACKENDS, CHOSEN AUTOMATICALLY
    1. OLLAMA ("nomic-embed-text"): real semantic embeddings. "cheap phone"
       and "budget mobile" end up close together. This is the preferred path.
    2. TF-IDF FALLBACK (pure Python + numpy): a classic information-retrieval
       technique. It matches on shared words. It is what the project uses if
       the embedding model has not been pulled yet, so nothing ever breaks.

Both produce an L2-normalised vector, so cosine similarity is just a dot
product:  sim(a, b) = a . b
"""
import hashlib
import json
import math
import os
import re

import numpy as np

from . import llm

# Where the pre-computed vectors are stored so startup is instant.
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(HERE, "data", "embeddings")

WORD_RE = re.compile(r"[a-z0-9]+")

# Very common English words carry no meaning for matching.
STOPWORDS = {
    "the", "a", "an", "of", "to", "in", "for", "and", "or", "is", "are",
    "was", "were", "what", "which", "who", "how", "many", "much", "show",
    "me", "give", "list", "all", "by", "on", "with", "from", "that", "this",
    "total", "please", "tell", "get", "i", "want", "need",
}


def tokenize(text):
    """Lowercase, split into words, drop stopwords, keep simple synonyms."""
    words = [w for w in WORD_RE.findall(text.lower()) if w not in STOPWORDS]
    return words


class TfidfVectorizer:
    """A minimal TF-IDF vectoriser (no scikit-learn needed).

    TF  = how often a word appears in this document
    IDF = how rare the word is across all documents (rare word = more signal)
    vector = TF * IDF, then L2-normalised
    """

    def __init__(self):
        self.vocab = {}      # word -> column index
        self.idf = None      # numpy array, one value per word

    def fit(self, corpus):
        n_docs = len(corpus)
        df = {}
        for doc in corpus:
            for word in set(tokenize(doc)):
                df[word] = df.get(word, 0) + 1
        self.vocab = {w: i for i, w in enumerate(sorted(df))}
        # smoothed inverse document frequency
        self.idf = np.array(
            [math.log((1 + n_docs) / (1 + df[w])) + 1.0 for w in self.vocab],
            dtype=np.float32,
        )
        return self

    def transform(self, texts):
        if isinstance(texts, str):
            texts = [texts]
        matrix = np.zeros((len(texts), len(self.vocab)), dtype=np.float32)
        for r, text in enumerate(texts):
            counts = {}
            for word in tokenize(text):
                counts[word] = counts.get(word, 0) + 1
            for word, count in counts.items():
                col = self.vocab.get(word)
                if col is not None:
                    matrix[r, col] = (1.0 + math.log(count)) * self.idf[col]
        return _l2_normalise(matrix)

    def fit_transform(self, corpus):
        return self.fit(corpus).transform(corpus)


def _l2_normalise(matrix):
    """Scale every row to length 1 so dot product == cosine similarity."""
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


class Embedder:
    """One object the rest of the app uses: `embedder.encode([...])`.

    It decides ONCE (at construction) whether it can use Ollama embeddings,
    fits the TF-IDF fallback only if needed, and caches results on disk.
    """

    def __init__(self, prefer_ollama=True, cache_namespace="default"):
        self.backend = "tfidf"
        self.vectorizer = None
        self.namespace = cache_namespace
        if prefer_ollama and llm.embeddings_available():
            self.backend = "ollama"
        os.makedirs(CACHE_DIR, exist_ok=True)

    # -- public -------------------------------------------------------------
    @property
    def backend_label(self):
        if self.backend == "ollama":
            return f"ollama:{llm.EMBED_MODEL}"
        return "tfidf-fallback"

    def encode(self, texts):
        """Return an (n, d) float32 matrix of L2-normalised vectors."""
        if isinstance(texts, str):
            texts = [texts]
        if self.backend == "ollama":
            try:
                vectors = np.asarray(llm.embed(texts), dtype=np.float32)
                if vectors.ndim == 2 and vectors.shape[0] == len(texts):
                    return _l2_normalise(vectors)
            except Exception:
                # Model disappeared mid-run -> degrade gracefully, never crash.
                self.backend = "tfidf"
                self.vectorizer = None

        # TF-IDF path: the vectorizer must be fitted on the SAME corpus it
        # will later be queried with, otherwise dimensions do not line up.
        if self.vectorizer is None:
            self.vectorizer = TfidfVectorizer().fit(texts)
        return self.vectorizer.transform(texts)

    def encode_query(self, text):
        """Encode a single query string against an already-fitted corpus."""
        return self.encode([text])[0]

    # -- disk cache ---------------------------------------------------------
    def _cache_path(self, key):
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
        return os.path.join(CACHE_DIR, f"{self.namespace}_{digest}.npz")

    def encode_cached(self, texts, key):
        """Like encode() but stores the matrix under `key` for next startup.

        IMPORTANT: the TF-IDF path is NOT cached to disk. TF-IDF only makes
        sense against the exact corpus it was fitted on, and that corpus is
        tiny (8 table descriptions / 50 example questions), so re-fitting is
        instant. Caching it would leave the vectoriser in the wrong state on
        the next run and produce a dimension mismatch. Ollama embeddings are
        expensive, so THAT path is cached.
        """
        if self.backend != "ollama":
            self.vectorizer = None
            return self.encode(texts)

        path = self._cache_path(f"{self.backend}:{key}")
        if os.path.exists(path):
            try:
                with np.load(path) as data:
                    return data["vectors"]
            except Exception:
                pass
        vectors = self.encode(texts)
        try:
            np.savez_compressed(path, vectors=vectors)
        except Exception:
            pass
        return vectors


def cosine_top_k(query_vec, matrix, k=5):
    """Return the indices of the k most similar rows, best first."""
    if matrix is None or len(matrix) == 0:
        return []
    # Defensive: a dimension mismatch means the wrong vectoriser was used.
    # Returning nothing lets the caller fall back instead of crashing.
    if matrix.shape[1] != len(query_vec):
        return []
    scores = matrix @ query_vec           # both sides are L2-normalised
    k = min(k, len(scores))
    order = np.argsort(-scores)[:k]
    return [(int(i), float(scores[i])) for i in order]
