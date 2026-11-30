"""
app/routes.py - Every HTTP endpoint the browser talks to.

The routes are thin: they validate the input, call rag/pipeline.py, and
return JSON. No SQL logic lives here.
"""
import json
import traceback

from flask import (Blueprint, Response, jsonify, render_template, request,
                   stream_with_context)

from rag import llm
from rag.pipeline import Pipeline

api = Blueprint("api", __name__)

# Built lazily and reused - building the RAG indexes + loading the model is
# slow, and we only want to pay that cost once per server start.
_pipeline = None


def set_pipeline(pipeline):
    """Let app.py inject the single shared Pipeline instance."""
    global _pipeline
    _pipeline = pipeline


def get_pipeline():
    global _pipeline
    if _pipeline is None:
        _pipeline = Pipeline()
        _pipeline.load()
    return _pipeline


# 10 impressive, working questions used by the demo buttons in the UI.
DEMO_QUESTIONS = [
    "What is the total revenue from delivered orders?",
    "Show monthly sales totals for 2024.",
    "List the top 10 best selling products by units sold.",
    "Which city has the most customers?",
    "Show the top 5 customers by total spending.",
    "How many orders were cancelled?",
    "What is the average rating of each product?",
    "Show sales by state.",
    "Which payment method is used the most often?",
    "Find customers who placed more than 10 orders.",
]


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@api.route("/")
def index():
    return render_template("index.html")


# ---------------------------------------------------------------------------
# Status / configuration
# ---------------------------------------------------------------------------
@api.route("/api/health")
def health():
    """Startup banner data: is everything ready?"""
    pipeline = get_pipeline()
    running = llm.is_running()
    models = llm.list_models() if running else []
    return jsonify({
        "ollama_running": running,
        "models": models,
        "sql_model": _safe(lambda: llm.pick_sql_model()),
        "embedding_backend": pipeline.schema_rag.embedder.backend_label,
        "embeddings_ready": llm.embeddings_available(),
        "database_ready": _db_ready(),
        "schema_rag": "ready",
        "few_shot_examples": len(pipeline.few_shot.examples),
        "cache": pipeline.cache.stats(),
        "requests": pipeline.logger.stats(),
    })


@api.route("/api/models")
def models():
    """Model selector dropdown data."""
    installed = llm.list_models()
    return jsonify({
        "installed": installed,
        "recommended": [llm.DEFAULT_SQL_MODEL, llm.CODING_SQL_MODEL],
        "default": _safe(lambda: llm.pick_sql_model()) or llm.DEFAULT_SQL_MODEL,
        "missing": [m for m in (llm.DEFAULT_SQL_MODEL, llm.CODING_SQL_MODEL,
                                llm.EMBED_MODEL) if not llm.has_model(m)],
    })


@api.route("/api/schema")
def schema():
    """Schema explorer sidebar: tables, columns, row counts, sample rows."""
    pipeline = get_pipeline()
    tables = []
    for table in pipeline.schema_rag.table_info():
        columns, rows = pipeline.executor.sample_rows(table["name"], n=3)
        tables.append({
            "name": table["name"],
            "description": table.get("description", ""),
            "row_count": table.get("row_count", 0),
            "columns": [{"name": c["name"], "type": c.get("type", "TEXT"),
                         "description": c.get("description", "")}
                        for c in table.get("columns", [])],
            "sample_columns": columns,
            "sample_rows": rows,
        })
    return jsonify({"tables": tables, "join_paths": pipeline.schema_rag.join_paths})


@api.route("/api/examples")
def examples():
    return jsonify({"examples": DEMO_QUESTIONS})


# ---------------------------------------------------------------------------
# The main question endpoint
# ---------------------------------------------------------------------------
@api.route("/api/ask", methods=["POST"])
def ask():
    body = request.get_json(silent=True) or {}
    question = (body.get("question") or "").strip()
    if not question:
        return jsonify({"success": False, "stage": "input",
                        "error": "Please type a question first."})

    if not llm.is_running():
        return jsonify({"success": False, "stage": "ollama",
                        "error": "Ollama is not running. Start the Ollama app "
                                 "and try again."})

    try:
        answer = get_pipeline().ask(
            question,
            model=body.get("model") or None,
            use_rag=bool(body.get("use_rag", True)),
            use_fewshot=bool(body.get("use_fewshot", True)),
            use_self_correction=bool(body.get("use_self_correction", True)),
            use_cache=bool(body.get("use_cache", True)),
            check_ambiguity=bool(body.get("check_ambiguity", True)),
            conversation=body.get("conversation") or None,
        )
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "stage": "internal",
                        "error": "Something went wrong while answering. "
                                 "Please try a different question."})
    return jsonify(answer)


@api.route("/api/ask/stream", methods=["POST"])
def ask_stream_route():
    """Same as /api/ask but sends progress as Server-Sent Events.

    The browser then shows: "searching schema..." -> the SQL being typed out
    live -> the results table. It is the same pipeline, so the final event is
    byte-for-byte the /api/ask response.
    """
    body = request.get_json(silent=True) or {}
    question = (body.get("question") or "").strip()

    if not question:
        return jsonify({"success": False, "stage": "input",
                        "error": "Please type a question first."})
    if not llm.is_running():
        return jsonify({"success": False, "stage": "ollama",
                        "error": "Ollama is not running. Start the Ollama app "
                                 "and try again."})

    def generate():
        pipeline = get_pipeline()
        try:
            for event in pipeline.ask_stream(
                    question,
                    model=body.get("model") or None,
                    use_rag=bool(body.get("use_rag", True)),
                    use_fewshot=bool(body.get("use_fewshot", True)),
                    use_self_correction=bool(body.get("use_self_correction", True)),
                    use_cache=bool(body.get("use_cache", True)),
                    check_ambiguity=bool(body.get("check_ambiguity", True)),
                    conversation=body.get("conversation") or None):
                yield f"data: {json.dumps(event)}\n\n"
        except Exception:
            traceback.print_exc()
            yield "data: " + json.dumps({
                "type": "error", "success": False, "stage": "internal",
                "error": "Something went wrong while answering. "
                         "Please try a different question."}) + "\n\n"
        yield "data: {\"type\": \"done\"}\n\n"

    return Response(stream_with_context(generate()),
                    mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache",
                             "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------------------
# Lazy extras - called AFTER the table is already on screen, so the user
# never waits for them.
# ---------------------------------------------------------------------------
@api.route("/api/summarize", methods=["POST"])
def summarize():
    body = request.get_json(silent=True) or {}
    try:
        text = get_pipeline().summarize_result(
            body.get("question", ""), body.get("columns", []),
            body.get("rows", []), model=body.get("model") or None)
    except Exception as exc:
        text = f"(summary unavailable: {exc})"
    return jsonify({"summary": text})


@api.route("/api/explain", methods=["POST"])
def explain():
    body = request.get_json(silent=True) or {}
    try:
        text = get_pipeline().explain_sql(body.get("sql", ""),
                                          model=body.get("model") or None)
    except Exception as exc:
        text = f"(explanation unavailable: {exc})"
    return jsonify({"explanation": text})


@api.route("/api/followups", methods=["POST"])
def followups():
    body = request.get_json(silent=True) or {}
    try:
        questions = get_pipeline().suggest_followups(
            body.get("question", ""), body.get("columns", []),
            model=body.get("model") or None)
    except Exception:
        questions = []
    return jsonify({"questions": questions})


# ---------------------------------------------------------------------------
# History, favourites and statistics
# ---------------------------------------------------------------------------
@api.route("/api/history")
def history():
    limit = int(request.args.get("limit", 25))
    return jsonify({"history": get_pipeline().logger.recent(limit)})


@api.route("/api/history/favorites")
def favorites():
    return jsonify({"history": get_pipeline().logger.favorites()})


@api.route("/api/history/<entry_id>/favorite", methods=["POST"])
def toggle_favorite(entry_id):
    state = get_pipeline().logger.toggle_favorite(entry_id)
    return jsonify({"favorite": state})


@api.route("/api/history/clear", methods=["POST"])
def clear_history():
    get_pipeline().logger.clear()
    return jsonify({"ok": True})


@api.route("/api/stats")
def stats():
    pipeline = get_pipeline()
    return jsonify({"cache": pipeline.cache.stats(),
                    "requests": pipeline.logger.stats()})


@api.route("/api/cache/clear", methods=["POST"])
def clear_cache():
    get_pipeline().cache.clear()
    return jsonify({"ok": True})


@api.route("/api/prewarm", methods=["POST"])
def prewarm():
    body = request.get_json(silent=True) or {}
    ok = llm.prewarm(body.get("model") or None)
    return jsonify({"ok": ok})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _safe(fn):
    try:
        return fn()
    except Exception:
        return None


def _db_ready():
    import os
    from rag.pipeline import DB_PATH
    return os.path.exists(DB_PATH)
