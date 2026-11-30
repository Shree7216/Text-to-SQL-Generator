"""
tests/test_rag.py - the retrieval half of the pipeline.

These tests run WITHOUT Ollama: the embedder automatically falls back to
TF-IDF, so the suite still works on a fresh machine.
"""
import numpy as np

from rag.embeddings import Embedder, cosine_top_k
from rag.fewshot import FewShotRetriever
from rag.fewshot_library import FEW_SHOT_EXAMPLES
from rag.schema_rag import SchemaRAG


# --------------------------------------------------------------------------
# cosine similarity
# --------------------------------------------------------------------------
def test_cosine_top_k_returns_best_first():
    matrix = np.array([[1.0, 0.0], [0.0, 1.0], [0.7, 0.7]], dtype=np.float32)
    hits = cosine_top_k(np.array([1.0, 0.0], dtype=np.float32), matrix, k=2)
    assert [i for i, _ in hits] == [0, 2]


def test_cosine_top_k_handles_dimension_mismatch():
    matrix = np.array([[1.0, 0.0, 0.0]], dtype=np.float32)
    assert cosine_top_k(np.array([1.0, 0.0], dtype=np.float32), matrix) == []


def test_embedder_returns_unit_vectors():
    emb = Embedder(cache_namespace="test")
    vectors = emb.encode(["how many orders", "list all products"])
    norms = np.linalg.norm(vectors, axis=1)
    assert np.allclose(norms, 1.0, atol=1e-4)


# --------------------------------------------------------------------------
# Schema-RAG
# --------------------------------------------------------------------------
def test_schema_rag_retrieves_relevant_tables():
    rag = SchemaRAG(top_k=4)
    result = rag.retrieve("How many orders were cancelled?")
    assert result["tables"], "at least one table must be returned"
    assert "orders" in result["tables"]
    assert "TABLE orders" in result["schema_text"]


def test_lexical_guarantee_keeps_named_tables():
    """A table the user literally names must survive pruning."""
    rag = SchemaRAG(top_k=4)
    for question, must_include in [
        ("customers who have placed more than 15 orders", "customers"),
        ("show the 5 most expensive products", "products"),
        ("which employees handled the most orders", "employees"),
        ("top brands by number of order items sold", "order_items"),
    ]:
        tables = rag.retrieve(question)["tables"]
        assert must_include in tables, f"{must_include} missing for: {question}"


def test_retrieval_is_capped_at_top_k():
    rag = SchemaRAG(top_k=4)
    tables = rag.retrieve("revenue by category for delivered orders")["tables"]
    assert len(tables) <= 4


def test_full_schema_text_contains_every_table():
    rag = SchemaRAG(top_k=4)
    text = rag.full_schema_text()
    for name in ["customers", "products", "orders", "order_items",
                 "categories", "payments", "reviews", "employees"]:
        assert f"TABLE {name}" in text


def test_schema_rag_returns_join_paths():
    rag = SchemaRAG(top_k=4)
    result = rag.retrieve("product name with its category name")
    assert "join_paths" in result
    assert result["schema_text"]


# --------------------------------------------------------------------------
# Few-shot retrieval
# --------------------------------------------------------------------------
def test_fewshot_library_is_large_enough():
    assert len(FEW_SHOT_EXAMPLES) >= 40


def test_fewshot_retriever_returns_k_examples():
    retriever = FewShotRetriever(k=3)
    examples = retriever.retrieve_examples("How many customers live in Mumbai?")
    assert len(examples) == 3
    for example in examples:
        assert example["question"] and example["sql"]


def test_fewshot_examples_have_valid_shape():
    for example in FEW_SHOT_EXAMPLES:
        assert isinstance(example, dict)
        assert example.get("question") and example.get("sql")
