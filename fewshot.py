"""
rag/fewshot.py - Retrieve the 3 most similar solved examples for a question.

DYNAMIC FEW-SHOT
    The library in fewshot_library.py has 50 verified pairs. Dumping all 50
    into the prompt would be far too slow. Instead we embed the QUESTION of
    every example, embed the user's question, and pick the 3 closest ones.
    Those 3 go into the SQL-generation prompt as "similar solved examples".

This is RAG applied to examples instead of to documents.
"""
from .embeddings import Embedder, cosine_top_k
from .fewshot_library import FEW_SHOT_EXAMPLES


class FewShotRetriever:
    def __init__(self, embedder=None, k=3, examples=None):
        self.k = k
        self.examples = examples if examples is not None else FEW_SHOT_EXAMPLES
        self.embedder = embedder or Embedder(cache_namespace="fewshot")
        self.vectors = None
        self._loaded = False

    def load(self):
        """Embed all example questions once (cached on disk)."""
        if self._loaded:
            return self
        questions = [ex["question"] for ex in self.examples]
        self.vectors = self.embedder.encode_cached(
            questions, key="fewshot:" + str(len(questions))
        )
        self._loaded = True
        return self

    def retrieve(self, question, k=None):
        """Return [(example_dict, similarity_score), ...] best first."""
        self.load()
        k = k or self.k
        query_vec = self.embedder.encode_query(question)
        hits = cosine_top_k(query_vec, self.vectors, k=k)
        return [(self.examples[i], score) for i, score in hits]

    def retrieve_examples(self, question, k=None):
        """Convenience: just the example dicts (what the prompt needs)."""
        return [ex for ex, _ in self.retrieve(question, k=k)]
