#!/usr/bin/env bash
# Start Jarvis on macOS / Linux
cd "$(dirname "$0")"
if [ -z "$ANTHROPIC_API_KEY" ]; then read -rsp "Paste your Anthropic API key: " ANTHROPIC_API_KEY; echo; export ANTHROPIC_API_KEY; fi
export JARVIS_THINKING_BUDGET="${JARVIS_THINKING_BUDGET:-2048}"
python3 server.py
