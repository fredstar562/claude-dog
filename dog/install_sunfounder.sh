#!/bin/bash
# Installs SunFounder's own PiDog software on the Pi (their official steps, in order).
# Run it once on the dog:   bash ~/claude-dog/install_sunfounder.sh
set -e
cd ~
sudo apt update
sudo apt install -y git python3-pip python3-setuptools python3-smbus

[ -d robot-hat ] || git clone -b 2.5.x https://github.com/sunfounder/robot-hat.git --depth 1
(cd robot-hat && sudo python3 install.py)

[ -d vilib ] || git clone https://github.com/sunfounder/vilib.git
(cd vilib && sudo python3 install.py)

[ -d pidog ] || git clone https://github.com/sunfounder/pidog.git --depth 1
(cd pidog && sudo pip3 install . --break)

echo
echo "Almost done. One step is left and it asks questions, so run it yourself:"
echo "    cd ~/robot-hat && sudo bash i2samp.sh"
echo "Type y and Enter each time it asks (three times). The Pi restarts by itself."
echo "After that: calibrate the legs with   cd ~/pidog/examples && sudo python3 0_calibration.py"
