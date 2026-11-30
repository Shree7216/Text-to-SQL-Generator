"""
tools/health_check.py - Is everything ready to run?  (Run this first!)

Checks, in order:
    1. Python packages are installed
    2. data/store.db exists and has the expected tables/rows
    3. Ollama is running
    4. Which models are installed (and which are missing)
    5. The RAG indexes can be built and retrieve sensible tables

Usage:
    python tools/health_check.py
"""
import os
import sys

# Make `import rag...` work when run from the project root or from tools/.
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

OK, WARN, BAD = "[ OK ]", "[WARN]", "[FAIL]"
problems = []


def line(status, text):
    print(f"{status} {text}")


def check_packages():
    print("\n--- 1. Python packages ---")
    for module, label in [("flask", "flask"), ("requests", "requests"),
                          ("faker", "Faker"), ("sqlparse", "sqlparse"),
                          ("numpy", "numpy")]:
        try:
            __import__(module)
            line(OK, f"{label} installed")
        except Exception:
            line(BAD, f"{label} MISSING -> pip install -r requirements.txt")
            problems.append(label)


def check_database():
    print("\n--- 2. Database ---")
    import sqlite3
    db_path = os.path.join(ROOT, "data", "store.db")
    if not os.path.exists(db_path):
        line(BAD, "data/store.db not found -> run: python create_database.py")
        problems.append("store.db")
        return
    size_mb = round(os.path.getsize(db_path) / (1024 * 1024), 1)
    conn = sqlite3.connect(db_path)
    total = 0
    for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        count = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        total += count
        line(OK, f"{name:<14} {count:>8,} rows")
    conn.close()
    line(OK, f"Total {total:,} rows ({size_mb} MB)")
    if total < 1000:
        line(WARN, "Database looks small - did you run the new create_database.py?")
    for extra in ("schema_descriptions.json",):
        path = os.path.join(ROOT, "data", extra)
        line(OK if os.path.exists(path) else BAD, f"data/{extra}")
        if not os.path.exists(path):
            problems.append(extra)


def check_ollama():
    print("\n--- 3. Ollama ---")
    try:
        from rag import llm
    except Exception as exc:
        line(BAD, f"could not import rag.llm: {exc}")
        problems.append("rag")
        return None
    if not llm.is_running():
        line(BAD, "Ollama is not responding on http://127.0.0.1:11434")
        line(WARN, "Start the Ollama app (or run `ollama serve`) and retry.")
        problems.append("ollama")
        return llm
    models = llm.list_models()
    line(OK, f"Ollama running. Models: {', '.join(models) or 'none'}")

    print("\n--- 4. Models ---")
    if llm.has_model(llm.DEFAULT_SQL_MODEL):
        line(OK, f"SQL model available: {llm.DEFAULT_SQL_MODEL}")
    else:
        line(WARN, f"{llm.DEFAULT_SQL_MODEL} not found -> ollama pull llama3.2")
    if llm.has_model(llm.CODING_SQL_MODEL):
        line(OK, f"SQL model available: {llm.CODING_SQL_MODEL}")
    else:
        line(WARN, f"{llm.CODING_SQL_MODEL} not found -> ollama pull qwen2.5-coder:1.5b")
    if llm.embeddings_available():
        line(OK, f"Embedding model available: {llm.EMBED_MODEL}")
    else:
        line(WARN, f"{llm.EMBED_MODEL} not found -> ollama pull nomic-embed-text")
        line(WARN, "Schema-RAG will use the built-in TF-IDF fallback (still works).")
    return llm


def check_rag():
    print("\n--- 5. RAG retrieval ---")
    try:
        from rag.schema_rag import SchemaRAG
        from rag.fewshot import FewShotRetriever
    except Exception as exc:
        line(BAD, f"could not import RAG modules: {exc}")
        problems.append("rag")
        return
    rag = SchemaRAG().load()
    line(OK, f"Embedding backend: {rag.embedder.backend_label}")
    for question in ("How many orders were cancelled?",
                     "Show top 5 customers by spending in Mumbai",
                     "Average rating of each product"):
        result = rag.retrieve(question)
        line(OK, f"'{question[:40]}...' -> {result['tables']}")
    few = FewShotRetriever().load()
    hits = few.retrieve("top selling products")
    line(OK, f"Few-shot example for 'top selling products': "
             f"{hits[0][0]['question'] if hits else 'none'}")


def main():
    print("=" * 68)
    print("  TEXT-TO-SQL GENERATOR - HEALTH CHECK")
    print("=" * 68)
    check_packages()
    check_database()
    check_ollama()
    check_rag()
    print("\n" + "=" * 68)
    if problems:
        print(f"  RESULT: {len(problems)} problem(s) to fix: {sorted(set(problems))}")
    else:
        print("  RESULT: everything looks good. Run: python app.py")
    print("=" * 68)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
