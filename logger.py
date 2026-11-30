"""
rag/logger.py - Record every request so the project can PROVE its results.
(Phase 3)

WHAT IS LOGGED
    question, retrieved tables, few-shot ids, generated SQL, number of
    self-correction attempts, latency of each stage (retrieval / generation /
    execution / summary), whether it succeeded, the error if any, the model
    and the prompt version.

WHY
    * Phase 5 evaluation reads these logs to build the accuracy/latency report.
    * The UI "Query history" panel reads them for re-run and favourites.
    * In the viva you can show real evidence instead of screenshots.

FORMAT
    One JSON object per line (JSONL) -> easy to append, easy to read,
    impossible to corrupt the whole file by one bad write.
"""
import json
import os
import threading
import time
import uuid

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(HERE, "data", "logs")
DEFAULT_LOG_PATH = os.path.join(LOG_DIR, "requests.jsonl")
FAVORITES_PATH = os.path.join(LOG_DIR, "favorites.json")


class RequestLogger:
    def __init__(self, path=DEFAULT_LOG_PATH, enabled=True):
        self.path = path
        self.enabled = enabled
        self._lock = threading.Lock()
        if enabled:
            os.makedirs(os.path.dirname(path), exist_ok=True)

    # ----------------------------------------------------------------- write
    def log(self, entry):
        """Append one request record. `entry` is a plain dict."""
        if not self.enabled:
            return entry
        entry = dict(entry)
        entry.setdefault("id", uuid.uuid4().hex[:12])
        entry.setdefault("timestamp", time.strftime("%Y-%m-%d %H:%M:%S"))
        try:
            with self._lock:
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        except Exception:
            pass
        return entry

    # ------------------------------------------------------------------ read
    def all_entries(self):
        if not os.path.exists(self.path):
            return []
        entries = []
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entries.append(json.loads(line))
                    except Exception:
                        continue
        except Exception:
            return []
        return entries

    def recent(self, limit=25):
        """Newest first - what the history panel shows."""
        entries = self.all_entries()
        entries.reverse()
        return self._attach_favorites(entries[:limit])

    def get(self, entry_id):
        for entry in self.all_entries():
            if entry.get("id") == entry_id:
                return entry
        return None

    def stats(self):
        entries = self.all_entries()
        successes = sum(1 for e in entries if e.get("success"))
        latencies = [e.get("latency", {}).get("total_ms", 0) for e in entries
                     if e.get("success")]
        avg = round(sum(latencies) / len(latencies), 1) if latencies else 0
        return {
            "total_requests": len(entries),
            "successful": successes,
            "failed": len(entries) - successes,
            "avg_latency_ms": avg,
        }

    def clear(self):
        try:
            if os.path.exists(self.path):
                os.remove(self.path)
        except Exception:
            pass

    # -------------------------------------------------------------- favorites
    def _load_favorites(self):
        if not os.path.exists(FAVORITES_PATH):
            return []
        try:
            with open(FAVORITES_PATH, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return []

    def _save_favorites(self, ids):
        try:
            os.makedirs(os.path.dirname(FAVORITES_PATH), exist_ok=True)
            with open(FAVORITES_PATH, "w", encoding="utf-8") as fh:
                json.dump(ids, fh)
        except Exception:
            pass

    def _attach_favorites(self, entries):
        favs = set(self._load_favorites())
        for entry in entries:
            entry["favorite"] = entry.get("id") in favs
        return entries

    def toggle_favorite(self, entry_id):
        favs = self._load_favorites()
        if entry_id in favs:
            favs.remove(entry_id)
            state = False
        else:
            favs.append(entry_id)
            state = True
        self._save_favorites(favs)
        return state

    def favorites(self):
        favs = set(self._load_favorites())
        entries = [e for e in self.all_entries() if e.get("id") in favs]
        entries.reverse()
        return self._attach_favorites(entries)
