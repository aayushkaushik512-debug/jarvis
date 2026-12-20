@echo off
REM Double-click to start Jarvis on Windows.
if "%ANTHROPIC_API_KEY%"=="" set /p ANTHROPIC_API_KEY=Paste your Anthropic API key: 
if "%JARVIS_THINKING_BUDGET%"=="" set JARVIS_THINKING_BUDGET=2048
cd /d "%~dp0"
python server.py
pause
