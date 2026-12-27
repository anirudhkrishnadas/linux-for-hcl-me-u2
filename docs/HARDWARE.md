# Hardware notes for the HCL ME U2

All of this was found on one tablet. Yours may differ.

| Part | What it is | How we reach it |
|---|---|---|
| Processor | Amlogic AML8726-M3, one Cortex-A9 core | only 400 and 1000 MHz really exist; 400 MHz saved about 0.45 W |
| Memory | 923 MB free for Linux | |
| Screen | 800x480 | `/dev/graphics/fb0`, BGRA |
| Touch | ft5x06 | `/dev/input/event*`; find it by name, the number can change |
| WiFi | Realtek RTL8188-type chip on USB, 0bda:8176 | HCL's `8192cu.ko` from `update.zip`, wpa_supplicant with `-Dwext` |
| Film decoder | Amlogic amstream | `/dev/amstream_mpts`, fed with an MPEG transport stream |
| 2D chip | GE2D | `/dev/ge2d` |
| Tilt sensor | mma7660 | about 960 units for 1 g |
| Power chip | AXP20x | i2c bus 2, address 0x34 |
| Clock chip | built in | `/dev/rtc0`; see [DEEP-SLEEP.md](DEEP-SLEEP.md) |

## Traps

**The screen stays black although everything runs.** Turning on the light is not enough. The screen layer shows a picture only after a real change of format, so `boot.sh` switches to 16 bits and back to 32.

**Pixels need alpha 255.** With alpha 0 they are see-through and show the film layer below. That is a nuisance at first and useful later: a film is shown by cutting a hole into the interface.

**The light cannot be dimmed to off.** The chip ignores values below 20. Only the kernel's screen sleep turns it off.

**Sound crackles with small blocks.** Writing 2048 samples at a time fixed it. The chip also has no mmap, so one program plays at a time.

**`cat a b > c` and `tar -cf` write broken files.** This happens with a new BusyBox on the 2.6.34 kernel. Its `sendfile` call always writes to the start of the file, so each part lands on top of the one before. There is no error message. A `tar` backup made on the tablet looks fine until you need it. Send the output through a pipe instead, `tar -c folder | cat > backup.tar`, and check it with `tar -t`. The same fault broke the list of internet certificates, which is why `updates.py` puts that list together in Python.

**The packed kernel must not have an LZMA end marker.** Python's `lzma` adds one, so `build.py` uses 7-Zip.

**The internet needs group 3003.** Android's kernel gives network access only to certain groups. A helper that runs as an ordinary user must be in that one.

**The Lock button bounces.** One press on my worn button arrives as up to four, over 0.8 seconds. `core.py` counts only the first.

## Scrolling with the 2D chip

Drawing a full list took 29 ms a frame. Now the chip moves the old picture and the processor draws only the new strip. A frame takes 11 ms, and processor load while scrolling fell from 79 % to 41 %. The chip can only copy inside screen memory. Copies that overlap and move downwards come out wrong, so those go through the hidden second page.
