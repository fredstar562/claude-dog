#!/bin/bash
# Copy the dog's program onto the Pi.   ./send_to_dog.sh yourname@pidog.local
# (yourname is the username you chose in Raspberry Pi Imager. It asks for that user's password.)
set -e
cd "$(dirname "$0")"
TARGET="$1"
if [ -z "$TARGET" ]; then
  read -r -p "Pi username (the one you set in Raspberry Pi Imager): " U
  TARGET="$U@pidog.local"
fi
[ -f dog/token.txt ] || { echo "Run setup_mac.sh first."; exit 1; }
echo "Copying to $TARGET:claude-dog ..."
COPYFILE_DISABLE=1 tar -C dog -cf - . | ssh "$TARGET" 'mkdir -p ~/claude-dog && tar -C ~/claude-dog -xf - && chmod +x ~/claude-dog/*.sh'
echo "Done. On the dog (ssh $TARGET), start it with:   ~/claude-dog/start.sh"
