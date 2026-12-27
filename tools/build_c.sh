#!/bin/sh
# Runs inside Alpine: builds the drawing library and the cage, and makes sure that only root can change any program.
set -e
cd /opt/hcl3
gcc -O3 -ffast-math -mcpu=cortex-a9 -mfpu=neon -mfloat-abi=hard -shared -fPIC -o libgfx.new gfx.c -lm
mv libgfx.new libgfx.so
gcc -O2 -Wall -o jail.new jail.c
mv jail.new jail
rm -rf __pycache__
python3 -m compileall -q .
chown -R root:root /opt/hcl /opt/hcl3
chmod -R go-w,a+rX /opt/hcl /opt/hcl3
chmod 755 jail firewall.sh /opt/hcl/start.sh
echo "installed"
