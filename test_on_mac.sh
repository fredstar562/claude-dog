#!/bin/bash
# Try the dog's brain with no dog: your Mac's camera, microphone and speakers stand in.
cd "$(dirname "$0")" && exec venv/bin/python brain/main.py --sim "$@"
