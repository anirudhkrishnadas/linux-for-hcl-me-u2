#!/bin/sh
# Runs inside Alpine once the card is mounted (boot.sh starts it). Starts the interface and keeps it running.
# If it fails three times in a row it is tried only every half minute; the start-up file then picks the spare
# system at the next start.
export PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root
trap : HUP INT TERM

# --- who may read and change what
umask 022
chmod -R go-w /opt/hcl /opt/hcl3   # the helpers must not be able to change any program
chmod 755 /run /run/wpa_supplicant 2>/dev/null
chmod 644 /run/*.pid /run/boot.txt /etc/resolv.conf 2>/dev/null   # nothing there may be changed by a helper

# --- network: firewall first, then the WiFi driver, then join the saved network in the background
ip link set lo up
sh /opt/hcl3/firewall.sh >/tmp/firewall.log 2>&1
[ -d /sys/class/net/wlan0 ] || insmod /opt/hcl/8192cu.ko 2>/dev/null
pidof wpa_supplicant >/dev/null || (
  umask 077
  python3 /opt/hcl3/wifi.py up >/tmp/wifi.log 2>&1
) &

I=/sd/HCLLINUX              # folder on the card with the system images
n=0                         # how many times in a row the interface failed
W=/sys/power/wake_lock      # a name written in here keeps the tablet from deep sleep
echo hcl_linux >$W

while true; do
  # main.py makes this file after it has run well for 40 seconds
  rm -f /tmp/ui.ok
  # keep the end of the last log
  [ -f /tmp/home.log ] && tail -c 6000 /tmp/home.log >/tmp/home.old
  : >/tmp/home.log

  python3 /opt/hcl3/main.py >>/tmp/home.log 2>&1
  e=$?

  echo hcl_linux >$W   # no deep sleep while the interface is not there to handle it
  echo "$(date) interface ended with $e" >>/tmp/start.log

  # clean up what it left behind: media engine, ffmpeg, everything of the jail's user, the video clock
  pkill -9 -f hcl3/media.py
  killall -q -9 ffmpeg ffprobe
  echo 0 >/sys/class/tsync/enable

  if [ -f /tmp/ui.ok ]; then n=0; else n=$((n+1)); fi

  # a freshly installed system update that cannot run the interface is put back
  if [ $n -ge 3 ] && [ -f $I/trial ] && [ -f $I/root.prev.img ]; then
    rm $I/trial
    mv $I/root.img $I/root.bad.img &&
      mv $I/root.prev.img $I/root.img &&
      sync &&
      python3 -c "import sys;sys.path.insert(0,'/opt/hcl3');import power;power.close_card();power.go()"
  fi

  if [ $n -ge 3 ]; then sleep 30; else sleep 1; fi
done
