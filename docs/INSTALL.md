# Building the card for an HCL ME U2

Read the [disclaimer](../DISCLAIMER.md) first. If you do not agree with it, or are not sure about a step, please stop here. These steps are for the HCL ME U2 only. Do not use them on another tablet: they can stop it from starting. Even on the same model they can go wrong, so use a tablet you can afford to lose.

I put my own card together by hand, over many small steps. `boot/build.py` was checked against HCL's firmware and gives the start-up file my tablet uses. `tools/make_root.sh` has the same packages in one script, but **it has not been tested as one run**. If something is missing, please open an issue, but do not attach or link firmware files there.

## Two warnings before you start

- **Never put a file called `u-boot-aml-ucl.bin` on the card.** The start-up program would write it over itself. If that goes wrong, the tablet is dead.
- **Do not leave `factory_update_param.aml` on the card.** HCL's repair card contains this file, and with it the tablet may erase itself and install the old Android again.

## You need

- an HCL ME U2 with a working battery, and everything you care about copied off it
- an SD card of 2 GB or more
- HCL's own repair files for this model: `update.zip` and `uImage_recovery`. They contain software of HCL and other companies, so I do not share them or say where to download them. Use only files that you got lawfully for your own tablet.
- a PC with Python 3, Pillow and 7-Zip for the start-up file
- a Linux PC for the system image, with Docker, unzip, e2fsprogs and ARM emulation: `sudo apt install unzip e2fsprogs qemu-user-static binfmt-support`
- `adb` on the PC, if you want to change the interface later

## 1. The start-up file

> **Stop and read.** Never name the file `u-boot-aml-ucl.bin`. The tablet could overwrite its own start-up program and never start again. Use only the firmware of your own tablet.

```sh
python boot/build.py update.zip uImage_recovery my-start-file --font /path/to/a/font.ttf
```

The program looks for the file system at a fixed place in the kernel. When your firmware is a different version it stops and writes nothing.

## 2. The system

```sh
sudo sh tools/make_root.sh update.zip root.img
```

## 3. The card

Format the card as FAT32 with one partition. Then copy:

| From | To |
|---|---|
| `my-start-file` | `uImage_recovery` (no ending) |
| `root.img` | `HCLLINUX/root.img` |
| `root.img` again | `HCLLINUX/root.prev.img`, the spare system |
| your music, films, photos | `Music`, `Movies`, `Photos` |

## 4. The first start

1. Turn the tablet fully off and put the card in.
2. Hold Power and Volume Down until "upgrading" appears, then let go.
3. The home screen should appear within about ten seconds.
4. Join your WiFi under Settings. For messages, open "Pair a phone" under Settings, Messages. If WiFi stays off, look into `/alp/tmp/firewall.log` over USB: WiFi starts only when the firewall works.

The tablet starts Android again when you turn it on without the two buttons. My own tablet now tries the card first, because I changed a U-Boot setting. I do not recommend this and do not explain it here: it writes to the internal storage, and a mistake can stop the tablet from starting for good.

For the same reason, "Restart" on the tablet also needs the two buttons. If your tablet does start from the card by itself, make an empty file `/etc/hcl3-can-return` in Alpine, and the interface stops reminding you.

## If it does not start

A red screen means that the card or the system could not be opened. If the card could be opened, the reason is in `HCLLINUX/problem_boot.txt` on it. Otherwise it is in `/tmp/boot.txt` over USB. Over USB you also get a root shell, even when Alpine did not start:

```sh
adb -s HCLU2 shell
```

This also means that anyone with a USB cable has full access to the tablet and the card. Do not keep private things on it.

Read logs before you post them anywhere. `problem_dmesg.txt` may contain network names and hardware addresses.

The search path of that shell is short, so call the tools as `/bin/busybox ls` and so on. Alpine is under `/alp`.

## Changing the interface

The tablet needs a compiler once. With WiFi on:

```sh
adb -s HCLU2 shell "/bin/busybox chroot /alp /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin apk add gcc musl-dev linux-headers"
```

`sh tools/push.sh` copies the interface to the tablet, builds the two C files there and restarts it. `sh tools/touch.sh "tap 400 460;wait 1;shot home" home` taps the screen for you and brings back a picture.

## Keep your card to yourself

Your card and any copy of it hold the WiFi key, the message address, your notes and HCL's driver. Do not publish them or pass them on. The start-up file holds HCL's kernel and programs, so do not share that either. Share this source code instead.
