@echo off
echo ================================================
echo   Starting Text-to-SQL Generator
echo ================================================
echo.

if not exist "venv" (
    echo Virtual environment not found! Run setup.bat first.
    pause
    exit /b 1
)

call venv\Scripts\activate.bat

if not exist "store.db" (
    echo Database not found, creating now...
    python create_database.py
    echo.
)

echo Starting Flask server...
echo    The app will open automatically in your browser.
echo    If not, manually visit: http://127.0.0.1:5000
echo.
echo    Press Ctrl+C to stop the server.
echo ================================================
echo.

start http://127.0.0.1:5000
python app.py
