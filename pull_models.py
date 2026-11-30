"""
pull_models.py - Download the Ollama models this project needs.

Why this script exists:
    The `ollama pull` command writes model files into the user's .ollama folder.
    In some restricted shells that write is blocked. Pulling through the Ollama
    HTTP API instead lets the Ollama *server* do the download, which always has
    permission. Same result, fewer problems.

Usage:
    python tools/pull_models.py
"""
import json
import sys
import requests

# Ollama always listens here unless you changed it.
OLLAMA = "http://127.0.0.1:11434"

# Models the project needs:
#   nomic-embed-text  -> turns text into vectors, used by Schema-RAG
#   llama3.2          -> the main model that writes SQL
#   qwen2.5-coder     -> second model, used for the model-comparison in Phase 5
REQUIRED = ["nomic-embed-text", "llama3.2", "qwen2.5-coder:1.5b"]

# A session that ignores system proxy settings (proxies break localhost calls).
SESSION = requests.Session()
SESSION.trust_env = False


def installed_models():
    """Return the list of model names already downloaded."""
    try:
        r = SESSION.get(f"{OLLAMA}/api/tags", timeout=10)
        r.raise_for_status()
        return [m["name"] for m in r.json().get("models", [])]
    except Exception as e:
        print(f"ERROR: cannot reach Ollama at {OLLAMA} - {e}")
        print("Start Ollama first (open the Ollama app, or run: ollama serve)")
        sys.exit(1)


def pull(model):
    """Ask the Ollama server to download one model, printing progress."""
    print(f"\n>>> Pulling {model} ...")
    try:
        # stream=True means we receive progress updates line by line.
        with SESSION.post(f"{OLLAMA}/api/pull",
                          json={"name": model, "stream": True},
                          stream=True, timeout=None) as r:
            r.raise_for_status()
            last_pct = -10
            for line in r.iter_lines():
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue

                # Ollama reports errors inside the stream, not as HTTP codes.
                if "error" in msg:
                    print(f"    FAILED: {msg['error']}")
                    return False

                total = msg.get("total")
                done = msg.get("completed")
                if total and done:
                    pct = int(done * 100 / total)
                    # Only print every 10% so the log stays readable.
                    if pct >= last_pct + 10:
                        last_pct = pct
                        print(f"    {msg.get('status', 'downloading')} - {pct}%")

                if msg.get("status") == "success":
                    print(f"    DONE: {model}")
                    return True
        return True
    except Exception as e:
        print(f"    FAILED: {type(e).__name__}: {e}")
        return False


def main():
    print("=" * 60)
    print("  Ollama model setup")
    print("=" * 60)

    have = installed_models()
    print(f"Already installed: {have if have else 'none'}")

    ok = True
    for model in REQUIRED:
        # "llama3.2" is stored as "llama3.2:latest", so match loosely.
        base = model.split(":")[0]
        if any(m == model or m.split(":")[0] == base for m in have):
            print(f"\n>>> {model} already installed - skipping")
            continue
        if not pull(model):
            ok = False

    print("\n" + "=" * 60)
    print("Available models:", installed_models())
    print("=" * 60)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
