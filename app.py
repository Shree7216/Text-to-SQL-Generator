import sqlite3
import os
import re
import time
from flask import Flask, render_template, request, jsonify
import requests
import json

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'store.db')
OLLAMA_URL = "http://127.0.0.1:11434"
OLLAMA_FALLBACK_URL = "http://localhost:11434"
MODEL_NAME = "llama3.2"

# Session that ignores system proxy settings (avoids localhost being routed to a proxy)
OLLAMA_SESSION = requests.Session()
OLLAMA_SESSION.trust_env = False


def _ollama_get(path, timeout=5):
    """GET from Ollama, trying 127.0.0.1 first then localhost."""
    last_error = None
    for base in (OLLAMA_URL, OLLAMA_FALLBACK_URL):
        try:
            return OLLAMA_SESSION.get(f"{base}{path}", timeout=timeout), None
        except Exception as e:
            last_error = e
    return None, last_error


def _ollama_post(path, payload, timeout=120):
    """POST to Ollama, trying 127.0.0.1 first then localhost."""
    last_error = None
    for base in (OLLAMA_URL, OLLAMA_FALLBACK_URL):
        try:
            return OLLAMA_SESSION.post(f"{base}{path}", json=payload, timeout=timeout), None
        except Exception as e:
            last_error = e
    return None, last_error

SCHEMA_INFO = """
DATABASE SCHEMA (SQLite):

1. TABLE categories:
   - category_id (INTEGER, PRIMARY KEY)
   - category_name (TEXT)
   - description (TEXT)

2. TABLE products:
   - product_id (INTEGER, PRIMARY KEY)
   - product_name (TEXT)
   - category_id (INTEGER, FOREIGN KEY -> categories.category_id)
   - price (REAL)
   - stock_quantity (INTEGER)

3. TABLE customers:
   - customer_id (INTEGER, PRIMARY KEY)
   - first_name (TEXT)
   - last_name (TEXT)
   - email (TEXT)
   - city (TEXT)
   - phone (TEXT)

4. TABLE employees:
   - employee_id (INTEGER, PRIMARY KEY)
   - first_name (TEXT)
   - last_name (TEXT)
   - job_title (TEXT)
   - salary (REAL)
   - hire_date (TEXT, format: YYYY-MM-DD)

5. TABLE orders:
   - order_id (INTEGER, PRIMARY KEY)
   - customer_id (INTEGER, FOREIGN KEY -> customers.customer_id)
   - employee_id (INTEGER, FOREIGN KEY -> employees.employee_id)
   - order_date (TEXT, format: YYYY-MM-DD)
   - total_amount (REAL)
   - status (TEXT: 'Completed' or 'Pending')

6. TABLE order_items:
   - item_id (INTEGER, PRIMARY KEY)
   - order_id (INTEGER, FOREIGN KEY -> orders.order_id)
   - product_id (INTEGER, FOREIGN KEY -> products.product_id)
   - quantity (INTEGER)
   - unit_price (REAL)

IMPORTANT RULES:
- Use SQLite syntax (no TOP, use LIMIT; use || for concatenation)
- Dates are stored as TEXT in YYYY-MM-DD format
- Use proper JOINs with ON clauses
- Always use table aliases for readability
- Only return the SQL query, no explanations, no markdown code blocks
"""

DESTRUCTIVE_PATTERNS = [
    r'\bDROP\b', r'\bDELETE\b', r'\bUPDATE\b', r'\bINSERT\b',
    r'\bALTER\b', r'\bCREATE\b', r'\bTRUNCATE\b', r'\bREPLACE\b',
    r'\bGRANT\b', r'\bREVOKE\b', r'\bEXEC\b', r'\bEXECUTE\b'
]

def check_ollama_available(retries=3):
    """Check whether Ollama is reachable.

    Retries a few times because Ollama can take several seconds to answer
    while it is still starting up or loading a model into memory.
    """
    for attempt in range(retries):
        response, error = _ollama_get("/api/tags", timeout=10)
        if response is not None and response.status_code == 200:
            models = response.json().get("models", [])
            model_names = [m.get("name", "") for m in models]
            return True, model_names
        if attempt < retries - 1:
            time.sleep(2)
    return False, []

def validate_sql(sql_query):
    errors = []
    if not sql_query or not sql_query.strip():
        errors.append("No SQL query generated.")
        return False, errors

    sql_upper = sql_query.upper()

    for pattern in DESTRUCTIVE_PATTERNS:
        if re.search(pattern, sql_upper):
            errors.append(f"BLOCKED: Query contains forbidden operation. Only SELECT queries are allowed.")
            return False, errors

    if not re.search(r'\bSELECT\b', sql_upper):
        errors.append("BLOCKED: Only SELECT queries are allowed. This is not a SELECT query.")
        return False, errors

    return True, errors

def generate_sql_with_ollama(question):
    available, model_list = check_ollama_available()
    if not available:
        return None, "Ollama is not running. Please start Ollama and try again."

    model_to_use = MODEL_NAME
    if MODEL_NAME not in str(model_list):
        for m in model_list:
            if 'llama' in m.lower():
                model_to_use = m.split(':')[0]
                break
        if not model_to_use and model_list:
            model_to_use = model_list[0].split(':')[0]

    prompt = f"""You are a Text-to-SQL generator expert. Convert the following natural language question into a valid SQLite SELECT query using only the provided schema.

{SCHEMA_INFO}

User Question: "{question}"

Respond with ONLY the SQL query, no other text, no explanations, no markdown, no code fences."""

    response, error = _ollama_post("/api/generate", {
        "model": model_to_use,
        "prompt": prompt,
        "stream": False,
        "temperature": 0.1,
        "top_p": 0.9
    }, timeout=300)

    if response is None:
        return None, f"Error calling Ollama: {error}"

    if response.status_code == 200:
        result = response.json()
        raw_sql = result.get("response", "").strip()
        raw_sql = re.sub(r'^```(?:sql)?\s*', '', raw_sql)
        raw_sql = re.sub(r'\s*```$', '', raw_sql)
        return raw_sql, None
    else:
        return None, f"Ollama API error: {response.status_code}"

def execute_sql(sql_query):
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(sql_query)
        rows = cursor.fetchall()
        columns = [d[0] for d in cursor.description] if cursor.description else []
        result = []
        for row in rows:
            result.append(dict(row))
        conn.close()
        return result, columns, None
    except Exception as e:
        return None, None, f"SQL Execution Error: {str(e)}"

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/schema')
def get_schema():
    return jsonify({"schema": SCHEMA_INFO.strip()})

@app.route('/api/ollama-status')
def ollama_status():
    available, models = check_ollama_available()
    return jsonify({
        "available": available,
        "models": models,
        "ollama_url": OLLAMA_URL
    })

@app.route('/api/ask', methods=['POST'])
def ask_question():
    data = request.json
    question = data.get('question', '').strip()

    if not question:
        return jsonify({"success": False, "error": "Please enter a question."})

    sql_query, gen_error = generate_sql_with_ollama(question)
    if gen_error:
        return jsonify({"success": False, "error": gen_error, "stage": "generation"})

    is_valid, val_errors = validate_sql(sql_query)
    if not is_valid:
        return jsonify({
            "success": False,
            "error": "; ".join(val_errors),
            "stage": "validation",
            "generated_sql": sql_query
        })

    result, columns, exec_error = execute_sql(sql_query)
    if exec_error:
        return jsonify({
            "success": False,
            "error": exec_error,
            "stage": "execution",
            "generated_sql": sql_query
        })

    return jsonify({
        "success": True,
        "question": question,
        "generated_sql": sql_query,
        "columns": columns,
        "rows": result,
        "row_count": len(result)
    })

@app.route('/api/example-questions')
def example_questions():
    examples = [
        "List all products with their category names and prices.",
        "Show me all customers from Mumbai.",
        "What is the total number of orders completed in 2024?",
        "Find the top 5 most expensive products.",
        "List all employees with their salaries, sorted highest to lowest.",
        "Show order details: order ID, customer name, product name, quantity, and total for each item.",
        "What is the total revenue generated from all completed orders?",
        "Which category has the most products? Show category name and product count.",
        "Find customers who have placed more than 1 order. Show their names and order count.",
        "Show me the name of the employee who handled order number 5."
    ]
    return jsonify({"examples": examples})

if __name__ == '__main__':
    db_exists = os.path.exists(DB_PATH)
    print("=" * 60)
    print("  Text-to-SQL Generator - Starting...")
    print("=" * 60)
    if db_exists:
        print(f"Database found: {DB_PATH}")
    else:
        print("Database not found. Run create_database.py first.")
    ollama_ok, models = check_ollama_available()
    if ollama_ok:
        print(f"Ollama is running. Models: {', '.join(models)}")
    else:
        print("Ollama not found at http://localhost:11434")
    print("\nOpen your browser and visit: http://127.0.0.1:5000")
    print("=" * 60)
    app.run(debug=True, host='127.0.0.1', port=5000)
