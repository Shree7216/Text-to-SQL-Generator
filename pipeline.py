"""
rag/pipeline.py - THE orchestrator. One ask() call runs the whole GenAI chain.

    question
      |
      +- (optional) ambiguity check            -> ask for clarification
      +- Schema-RAG retrieval                  -> only relevant tables
      +- few-shot retrieval                    -> 3 similar examples
      +- LLM generates SQL                     (temperature 0)
      +- sqlparse validation  (guardrail)      -> block non-SELECT
      +- execute read-only (+auto LIMIT, timeout)
      +- if it errors: self-correction loop    -> up to 2 repairs
      +- build the result dict (rows + timings + provenance)
      |

LATER, on demand (so the table shows up fast):
      +- summarize_result()  1-2 sentence English answer
      +- explain_sql()       step-by-step explanation
      +- suggest_followups() 3 next questions
"""
import os
import threading
import time

from . import llm, validator
from .cache import ResponseCache
from .executor import SQLExecutor
from .fewshot import FewShotRetriever
from .logger import RequestLogger
from .schema_rag import SchemaRAG
from .self_correction import SelfCorrectionLoop, clean_sql
from prompts import prompts

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(HERE, "data", "store.db")

# Words that hint the user has NOT said how to rank/measure things.
VAGUE_WORDS = {"best", "worst", "good", "bad", "popular", "important",
               "successful", "interesting", "nice", "big", "small"}

# If the question contains any of these, a normal analyst could answer it
# without asking back, so we skip the clarifying-question step entirely.
MEASURABLE_HINTS = ("how many", "how much", "count", "number of", "total",
                    "sum", "average", "avg", "revenue", "amount", "price",
                    "rating", "quantity", "percentage", "percent", "list",
                    "which", "top ", "per ", "by ", "between", "greater",
                    "less", "more than", "in 20")


class Pipeline:
    def __init__(self, db_path=DB_PATH, max_rows=500, timeout_s=10.0,
                 top_k_tables=4, few_shot_k=3, max_repairs=2):
        self.db_path = db_path
        self.schema_rag = SchemaRAG(top_k=top_k_tables)
        self.few_shot = FewShotRetriever(k=few_shot_k)
        self.executor = SQLExecutor(db_path, max_rows=max_rows, timeout_s=timeout_s)
        self.corrector = SelfCorrectionLoop(self.executor, max_attempts=max_repairs)
        self.cache = ResponseCache()
        self.logger = RequestLogger()
        self.max_rows = max_rows
        self._loaded = False
        self._load_lock = threading.Lock()

    # ------------------------------------------------------------------ setup
    def load(self):
        """Build the vector indexes once at start-up (cheap after first run).

        Thread-safe: the background warm-up thread and the first HTTP request
        can both call this at the same time.
        """
        if self._loaded:
            return self
        with self._load_lock:
            if self._loaded:
                return self
            self.schema_rag.load()
            self.few_shot.load()
            self._loaded = True
        return self

    def prewarm(self, model=None):
        """Load the LLM into RAM so the first real question is not slow."""
        return llm.prewarm(model)

    # -------------------------------------------------------------- main call
    def ask(self, question, model=None, use_rag=True, use_fewshot=True,
            use_self_correction=True, use_cache=True, conversation=None,
            check_ambiguity=True):
        """Answer one question and return a finished dict.

        This simply drains ask_stream() and returns the last result/error
        event, so the web UI and the plain API can never drift apart - they
        run the exact same code path.
        """
        final = None
        for event in self.ask_stream(
                question, model=model, use_rag=use_rag, use_fewshot=use_fewshot,
                use_self_correction=use_self_correction, use_cache=use_cache,
                conversation=conversation, check_ambiguity=check_ambiguity):
            if event.get("type") in ("result", "error"):
                final = event
        if final is None:
            return self._fail("Something went wrong while answering.", "internal",
                              question=question)
        final.pop("type", None)
        return final

    def ask_stream(self, question, model=None, use_rag=True, use_fewshot=True,
                   use_self_correction=True, use_cache=True, conversation=None,
                   check_ambiguity=True):
        """Same job as ask(), but YIELDS progress events as they happen.

        Event types (the frontend draws each one):
            {"type": "stage",   "stage": "retrieval"|"generation"|"execution"}
            {"type": "context", "tables": [...], "few_shot_used": [...]}
            {"type": "token",   "text": "SELECT ..."}      <- live SQL typing
            {"type": "sql",     "sql": "..."}              <- cleaned, validated
            {"type": "result",  ...full answer dict...}
            {"type": "error",   ...same shape as ask() errors...}
        """
        self.load()
        started = time.perf_counter()
        question = (question or "").strip()

        if not question:
            yield {"type": "error", **self._fail("Please type a question first.", "input")}
            return

        # ---- 0. cache -------------------------------------------------
        cache_key = self.cache.make_key(question, model, use_rag, use_fewshot)
        cached = self.cache.get(cache_key) if use_cache else None

        timings = {}
        if cached:
            sql = cached["sql"]
            retrieved = cached.get("retrieved", {})
            few_shot_used = cached.get("few_shot_used", [])
            repairs = cached.get("repairs_used", 0)
            attempts = cached.get("attempts", [])
            assumptions = cached.get("assumptions", "")
            from_cache = True
            llm_stats = {}
            # Tell the UI straight away what the cached answer used.
            yield {"type": "context", "tables": retrieved.get("tables", []),
                   "scores": retrieved.get("scores", {}),
                   "join_paths": retrieved.get("join_paths", []),
                   "few_shot_used": few_shot_used, "cached": True}
        else:
            from_cache = False
            # ---- 1. ambiguity check (only for vague questions) -------
            assumptions = ""
            if check_ambiguity and self._looks_vague(question):
                yield {"type": "stage", "stage": "ambiguity"}
                verdict = self._check_ambiguity(question, model)
                if verdict.startswith("AMBIGUOUS:"):
                    yield {"type": "error", **self._fail(
                        verdict.split(":", 1)[1].strip(), "clarification",
                        question=question)}
                    return
                if verdict.startswith("ASSUME:"):
                    assumptions = verdict.split(":", 1)[1].strip()

            # ---- 2. Schema-RAG ---------------------------------------
            yield {"type": "stage", "stage": "retrieval"}
            t0 = time.perf_counter()
            if use_rag:
                retrieved = self.schema_rag.retrieve(question)
                schema_text = retrieved["schema_text"]
            else:
                retrieved = {"tables": [t["name"] for t in self.schema_rag.tables],
                             "scores": {}, "join_paths": self.schema_rag.join_paths}
                schema_text = self.schema_rag.full_schema_text()
            timings["retrieval_ms"] = round((time.perf_counter() - t0) * 1000, 1)

            # ---- 3. few-shot ------------------------------------------
            t1 = time.perf_counter()
            if use_fewshot:
                found = self.few_shot.retrieve(question)
                examples = [ex for ex, _ in found]
                few_shot_used = [ex["question"] for ex in examples]
            else:
                examples, few_shot_used = [], []
            timings["fewshot_ms"] = round((time.perf_counter() - t1) * 1000, 1)

            yield {"type": "context", "tables": retrieved.get("tables", []),
                   "scores": retrieved.get("scores", {}),
                   "join_paths": retrieved.get("join_paths", []),
                   "few_shot_used": few_shot_used, "cached": False}

            # ---- 4. generate SQL (streamed token by token) ------------
            prompt = prompts.SQL_GENERATION.format(
                schema=schema_text,
                few_shot=prompts.build_few_shot(examples),
                question=self._with_context(question, conversation),
            )
            yield {"type": "stage", "stage": "generation"}
            t2 = time.perf_counter()
            raw_sql, llm_stats = "", {}
            try:
                for chunk in llm.stream_generate(prompt, model=model,
                                                 temperature=0.0, num_predict=250,
                                                 stats_out=llm_stats):
                    raw_sql += chunk
                    yield {"type": "token", "text": chunk}
            except Exception as exc:
                yield {"type": "error", **self._fail(
                    f"Could not generate SQL: {exc}", "generation",
                    question=question)}
                return
            timings["generation_ms"] = round((time.perf_counter() - t2) * 1000, 1)
            model_used = llm_stats.get("model") or (model or llm.pick_sql_model())

            raw_sql = clean_sql(raw_sql)

            # ---- 5. validate -----------------------------------------
            if validator.is_cannot_answer(raw_sql):
                yield {"type": "error", **self._fail(
                    "That question cannot be answered from this database.",
                    "cannot_answer", question=question,
                    retrieved_tables=retrieved.get("tables", []))}
                return

            is_valid, reason, sql = validator.validate_sql(raw_sql)
            if not is_valid:
                self.logger.log({
                    "question": question, "sql": raw_sql, "success": False,
                    "stage": "validation", "error": reason, "model": model_used,
                    "prompt_version": prompts.PROMPT_VERSION,
                })
                yield {"type": "error", **self._fail(
                    reason, "validation", question=question, sql=raw_sql,
                    retrieved_tables=retrieved.get("tables", []))}
                return

            repairs, attempts = 0, []
            yield {"type": "sql", "sql": sql}

        # ---- 6. execute (+ self-correction) ---------------------------
        yield {"type": "stage", "stage": "execution"}
        t3 = time.perf_counter()
        if not cached and use_self_correction:
            outcome = self.corrector.run(sql, schema_text, model=model)
            sql = outcome["sql"]
            repairs = outcome["repairs_used"]
            attempts = outcome["attempts"]
            result = outcome["result"]
            exec_error = outcome["error"]
        else:
            try:
                result, exec_error = self.executor.execute(sql), ""
            except Exception as exc:
                result, exec_error = None, getattr(exc, "message", str(exc))
        timings["execution_ms"] = round((time.perf_counter() - t3) * 1000, 1)

        if result is None:
            self.logger.log({
                "question": question, "sql": sql, "success": False,
                "stage": "execution", "error": exec_error, "attempts": attempts,
                "repairs_used": repairs, "model": model,
                "prompt_version": prompts.PROMPT_VERSION,
            })
            yield {"type": "error", **self._fail(
                exec_error or "The query could not be run.", "execution",
                question=question, sql=sql, attempts=attempts,
                repairs_used=repairs, retrieved_tables=retrieved.get("tables", []))}
            return

        # ---- 7. store in cache ---------------------------------------
        if not cached and use_cache:
            self.cache.set(cache_key, {
                "sql": sql,
                "retrieved": retrieved,
                "few_shot_used": few_shot_used,
                "repairs_used": repairs,
                "attempts": attempts,
                "assumptions": assumptions,
            })

        timings["total_ms"] = round((time.perf_counter() - started) * 1000, 1)

        response = {
            "success": True,
            "question": question,
            "sql": sql,
            "columns": result["columns"],
            "rows": result["rows"],
            "row_count": result["row_count"],
            "truncated": result["truncated"],
            "added_limit": result["added_limit"],
            "retrieved_tables": retrieved.get("tables", []),
            "retrieval_scores": retrieved.get("scores", {}),
            "join_paths": retrieved.get("join_paths", []),
            "few_shot_used": few_shot_used,
            "attempts": attempts,
            "repairs_used": repairs,
            "assumptions": assumptions,
            "model": model or llm.pick_sql_model(),
            "prompt_version": prompts.PROMPT_VERSION,
            "cached": from_cache,
            "latency": timings,
            "llm_stats": llm_stats,
            "embedding_backend": self.schema_rag.embedder.backend_label,
        }

        logged = self.logger.log({
            "question": question, "sql": sql, "success": True,
            "retrieved_tables": response["retrieved_tables"],
            "few_shot_used": few_shot_used,
            "repairs_used": repairs, "row_count": result["row_count"],
            "model": response["model"], "latency": timings,
            "cached": from_cache, "prompt_version": prompts.PROMPT_VERSION,
            "embedding_backend": response["embedding_backend"],
            "assumptions": assumptions,
        })
        response["id"] = logged.get("id")
        yield {"type": "result", **response}

    # --------------------------------------------------------- lazy features
    def summarize_result(self, question, columns, rows, model=None):
        """Turn the result table into 1-2 sentences of plain English."""
        preview = self._rows_preview(rows)
        prompt = prompts.SUMMARIZE_RESULTS.format(
            question=question, columns=", ".join(map(str, columns)), rows=preview)
        try:
            text, _ = llm.generate(prompt, model=model, temperature=0.2,
                                   num_predict=120)
            return text.strip()
        except Exception as exc:
            return f"(summary unavailable: {exc})"

    def explain_sql(self, sql, model=None):
        """Explain the SQL step by step for a non-technical reader."""
        try:
            text, _ = llm.generate(
                prompts.EXPLAIN_SQL.format(sql=sql), model=model,
                temperature=0.2, num_predict=250)
            return text.strip()
        except Exception as exc:
            return f"(explanation unavailable: {exc})"

    def suggest_followups(self, question, columns, model=None):
        """Three natural next questions."""
        try:
            text, _ = llm.generate(
                prompts.SUGGEST_FOLLOWUPS.format(
                    question=question, columns=", ".join(map(str, columns))),
                model=model, temperature=0.4, num_predict=120)
            lines = [ln.strip(" -0123456789.") for ln in text.splitlines() if ln.strip()]
            return [ln for ln in lines if len(ln) > 5][:3]
        except Exception:
            return []

    # ------------------------------------------------------------- internals
    @staticmethod
    def _looks_vague(question):
        """Heuristic gate so the ambiguity LLM call rarely has to run.

        A question is only treated as vague when it uses a fuzzy word
        ("best", "popular") WITHOUT saying how to measure it. This keeps
        normal questions like "how many orders were cancelled?" on the fast
        path.
        """
        text = question.lower()
        words = set(text.split())
        if not (words & VAGUE_WORDS):
            return False
        return not any(hint in text for hint in MEASURABLE_HINTS)

    def _check_ambiguity(self, question, model):
        """Returns 'CLEAR' | 'AMBIGUOUS: ...' | 'ASSUME: ...'."""
        try:
            text, _ = llm.generate(
                prompts.AMBIGUITY_CHECK.format(
                    question=question, schema=self.schema_rag.schema_summary()),
                model=model, temperature=0.0, num_predict=60)
        except Exception:
            return "CLEAR"
        first_line = text.strip().splitlines()[0].strip() if text.strip() else "CLEAR"
        upper = first_line.upper()
        if upper.startswith("AMBIGUOUS"):
            return "AMBIGUOUS:" + first_line.split(":", 1)[-1]
        if upper.startswith("ASSUME"):
            return "ASSUME:" + first_line.split(":", 1)[-1]
        return "CLEAR"

    @staticmethod
    def _with_context(question, conversation):
        """Add the previous turns so follow-ups like 'now only Mumbai' work."""
        if not conversation:
            return question
        lines = []
        for turn in conversation[-3:]:          # keep the prompt short
            if turn.get("question"):
                lines.append(f"Earlier question: {turn['question']}")
            if turn.get("sql"):
                lines.append(f"SQL used: {turn['sql']}")
        lines.append(f"Follow-up question (modify the query above): {question}")
        return "\n".join(lines)

    @staticmethod
    def _rows_preview(rows, limit=20):
        """Compact, truncated text of the result rows for the summary prompt."""
        out = []
        for row in rows[:limit]:
            cells = [str(c)[:40] for c in row]
            out.append(" | ".join(cells))
        if len(rows) > limit:
            out.append(f"... and {len(rows) - limit} more rows")
        return "\n".join(out) if out else "(no rows returned)"

    @staticmethod
    def _fail(message, stage, question="", sql="", attempts=None,
              repairs_used=0, retrieved_tables=None):
        return {
            "success": False, "error": message, "stage": stage,
            "question": question, "sql": sql,
            "attempts": attempts or [], "repairs_used": repairs_used,
            "retrieved_tables": retrieved_tables or [],
        }
