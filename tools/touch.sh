#!/bin/sh
# Taps the screen from the PC and brings back pictures of it.
#   sh tools/touch.sh "tap 400 460;wait 1;shot home" home      -> tools/shots/home.png
# Look at every picture before you share it: the WiFi page shows your neighbours' network names.
cd "$(dirname "$0")"
ADB="${ADB:-adb}"
A() { MSYS_NO_PATHCONV=1 "$ADB" -s HCLU2 "$@"; }
STEPS="$1"; shift
mkdir -p shots
A push touch.py /alp/tmp/touch.py >/dev/null
A shell "/bin/busybox chroot /alp /usr/bin/env -i PATH=/usr/bin:/bin python3 /tmp/touch.py '$STEPS'"
for n in "$@"; do
  A pull "/alp/tmp/shots/$n.raw" "shots/$n.raw" >/dev/null
  python3 -c "import sys; from PIL import Image; n=sys.argv[1]; Image.frombytes('RGBA',(800,480),open(n+'.raw','rb').read(),'raw','BGRA').convert('RGB').save(n+'.png')" "shots/$n"
  rm "shots/$n.raw"
done
