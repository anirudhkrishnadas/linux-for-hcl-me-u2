# How it works

This page is for people who want to read the code, add a page, or move the interface to another tablet.
Every file also has a longer description at its top.

## From the power button to the first picture

```
uImage_recovery      the start-up file on the SD card: HCL's kernel plus our small file system
  -> init.rc         Android's init reads it; starts ueventd, adbd and boot.sh
  -> boot.sh         switches the screen on and mounts the SD card
  -> rescue.sh       picks root.img, or the spare root.prev.img, and proves that Python runs from it
  -> start.sh        now inside Alpine: rights, firewall, WiFi; starts main.py again whenever it ends
  -> main.py         the interface
```

`rescue.sh` counts the starts and the interface deletes the counter after it has run well for 40 seconds. Three
starts that got nowhere bring up the spare system. `boot/build.py` makes `uImage_recovery` on a PC.

On the tablet the `interface` folder is `/opt/hcl3`. `start.sh` lies in `/opt/hcl`, next to the WiFi driver.

## The processes

| Process | What it does |
|---|---|
| `main.py` | Draws, reads touch and buttons, holds all services. If it crashes, `start.sh` starts it again. |
| `media.py` | Sound and film. `player.py` starts it and sends JSON lines; it answers in JSON lines. A slow page cannot disturb the sound. |
| `ffmpeg`, `ffprobe` | Decode sound, unpack films, read tags. They always run inside `jail`: a user without rights, without the SD card, `/sys` or real devices. A file from the card is handed over already open. |

## Files

| File in `interface/` | What is in it |
|---|---|
| `core.py` | Main loop, touch, timers, animation, status and navigation bar; `View`, `Overlay`, `Ctx`, `Keyboard` |
| `main.py` | `Tablet`: the app with all services; `launch()` is the list of apps |
| `theme.py` | Colours, sizes, icons, the names of the apps |
| `gfx.py`, `gfx.c` | Drawing: boxes, text, pictures. The C part does the pixels |
| `shape.py` | Joined letters for Malayalam, Hindi and Tamil |
| `chip.py` | The 2D chip, for smooth lists |
| `home.py` | Home page, all apps, Quick Settings, dim clock, message banner, question box |
| `recents.py` | Open apps |
| `music.py`, `video.py` | Music and radio; films |
| `small.py` | Photos, notes, list, messages |
| `clock.py` | Alarms, timer, stopwatch |
| `settings.py`, `pages.py` | Settings |
| `player.py`, `media.py` | Asking for sound, and making it |
| `hw.py` | Backlight, volume, battery, motion sensor, settings file |
| `nap.py` | Deep sleep |
| `battery.py` | Battery history |
| `wifi.py` | WiFi, through wpa_supplicant |
| `notify.py` | Family messages, through ntfy.sh |
| `qr.py` | QR code for pairing a phone |
| `tv.py` | Picture over HDMI (not tested with a TV yet) |
| `updates.py`, `spare.py`, `power.py` | System updates, repair, restart and power off |
| `card.py` | The only way to open a file from the card |
| `jail.c`, `firewall.sh` | The cage for helpers; no connections from outside |
| `start.sh` | Starts the interface and keeps it running |
| `stations.json` | Radio stations: number on the dial, name, address |

The message address is not in any file here. It is a random name made on the tablet itself, when "Pair a phone"
is opened for the first time, and kept in `/etc/hcl-topic`. Whoever knows it can read and send messages, so keep
it out of the code, out of bug reports and out of pictures.

## A new page

Make `interface/hello.py`:

```python
import theme as T
from core import *


class Hello(View):
    name = "hello"
    refresh = 1  # tick() is called every second; it draws the page again

    def __init__(self, app):
        super().__init__(app)
        self.n = 0

    def tap(self):
        self.n += 1
        self.app.inval()  # draw this page again

    def draw(self, c):
        c.text(24, 54, "Hello", 22, "s")
        c.text(W / 2, 160, clock12(), 60, "l", T.TEXT, "m")
        c.button((W / 2 - 90, 240, W / 2 + 90, 290), "he1", "Tapped %d times" % self.n, self.tap, style="main")
```

Then tell the others about it:

1. `main.py`: add `import hello` below the other imports, and `"hello": lambda: hello.Hello(self),` to the list in
   `launch()`.
2. `theme.py`: add `"hello": ("Hello", "home", ACCENT_BOX, ACCENT),` to `APPS` (name, icon, box and line colour).
3. `home.py`: add `"hello"` to the row of names in `Drawer.draw()`. The drawer has room for ten apps.

Small finished examples are in `small.py`; `List` is a good one with a scrolling list.

## Drawing

`draw(c)` always describes the whole page. `c` is a `Ctx`: it has the calls of `gfx.Surface` (`box`, `text`, `icon`,
`blit`) and ready-made parts (`button`, `press`, `slider`, `toggle`, `chip`). A clip box makes sure that only the
part that changed costs time.

Nothing is drawn right away. `app.inval(rect)` remembers what must be drawn, and the main loop does it once per
round. Rectangles are `(left, top, right, bottom)`. `W`, `H` and `PORT` change when the tablet is turned, so
read them inside `draw()`.

Pixels are 0xAARRGGBB. Where alpha is 0 the hardware video layer beneath shows through; that is how films appear
(`hole` in `core.View`).

## Touch

Every part registers its touch area while it is drawn (`Ctx.area`): a rectangle, an id and what to call. `App.touch`
finds the area under the finger and decides between tap, long press, slider, list and swipe. The id must stay the
same from one drawing to the next, because it says which button is lit up. A page may have `swipe(dx, dy, x, y)`.

## Timers and background jobs

* `app.after(seconds, f)` calls `f` once; `app.cancel()` takes it back.
* `app.anim(seconds, step, end)` calls `step(k)` with k from 0 to 1.
* `app.bg(f, done, fail)` runs `f` in a helper thread, then `done(result)` or `fail(error)` in the main thread. Use
  `net=True` when `f` waits for the internet.
* `app.post(f)` is the only call another thread may use. Pages, timers and drawing belong to the main thread.

The main loop sleeps in `select()` until there is a touch, a key, a post or a due timer.

## Moving it to another tablet

These places belong to this hardware (HCL ME U2: Amlogic, Android kernel 2.6.34, 800x480):

| What | Where |
|---|---|
| Screen size | `W, H` in `theme.py`; written as numbers in `core.py` (`off`, `touch`, `slide`), `chip.py` (`move`), `gfx.c` (`g_present`), `video.py` (`Videos.place`), `player.py` (`changed`), `tv.py`, `boot.sh`, `build.py` |
| Picture memory | `/dev/graphics/fb0` in `core.py` (32 bits, two screens high) and `boot.sh`; elsewhere often `/dev/fb0` |
| Touch and buttons | `App.devices` in `core.py`: names `ft5x...`, `adc_keypad`, `axp20-supplyer`, `key_input`. `App.events`: 16 bytes for each event, 24 on a 64-bit kernel. `App.run` expects touch codes 53, 54 and 330 in screen pixels |
| Key codes | `App.key` in `core.py`: 116 lock, 114 and 115 volume, 102 home, 158 back |
| 2D chip | `/dev/ge2d` in `chip.py`. Without it lists are drawn the usual way |
| Backlight, screen sleep | `Backlight` in `hw.py`: `/sys/class/backlight/*`, `/sys/power/state`, `wait_for_fb_sleep`, `wait_for_fb_wake`, `wake_lock` (Android kernels only) |
| Processor speed | `Pace` in `hw.py`: `scaling_max_freq`, 1000000 and 400000 |
| Volume | `Mixer` in `hw.py`: control numbers 1, 2, 9 and 11 of the sound chip |
| Headphones, battery | `/sys/class/switch/h2w`, `/sys/class/power_supply/battery`, `ac` and `usb` in `hw.py` |
| Motion sensor | `Tilt` in `hw.py`: name `mma7660`, `LIMIT` and `MAP` |
| Film | `Picture` in `media.py`: `/dev/amstream_mpts`, `/sys/class/tsync`, `/sys/class/video`; also `video.py` and `start.sh` |
| HDMI | `/sys/class/display`, `/sys/class/amhdmitx`, `/sys/class/switch/hdmi` in `tv.py`; also `nap.py` and `boot.sh` |
| Deep sleep | all of `nap.py`: `/dev/rtc0`, `/sys/class/rtc`, `/sys/class/aml_rtc`, system call 156 (ARM). It can be switched off with "Deep sleep when locked" in Settings |
| WiFi driver | `8192cu.ko` and `wlan0` in `wifi.py` and `start.sh` |
| Restart | `power.go`: system call 88 (ARM) |
| Loop devices, card | `/dev/block/loop0`, `loop1`, `cardblksd1`, `mmcblk0p1` in `rescue.sh`, `boot.sh`, `updates.py`, `spare.py` |
| Internet group 3003 | `jail.c`; only Android kernels need it |
| Start-up file | all of `boot/`; `build.py` knows one firmware version only |

Begin with the screen, touch and `hw.py`. With those three working you can already see and use most pages.
