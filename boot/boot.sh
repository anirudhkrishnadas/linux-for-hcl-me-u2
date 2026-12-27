# Unofficial Linux for the HCL ME U2, start-up, started by init.rc: screen, SD card, then Alpine from
# /HCLLINUX/root.img, or the spare root.prev.img if that one does not work. Never mounts internal storage.
B=/bin/busybox
LOG=/tmp/boot.txt
$B mkdir -p /tmp /sd /alp
$B mount -t tmpfs tmpfs /tmp

# one line in the log, with the seconds since the start
say() { echo "[$($B cut -d' ' -f1 /proc/uptime)] $*" >> $LOG; }

# --- the screen
FB=/dev/graphics/fb0
n=0
while [ ! -c $FB ] && [ $n -lt 10 ]; do
  $B sleep 1
  n=$((n+1))
done

# show NAME: puts a ready-made picture on the screen (raw pixels, see pictures() in build.py)
show() {
  $B gunzip -c /img/$1.gz > $FB 2>>$LOG
  say "drew $1"
}

# fb0 is the layer we draw on, fb1 a second one that stays off
echo 0 > /sys/class/graphics/fb0/blank
echo 1 > /sys/class/graphics/fb1/blank
echo panel > /sys/class/display/mode
echo 0 0 800 480 0 0 18 18 > /sys/class/display/axis
echo 0 > /sys/class/backlight/aml-bl/bl_power
echo 190 > /sys/class/backlight/aml-bl/brightness
# a real format change is needed before the screen layer shows anything
$B fbset -fb $FB -g 800 480 800 960 16 -rgba 5/11,6/5,5/0,0/0 >>$LOG 2>&1
$B fbset -fb $FB -g 800 480 800 960 32 -rgba 8/16,8/8,8/0,8/24 >>$LOG 2>&1
echo 0,1 > /sys/class/graphics/fb0/pan
echo 0,0 > /sys/class/graphics/fb0/pan
show starting

# --- the SD card: the kernel has one of two names for it, and it may need some seconds to appear
ok=""
n=0
while [ -z "$ok" ] && [ $n -lt 20 ]; do
  for p in cardblksd1 mmcblk0p1; do
    [ -z "$ok" ] && [ -b /dev/block/$p ] || continue
    $B mount -t vfat -o noatime /dev/block/$p /sd 2>>$LOG && ok=$p
  done
  [ -z "$ok" ] && $B sleep 1
  n=$((n+1))
done
say "card: $ok"

# --- Alpine: rescue.sh picks the image that works and mounts it on $R
I=/sd/HCLLINUX
MAIN=$I/root.img
SPARE=$I/root.prev.img
STARTS=$I/starts
L=/dev/block/loop0
R=/alp
. /rescue.sh
if [ -n "$ok" ] && choose; then
  say "alpine mounted: $WHICH"
  [ $WHICH = spare ] && show spare
  $B mkdir -p /alp/sd /alp/run
  $B mount -o bind /dev/pts /alp/dev/pts
  $B mount -o bind /sd /alp/sd
  $B mount -t proc proc /alp/proc
  $B mount -t sysfs sysfs /alp/sys
  $B mount -t tmpfs tmpfs /alp/tmp
  $B mount -t tmpfs tmpfs /alp/run
  [ $WHICH = spare ] && echo $WHY > /alp/run/spare   # tells the interface that this is the spare system
  $B cp $LOG /alp/run/boot.txt
  exec $B chroot /alp /usr/bin/env -i /bin/sh /opt/hcl/start.sh
fi

# --- nothing worked: say so on the screen and leave the logs on the card
show problem
$B dmesg > /sd/HCLLINUX/problem_dmesg.txt
$B cp $LOG /sd/HCLLINUX/problem_boot.txt
$B sync
