# Text-to-SQL-Generator
A system that lets a user type a question in plain English, uses a locally-run Large Language Model (Ollama) to write the correct SQL query, validates it with a private safety layer, runs it read-only on a SQLite database, and returns a table, a chart and a written answer, with no internet, no API keys and no GPU.
