"""rag - the Generative-AI core of the Text-to-SQL project.

Modules (each one is a separate GenAI technique you can explain in the viva):
    llm.py             thin client for the local Ollama server
    embeddings.py      turns text into vectors (Ollama, with a TF-IDF fallback)
    schema_rag.py      Schema-RAG: retrieve only the relevant tables/columns
    fewshot.py         few-shot retrieval of similar solved examples
    validator.py       sqlparse based safety validation (read-only, SELECT only)
    executor.py        runs SQL safely: read-only, auto-LIMIT, timeout
    self_correction.py repair loop that feeds errors back to the LLM
    cache.py           avoids recomputing repeated questions
    logger.py          logs every request + latency per stage
    pipeline.py        orchestrates all of the above into one ask() call
"""
