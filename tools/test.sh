#!/bin/bash
# Every unit test, no phone needed.
cd "$(dirname "$0")/.." && exec .venv/bin/python -m unittest discover -s runner -p 'test_*.py' "$@"
