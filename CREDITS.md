# Credits

This project stands on the work of many other people. Thank you.

## Code we took and changed

- **Android Open Source Project**: parts of `boot/init.rc` come from the [Android recovery start-up file](https://android.googlesource.com/platform/bootable/recovery/+/refs/tags/android-4.0.4_r1/etc/init.rc). Copyright (c) 2005-2008, The Android Open Source Project. Apache License 2.0, see [LICENSES/Apache-2.0.txt](LICENSES/Apache-2.0.txt). We removed services, added our own and changed the USB names.

All other code here was written for this project. It was compared with similar projects online, and no other copied code was found. No such check can be complete.

## Design

Some colour values in `interface/theme.py` are from Google's [Material Design 3](https://m3.material.io/). The icons are our own drawings.

## Software this project uses

None of it is included here. You get it yourself, under its own licence.

| Project | What we use it for | Licence |
|---|---|---|
| [Alpine Linux](https://alpinelinux.org/) | the system on the card | each package has its own |
| [Linux kernel](https://www.kernel.org/) | HCL's 2.6.34 kernel from your own tablet | GPL-2.0 |
| [BusyBox](https://busybox.net/) | start-up and small tools | GPL-2.0 |
| [musl](https://musl.libc.org/) | the C library in Alpine | MIT |
| [Python](https://www.python.org/) | the interface | PSF License |
| [Pillow](https://pillow.readthedocs.io/) | text and pictures | MIT-CMU |
| [FFmpeg](https://ffmpeg.org/legal.html) | sound and films | LGPL-2.1 or later, some parts GPL-2.0 or later |
| [FreeType](https://freetype.org/) | drawing letters | FreeType License or GPL-2.0 |
| [libraqm](https://github.com/HOST-Oman/libraqm) | joined letters in Indian scripts | MIT |
| [Inter](https://rsms.me/inter/) | main font | SIL Open Font License 1.1 |
| [Noto](https://notofonts.github.io/) | Malayalam, Hindi and Tamil fonts | SIL Open Font License 1.1 |
| [ALSA](https://www.alsa-project.org/) | sound output | library: LGPL-2.1 |
| [wpa_supplicant](https://w1.fi/wpa_supplicant/) | WiFi | BSD |
| [iptables](https://www.netfilter.org/) | firewall | GPL-2.0 |
| [e2fsprogs](https://e2fsprogs.sourceforge.net/) | making and repairing the system image | mostly GPL-2.0 |
| [7-Zip](https://www.7-zip.org/) | packing the kernel | mostly LGPL |

## Services and data

- Weather data by [Open-Meteo.com](https://open-meteo.com/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
- Place names from [GeoNames](https://www.geonames.org/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
- Messages through [ntfy](https://ntfy.sh/). Its software is under Apache-2.0 and GPL-2.0.

## Public formats and interfaces

These told us how things work. We did not copy their code.

- Interfaces of the Linux kernel and of Amlogic's drivers for it: screen, touch, clock chip, film decoder and 2D chip
- The display settings in `boot/boot.sh` and `interface/tv.py` (screen position and pixel format) are the same numbers as in the tablet's own `set_display_mode.sh`. They are hardware settings; the script itself is not included.
- The [U-Boot](https://docs.u-boot.org/) image format and the kernel's cpio archive format
- The [QR Code](https://www.qrcode.com/en/) standard. QR Code is a registered trademark of DENSO WAVE INCORPORATED in Japan and in other countries.

If we forgot someone, please open an issue and we will add it.
