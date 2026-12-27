# Linux for the HCL ME U2 (unofficial)

The HCL ME U2 is an Indian Android tablet from 2012. It was discontinued long ago, and its Android 4.0 is too old for most apps. I wanted to see whether it could still be useful in 2026. Mine was dying: the internal storage is worn out, and more than once Android could not start and wiped itself. This project gives it a second life. It starts Alpine Linux from the SD card, with a touch interface made for this screen, and it is written so that it does not use the internal storage while it runs. On my tablet, the old Android starts again when I take the card out. I cannot promise that for yours.

![Home screen](pictures/home.png)

I tested it on one tablet, my own. The code here is a cleaned-up copy of what runs there: I removed some parts, tidied the rest and fixed small bugs. On 27 December 2026 I ran this copy on my tablet for about half an hour: the pages, WiFi, messages, deep sleep and a restart worked. Music and a film played too, but with the sound muted. **Not tested:** `tools/make_root.sh` as one run, a system update with this copy, and HDMI. If you have the same model, you can try to build it. If you have a different tablet, the code will not run as it is, but the method may still help you: see [Adapting it to another tablet](docs/OTHER-TABLETS.md).

> **At your own risk.** You can lose your data or make a tablet unusable. This is a hobby project with no warranty and no support promise. Please read the [disclaimer](DISCLAIMER.md) before you start.

## What works

- Music, films from the SD card, internet radio (you add your own stations), photos, notes, a shopping list, alarms and a timer
- Messages between the tablet and phones through [ntfy](https://ntfy.sh). Do not rely on them in an emergency.
- Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0), places by [GeoNames](https://www.geonames.org/)
- Films played by the tablet's own H.264 decoder. At 480p this takes about 10 % of the processor.
- Deep sleep. Locked on battery, the tablet suspends to RAM, wakes for alarms and looks for messages every 15 minutes.
- System updates that are tried on a copy first. If the new system does not start, the old one comes back.
- A spare system on the same card, used when the main one fails

HDMI output is written but has never been tried with a TV. Bluetooth is missing because the tablet has none, and the Mali 3D chip is not used, because I found no kernel driver for it.

| Music | Quick Settings |
|---|---|
| ![Music page](pictures/music.png) | ![Quick Settings](pictures/quick-settings.png) |

Weather in the pictures: [Open-Meteo.com](https://open-meteo.com/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Radio needs your own stations. Put them into `interface/stations.json`: a number from 88 to 108, a name, and the stream address from the station's own website.

## How it starts

1. The tablet's own U-Boot reads `uImage_recovery` from the first partition of the SD card.
2. That file holds HCL's original 2.6.34 kernel with a small file system of ours inside it.
3. `boot/boot.sh` turns on the screen and opens `HCLLINUX/root.img` on the card. If that image is broken, it takes the spare one.
4. Alpine starts `interface/start.sh`, which keeps the interface running.

The kernel is old and stays old. What made the project possible is that musl and Alpine 3.25 still run on it.

## Where to go next

| File | What is in it |
|---|---|
| [docs/INSTALL.md](docs/INSTALL.md) | Building the card for an HCL ME U2 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the code works, and how to add a page |
| [docs/HARDWARE.md](docs/HARDWARE.md) | What I found out about the hardware, and the traps |
| [docs/DEEP-SLEEP.md](docs/DEEP-SLEEP.md) | How suspend was made to work on this kernel |
| [docs/OTHER-TABLETS.md](docs/OTHER-TABLETS.md) | Using the same method on another tablet |
| [docs/KIDS-CARD.md](docs/KIDS-CARD.md) | A limited system on a card for children, and a Debian tablet with parental controls |
| [SECURITY.md](SECURITY.md) | What this system protects and what it cannot |

## Nothing personal is built in

There is no message address, WiFi password or account in this repository. Each tablet makes its own random ntfy address when you first open "Pair a phone" under Settings. Treat that address like a password: anyone who knows it can read your messages and make the tablet ring.

## Legal

- **Your tablet, your decision.** Use this only on a tablet you own. You do it at your own risk. It can cost you data, the warranty or the tablet itself, so back up first and read the [install guide](docs/INSTALL.md) to the end before you start.
- **No warranty.** Everything here, the code and the guides, is free and comes as is. As far as the law allows, the authors are not liable for any damage. The [disclaimer](DISCLAIMER.md) has the details.
- **Independent.** This is a private hobby project. It is not made, approved or supported by HCL or any other company or project named here. Names are used only to say what the project works with, and they belong to their owners.
- **What it does to the tablet.** It starts from the SD card, a way the tablet itself offers. The scripts here do not root the old Android, write to its internal storage or get around a lock or copy protection.
- **What is not in here.** There is no HCL firmware, kernel or driver, and no app, font, music or film. Your own start-up file and finished card do contain other people's software, so please do not share those. [THIRD-PARTY.md](THIRD-PARTY.md) explains why.

## Licence

Our own code and guides are under the [MIT licence](LICENSE), except where a file says otherwise. [CREDITS.md](CREDITS.md) lists the people and projects this work builds on.
