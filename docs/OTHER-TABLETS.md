# Adapting it to another tablet

I did this on one HCL ME U2. The files here will not run on another model, but the order of work carries over. Expect it to take many evenings, and use a tablet you can afford to lose.

## First, choose the easy way if you have one

| Your tablet | Try this first |
|---|---|
| Windows tablet with an Intel or AMD chip | Ordinary Debian or Fedora from a USB stick. You need nothing from this project. |
| Microsoft Surface | Debian with the [linux-surface](https://github.com/linux-surface/linux-surface) notes for your model |
| PineTab, PineTab2 | [Mobian](https://wiki.debian.org/Mobian/Devices), which is Debian for mobile devices |
| Android tablet with a known chip | Look for it on the [Nura wiki](https://wiki.nura.eco/) (formerly postmarketOS) |
| Old Android tablet nobody supports | The method below |

## Can it start from a card at all?

This decides everything. Most Android tablets do not start from an SD card, and many accept only software signed by the maker. Mine does, because its recovery start reads a file from the card without checking a signature.

Look for signs of this:

- the maker offers a "repair card" or an update from the SD card
- a button combination starts an update without Android running
- the chip is from Amlogic, Allwinner or Rockchip, where starting from a card is more common

If the start-up program is locked, stop here. Do not use rooting tools from unknown websites. They are a common way to catch malware, and they do not solve this problem.

## The order that worked for me

1. **Back up first.** Copy the maker's firmware and your data to a PC. Find out how to get the original system back before you change anything.
2. **Read before you write.** Unpack the firmware and find out where the kernel is, how it is packed and what the start-up program does with the card. On my tablet, one particular file name on the card would have overwritten the start-up program. You want to know that early. Do this only with your own device and firmware, because the rules on examining software differ by country.
3. **Keep the maker's kernel.** It already has the drivers for your screen, touch and WiFi. Exchange only the small file system inside it.
4. **Make the first test tiny.** Mine wrote the kernel messages to the card and did nothing else. The screen stayed black, but the log showed that touch, card and memory worked.
5. **Get a shell over USB.** The maker's `adbd` from the recovery image can do that. From then on you can try things without moving the card back and forth.
6. **Then the screen, then WiFi, then sound.** One at a time, and write down what you find.
7. **Choose a system that fits the kernel.** Debian since version 9 asks for kernel 3.2 or newer on ARM. Alpine 3.25 ran on my 2.6.34.
8. **Add a way back.** Count the failed starts and switch to a spare system after three.
9. **Never write to the internal storage** unless you have a reason and a backup.

## What to change in this code

| Look for | In |
|---|---|
| `/dev/graphics/fb0`, 800x480, the format switch | `boot/boot.sh`, `interface/core.py`, `gfx.c`, `theme.py` |
| touch, button and sensor names, key codes | `interface/core.py`, `interface/hw.py` |
| the place of the file system in the kernel | `boot/build.py` |
| the WiFi driver and `-Dwext` | `interface/wifi.py`, `interface/start.sh` |
| film decoder and film layer | `interface/media.py`, `interface/video.py` |
| 2D chip (leave it out at first; everything works without it) | `interface/chip.py` |
| sleep and the clock chip | `interface/nap.py` |

Turn deep sleep off until the rest works. A tablet that does not wake up is hard to debug.

If you get another model running, I would like to hear about it. Please open an issue with the model, the chip and what you had to change.
