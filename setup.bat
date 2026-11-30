@echo off
echo ================================================
echo   Text-to-SQL Generator - SETUP SCRIPT
echo ================================================
echo.

echo [1/5] Checking Python...
python --version >nul 2>&1
if errorlevel 1 (
    echo Python not found! Please install Python from https://python.org
    echo    Make sure to check "Add Python to PATH" during installation.
    pause
    exit /b 1
)
echo Python found.
echo.

echo [2/5] Creating virtual environment...
if not exist "venv" (
    python -m venv venv
    echo Virtual environment created.
) else (
    echo Virtual environment already exists.
)
echo.

echo [3/5] Installing Python dependencies...
call venv\Scripts\activate.bat
pip install -r requirements.txt
echo Dependencies installed.
echo.

echo [4/5] Creating sample SQLite database...
python create_database.py
echo.

echo [5/5] Ollama Setup:
echo -----------------------------------------------
echo   To use Text-to-SQL you need Ollama installed:
echo.
echo   1. Download Ollama from: https://ollama.com/download/windows
echo   2. Install Ollama and run it
echo   3. Open a NEW Command Prompt and run:
echo        ollama pull llama3.2
echo -----------------------------------------------
echo.
echo Setup complete! Now run run.bat to start.
pause
