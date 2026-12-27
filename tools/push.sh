#!/bin/sh
# Copies the interface to the tablet over USB, builds the two C files there and restarts the interface.
#   sh tools/push.sh        (set ADB=/path/to/adb if adb is not in the PATH)
# Needs a compiler inside the tablet's Alpine:  apk add gcc musl-dev linux-headers
set -e
cd "$(dirname "$0")/../interface"
ADB="${ADB:-adb}"
A() { MSYS_NO_PATHCONV=1 "$ADB" -s HCLU2 "$@"; }
A shell '/bin/busybox mkdir -p /alp/opt/hcl3 /alp/opt/hcl'
for f in *.py *.c stations.json firewall.sh; do
  A push "$f" "/alp/opt/hcl3/$f" >/dev/null
done
A push start.sh /alp/opt/hcl/start.sh >/dev/null
A push ../tools/build_c.sh /alp/opt/hcl3/build_c.sh >/dev/null
OUT=$(A shell '/bin/busybox chroot /alp /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root sh /opt/hcl3/build_c.sh 2>&1')
echo "$OUT"
case "$OUT" in
  *installed*) ;;
  *) echo "Building failed, so the interface was not restarted."; exit 1 ;;
esac
# start.sh starts it again by itself
A shell '/bin/busybox chroot /alp /usr/bin/env -i PATH=/usr/bin:/bin pkill -f hcl3/main.py'
