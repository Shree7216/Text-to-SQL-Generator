"""
rag/cache.py - Never compute the same answer twice. (Phase 3)

Two layers:
    * an in-memory dict (instant)
    * a JSON file on disk (survives a restart)

Because the model runs on the CPU, a cache hit turns a ~5 second answer into
a ~5 millisecond one. This is what makes the live demo feel snappy.
"""
import hashlib
import json
import os
import threading
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CACHE_PATH = os.path.join(HERE, "data", "cache.json")


class ResponseCache:
    def __init__(self, path=DEFAULT_CACHE_PATH, enabled=True, max_entries=800):
        self.path = path
        self.enabled = enabled
        self.max_entries = max_entries
        self._memory = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        if enabled:
            self._load()

    # ------------------------------------------------------------------ keys
    @staticmethod
    def make_key(question, model, use_rag=True, use_fewshot=True):
        """A stable key from everything that could change the answer."""
        raw = "|".join([
            question.strip().lower(),
            str(model or ""),
            f"rag={use_rag}",
            f"few={use_fewshot}",
        ])
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()

    # --------------------------------------------------------------- reading
    def get(self, key):
        if not self.enabled:
            return None
        with self._lock:
            entry = self._memory.get(key)
        if entry is not None and not self._is_expired(entry):
            self.hits += 1
            return entry["value"]
        self.misses += 1
        return None

    def set(self, key, value, ttl_seconds=None):
        if not self.enabled:
            return
        with self._lock:
            self._memory[key] = {
                "value": value,
                "created": time.time(),
                "ttl": ttl_seconds,
                "used": 0,
            }
            if len(self._memory) > self.max_entries:
                self._evict_locked()
        self._save()

    @staticmethod
    def _is_expired(entry):
        ttl = entry.get("ttl")
        return ttl is not None and (time.time() - entry["created"]) > ttl

    def _evict_locked(self):
        """Drop the oldest 20% of entries when we hit the cap."""
        ordered = sorted(self._memory.items(), key=lambda kv: kv[1]["created"])
        for key, _ in ordered[: max(1, len(ordered) // 5)]:
            self._memory.pop(key, None)

    # ----------------------------------------------------------------- stats
    def stats(self):
        total = self.hits + self.misses
        return {
            "enabled": self.enabled,
            "entries": len(self._memory),
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": round(self.hits / total, 3) if total else 0.0,
        }

    def clear(self):
        with self._lock:
            self._memory.clear()
        self._save()

    # ------------------------------------------------------------ disk store
    def _load(self):
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            now = time.time()
            self._memory = {
                k: v for k, v in data.items()
                if isinstance(v, dict) and not (
                    v.get("ttl") is not None and now - v.get("created", 0) > v["ttl"]
                )
            }
        except Exception:
            self._memory = {}

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with self._lock:
                snapshot = dict(self._memory)
            # Write to a temp file then rename, so a crash cannot corrupt it.
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(snapshot, fh)
            os.replace(tmp, self.path)
        except Exception:
            pass
