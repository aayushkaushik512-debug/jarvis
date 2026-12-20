#!/usr/bin/env bash
# Start Jarvis on macOS / Linux
cd "$(dirname "$0")"
if [ -z "$GEMINI_API_KEY" ]; then read -rsp "Paste your free Gemini API key: " GEMINI_API_KEY; echo; export GEMINI_API_KEY; fi
export JARVIS_THINKING_BUDGET="${JARVIS_THINKING_BUDGET:-2048}"
python3 server.py
