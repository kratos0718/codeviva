#!/bin/bash
# Ask every model the main questions. Restarts by itself after a rate limit.
cd "$(dirname "$0")/.." || exit 1
for model in gpt-5.6-sol gpt-5.6-luna gpt-5.6-terra; do
  for try in 1 2 3 4 5 6 7 8; do
    .venv/bin/python bench/ask.py main "$model" medium && break
    echo "waiting 15 minutes before try $((try + 1))"
    sleep 900
  done
done
