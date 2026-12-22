#!/usr/bin/env bash
# The one switch (R39): NON_AGENTIC in .env. Portable (no `sed -i`), and .env keeps its owner-only mode.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
grep -q '^NON_AGENTIC=' .env || echo "NON_AGENTIC=" >> .env
sed "s/^NON_AGENTIC=.*/NON_AGENTIC=$1/" .env > .env.tmp
cat .env.tmp > .env && rm -f .env.tmp
grep '^NON_AGENTIC=' .env
