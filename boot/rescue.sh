# Picks a system that works. boot.sh reads this file and calls choose().
# Needs: B busybox, MAIN and SPARE image files, STARTS counter file, L loop device, R mount place, say()
# The counter goes up at every start; the interface removes it once it runs well. So 3 = three starts in a row
# that got nowhere.
ENVI="/usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root"

# undo what use() did
close() {
  $B umount $R/dev 2>/dev/null
  $B umount $R 2>/dev/null
  $B losetup -d $L 2>/dev/null
}

# use IMAGE: opens it and proves that Python runs from it; closes it again if not
use() {
  [ -f "$1" ] || { say "missing $1"; return 1; }
  $B losetup $L "$1" 2>>$LOG || { say "cannot attach $1"; return 1; }
  if $B mount -t ext3 -o noatime,data=ordered,commit=5 $L $R 2>>$LOG; then
    if $B mount -o bind /dev $R/dev 2>>$LOG &&
       [ -s $R/opt/hcl/start.sh ] &&
       $B chroot $R $ENVI /usr/bin/python3 -c "import json,ctypes,socket" >>$LOG 2>&1; then
      say "works $1"
      return 0
    fi
  fi
  say "does not work $1"
  close
  return 1
}

# choose: sets WHICH to main or spare, and WHY for the spare one; fails when neither works
choose() {
  # read the counter; anything that is not one digit counts as 0
  c=0
  [ -f "$STARTS" ] && read c < "$STARTS" 2>/dev/null
  case "$c" in
    [0-9]) ;;
    *) c=0 ;;
  esac
  say "unfinished starts before this one: $c"
  if [ $c -lt 9 ]; then
    echo $((c+1)) > "$STARTS" 2>>$LOG
    $B sync
  fi
  if [ $c -ge 3 ] && use "$SPARE"; then WHICH=spare; WHY=starts; return 0; fi
  if use "$MAIN"; then WHICH=main; return 0; fi
  if use "$SPARE"; then WHICH=spare; WHY=damaged; return 0; fi
  return 1
}
