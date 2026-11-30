"""
rag/schema_rag.py - Schema-RAG: give the LLM ONLY the tables it needs.

THE PROBLEM
    8 tables x ~8 columns = a long schema description. Sending all of it on
    every question makes the prompt big, the model slow, and the model more
    likely to pick the wrong table.

THE IDEA (Retrieval-Augmented Generation)
    1. Write a plain-English description of every table and column once.
    2. Turn those descriptions into vectors.
    3. For a new question, embed the question and find the most similar
       table descriptions (cosine similarity).
    4. Send only those tables - plus the JOIN paths that connect them - to
       the LLM.

This is called Schema-RAG (schema retrieval) and it is the single biggest
quality + speed win in the project.
"""
import json
import os
import re

from .embeddings import Embedder, cosine_top_k

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SCHEMA_PATH = os.path.join(HERE, "data", "schema_descriptions.json")


class SchemaRAG:
    def __init__(self, schema_path=DEFAULT_SCHEMA_PATH, top_k=4,
                 embedder=None, expand_joins=True):
        self.schema_path = schema_path
        self.top_k = top_k
        self.expand_joins = expand_joins
        self.data = None
        self.tables = []            # list of table dicts from the JSON
        self.table_by_name = {}
        self.join_paths = []
        self.embedder = embedder or Embedder(cache_namespace="schema")
        self.vectors = None
        self.docs = []              # the text we embedded, one per table

    # ------------------------------------------------------------------ load
    def load(self):
        with open(self.schema_path, "r", encoding="utf-8") as fh:
            self.data = json.load(fh)
        self.tables = self.data.get("tables", [])
        self.table_by_name = {t["name"]: t for t in self.tables}
        self.join_paths = self.data.get("join_paths", [])

        # Build one searchable "document" per table.
        self.docs = [self._table_doc(t) for t in self.tables]
        # Embed them once and reuse (cached on disk between runs).
        self.vectors = self.embedder.encode_cached(
            self.docs, key="schema:" + ",".join(sorted(self.table_by_name))
        )
        return self

    def _table_doc(self, table):
        """Text used for similarity search - written to read like English."""
        parts = [f"table {table['name']}", table.get("description", "")]
        for col in table.get("columns", []):
            parts.append(f"{col['name']} {col.get('description', '')}")
            samples = col.get("sample_values")
            if samples:
                parts.append("e.g. " + ", ".join(str(s) for s in samples[:4]))
        return " ".join(parts)

    # --------------------------------------------------------------- retrieve
    def retrieve(self, question, k=None):
        """Return the pruned schema for a question.

        Result keys:
            tables       list of table names that will be sent to the LLM
            scores       similarity of each retrieved table
            join_paths   only the JOINs that connect the retrieved tables
            schema_text  the ready-to-inject schema snippet
        """
        if self.data is None:
            self.load()

        k = k or self.top_k
        query_vec = self.embedder.encode_query(question)
        hits = cosine_top_k(query_vec, self.vectors, k=k)

        # Always guarantee at least one table so the prompt is never empty.
        if not hits:
            hits = [(0, 0.0)]

        chosen = []
        scores = {}
        for i, score in hits:
            name = self.tables[i]["name"]
            if name not in chosen:
                chosen.append(name)
                scores[name] = round(score, 4)

        # Remember which table similarity liked most *before* the lexical rule
        # below can reorder the list - the join expansion is based on it.
        best = chosen[0] if chosen else None

        # LEXICAL GUARANTEE (hybrid retrieval: dense vectors + exact words).
        # Similarity search is fuzzy and occasionally drops a table the user
        # literally named ("customers who placed more than 15 orders" MUST see
        # `customers`). If the wording contains a table name, or its singular,
        # that table is forced into the prompt.
        forced = [t["name"] for t in self.tables
                  if self._mentioned(question, t["name"])]
        for name in reversed(forced):
            if name in chosen:
                chosen.remove(name)
            chosen.insert(0, name)
            scores.setdefault(name, 0.0)

        # A question about "orders" usually needs "customers" too, so that a
        # JOIN is possible. But expanding EVERY table would defeat the whole
        # point of pruning - so only the single best match gets its
        # neighbours.
        if self.expand_joins and best:
            for path in self.join_paths:
                if path["from"] == best and path["to"] not in chosen:
                    chosen.append(path["to"])
                elif path["to"] == best and path["from"] not in chosen:
                    chosen.append(path["from"])

        # Hard cap: the prompt never carries more than `k` tables. Fewer tables
        # = fewer tokens = faster prefill on a CPU. A table the user actually
        # named is never dropped, otherwise the answer is guaranteed wrong.
        chosen = list(dict.fromkeys(chosen))
        keep = [n for n in chosen if n in forced][:k]
        for name in chosen:
            if len(keep) >= k:
                break
            if name not in keep:
                keep.append(name)
        chosen = keep

        paths = [p for p in self.join_paths
                 if p["from"] in chosen and p["to"] in chosen]

        return {
            "tables": chosen,
            "scores": scores,
            "join_paths": paths,
            "schema_text": self.build_schema_text(chosen, paths),
        }

    # ------------------------------------------------------------ rendering
    # Words that do not become their singular by just dropping the final "s".
    _SINGULARS = {"categories": "category", "order_items": "order_item"}

    @classmethod
    def _mentioned(cls, question, table_name):
        """True if the question literally names this table (or its singular).

        "customers who placed more than 15 orders" -> matches `customers`
        "keep order item prices low"                -> matches `order_items`
        """
        text = " " + re.sub(r"[^a-z0-9]+", " ", question.lower()) + " "
        name = table_name.lower()
        singular = cls._SINGULARS.get(name, name[:-1] if name.endswith("s") else name)
        spaced = name.replace("_", " ")
        return (" " + name + " " in text
                or " " + singular + " " in text
                or " " + spaced + " " in text)

    @staticmethod
    def _short(text, max_words=9):
        """Trim a description to a few words.

        The prompt is re-read by the model on EVERY question, so every word
        costs time on a CPU. Nine words is plenty to identify a column.
        """
        words = str(text or "").split()
        if len(words) <= max_words:
            return " ".join(words)
        return " ".join(words[:max_words]) + "..."

    def build_schema_text(self, table_names, join_paths=None):
        """Turn a list of table names into a compact schema description."""
        lines = []
        for name in table_names:
            table = self.table_by_name.get(name)
            if not table:
                continue
            lines.append(f"TABLE {name}: {self._short(table.get('description', ''))}")
            for col in table.get("columns", []):
                lines.append(f"    {col['name']} {col.get('type', 'TEXT')}: "
                             f"{self._short(col.get('description', ''))}")
            lines.append("")

        if join_paths:
            lines.append("JOIN PATHS (use these to connect tables):")
            for p in join_paths:
                lines.append(f"    {p['from']} -> {p['to']} ON {p['on']}")
            lines.append("")

        notes = self.data.get("notes", []) if self.data else []
        if notes:
            lines.append("NOTES:")
            for n in notes:
                lines.append(f"    - {n}")
        return "\n".join(lines).strip()

    def full_schema_text(self):
        """The COMPLETE schema - used by the 'baseline' ablation run."""
        if self.data is None:
            self.load()
        names = [t["name"] for t in self.tables]
        return self.build_schema_text(names, self.join_paths)

    def schema_summary(self):
        """One line per table - used by the ambiguity-check prompt."""
        if self.data is None:
            self.load()
        return "\n".join(f"{t['name']}: {t.get('description', '')}" for t in self.tables)

    def table_info(self):
        """Structured schema for the UI: tables, columns, row counts, samples."""
        if self.data is None:
            self.load()
        return self.tables
