#!/bin/bash
# Start the brain and connect to the real dog.
cd "$(dirname "$0")" && exec venv/bin/python brain/main.py "$@"
