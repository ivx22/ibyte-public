#!/bin/bash
# Check or re-sign XCUITest's helper app (WebDriverAgent) on attached iPhones/iPads.
cd "$(dirname "$0")/.."
[ -f tools/ibyte.local.env ] && source tools/ibyte.local.env
exec .venv/bin/python -m runner.signing "$@"
