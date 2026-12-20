#!/bin/bash
# Check one part:  ./check.sh claude | speak | mic | camera | dog
cd "$(dirname "$0")" && exec venv/bin/python brain/selftest.py "$@"
