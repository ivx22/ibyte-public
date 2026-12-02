#!/bin/bash
# Start the dashboard server. Signing settings for WDA come from tools/ibyte.local.env
cd "$(dirname "$0")/.."
[ -f tools/ibyte.local.env ] && source tools/ibyte.local.env
exec .venv/bin/python -m server "$@"
