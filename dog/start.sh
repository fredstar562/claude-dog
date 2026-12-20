#!/bin/bash
# Start the dog's body program. Leave it running; start the brain on your computer with ./run.sh
cd "$(dirname "$0")" && exec sudo python3 dog_body.py "$@"
