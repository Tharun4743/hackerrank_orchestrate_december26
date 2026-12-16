@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

python -c "import google.genai, pydantic" >nul 2>&1
if errorlevel 1 (
    echo Installing required Python packages...
    pip install google-genai pydantic
    if errorlevel 1 (
        echo Failed to install dependencies.
        exit /b 1
    )
)

echo Running HackerRank Orchestrate Campaign Agent...
python code\main.py %*