#!/bin/sh
# Makes root.img, the Linux system for the SD card, on a Linux PC.
#   sudo sh tools/make_root.sh UPDATE_ZIP root.img
# UPDATE_ZIP is HCL's own update.zip. The WiFi driver is taken from it, so keep the finished image to yourself.
# Needs docker, unzip, e2fsprogs and ARM emulation:  apt install qemu-user-static binfmt-support
# NOT TESTED AS ONE RUN: the original image was put together by hand on the tablet, with the same packages.
set -e
[ $# = 2 ] || { echo "usage: sudo sh tools/make_root.sh UPDATE_ZIP root.img"; exit 1; }
ZIP=$(realpath "$1"); OUT=$(realpath "$2"); [ -e "$OUT" ] && { echo "$OUT exists already"; exit 1; }
cd "$(dirname "$0")/.."
T=$(mktemp -d); C="hclroot$$"
trap 'docker rm -f $C >/dev/null 2>&1; rm -rf "$T"' EXIT
docker run --name $C --platform linux/arm/v7 -v "$PWD:/src:ro" alpine:3.25 sh -ec '
  apk add --no-cache python3 py3-pillow ffmpeg alsa-utils wpa_supplicant iptables iptables-legacy ca-certificates \
    e2fsprogs libraqm musl-utils font-inter font-noto-malayalam font-noto-devanagari font-noto-tamil
  apk add --no-cache --virtual tools gcc musl-dev linux-headers
  mkdir -p /opt/hcl /opt/hcl3 /sd /mnt/new
  cp /src/interface/*.py /src/interface/*.c /src/interface/stations.json /src/interface/firewall.sh /opt/hcl3/
  cp /src/interface/start.sh /opt/hcl/
  sh /src/tools/build_c.sh
  apk del tools'
mkdir "$T/root"
docker export $C | tar -x -C "$T/root"
unzip -p "$ZIP" system/lib/8192cu.ko > "$T/root/opt/hcl/8192cu.ko"
: > "$T/root/etc/resolv.conf"
mke2fs -q -t ext3 -L HCLROOT -m 1 -d "$T/root" "$OUT" 512M
echo "written: $OUT"
