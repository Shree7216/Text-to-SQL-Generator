"""
tools/pipeline_smoke.py - Test the GenAI pipeline WITHOUT starting the web app.

Useful when a question behaves oddly: this shows the generated SQL, the
retrieved tables, the timings and any self-correction attempts.

Usage:
    python tools/pipeline_smoke.py                 # runs the default 3 questions
    python tools/pipeline_smoke.py "your question" # runs one custom question
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from rag.pipeline import Pipeline  # noqa: E402

DEFAULT_QUESTIONS = [
    "How many orders were cancelled?",
    "Show the top 5 customers by total spending.",
    "What is the total revenue from delivered orders?",
]


def run(questions, model=None, use_rag=True, use_fewshot=True,
        use_self_correction=True, use_cache=True):
    pipe = Pipeline()
    print("Loading RAG indexes ...")
    pipe.load()
    print(f"Embedding backend: {pipe.schema_rag.embedder.backend_label}")
    print("=" * 70)

    for i, question in enumerate(questions, 1):
        print(f"\n[{i}] {question}")
        answer = pipe.ask(question, model=model, use_rag=use_rag,
                          use_fewshot=use_fewshot,
                          use_self_correction=use_self_correction,
                          use_cache=use_cache)
        if answer.get("success"):
            print(f"  SQL       : {answer['sql'][:200]}")
            print(f"  Tables    : {answer['retrieved_tables']}")
            print(f"  Rows      : {answer['row_count']}  "
                  f"(truncated={answer['truncated']})")
            print(f"  Repairs   : {answer['repairs_used']}")
            print(f"  Latency   : {answer['latency']}")
            print(f"  Preview   : {answer['rows'][:3]}")
        else:
            print(f"  FAILED at stage '{answer['stage']}': {answer['error']}")
            print(f"  SQL       : {answer.get('sql', '')[:200]}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    run(args if args else DEFAULT_QUESTIONS)
