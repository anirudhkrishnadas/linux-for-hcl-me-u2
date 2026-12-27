"""Everything that touches the tablet's hardware, plus the settings file.

Backlight, screen sleep, processor speed, battery, volume, headphones, motion sensor. Most of it is
reading and writing small text files under /sys. Look here first when you move the interface to another
tablet.
"""

import subprocess
import os
import json
import ctypes
import threading
import time
import struct
import select
import glob
import fcntl
from card import card
from time import monotonic as mono
from ctypes import c_void_p as P, c_int as I, c_long as L, byref, c_char_p


def rd(p, d=""):
    """The text of a small file, or d when it cannot be read."""
    try:
        with open(p) as f:
            return f.read().strip()
    except (OSError, UnicodeDecodeError):
        return d


def wr(p, v):
    """Write a value to a small file; False when that fails."""
    try:
        with open(p, "w") as f:
            f.write(str(v))
            return True
    except OSError:
        return False


def save_json(p, v):
    """Write a file so that a power cut leaves either the old or the new one, never half of one."""
    with open(p + ".new", "w", encoding="utf-8") as f:
        json.dump(v, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(p + ".new", p)


_tls = None


def tls():
    """Reading all the certificates takes a while, so it is done once."""
    global _tls
    if _tls is None:
        import ssl

        _tls = ssl.create_default_context()
    return _tls


HERE = os.path.dirname(os.path.abspath(__file__))


def probe(tool, f, *a, t=30):
    """Run ffmpeg or ffprobe on a media file from the card, inside the jail, and return what it prints.

    The program gets the open file and nothing else. t: seconds before it is stopped.
    """
    with card(f) as i:
        p = subprocess.Popen(
            [HERE + "/jail", tool, "-v", "error", *a],
            stdin=i,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    k = threading.Timer(t, p.kill)
    k.daemon = True
    k.start()
    # never more than 8 MB, whatever the program sends
    try:
        return p.stdout.read(8 << 20)
    finally:
        k.cancel()
        p.stdout.close()
        p.kill()
        p.wait()


later = {}  # file name -> newest content that is waiting to be written
bell = threading.Event()
disk_lock = threading.Lock()


def save_later(p, v):
    """The card can be slow, so saving never happens on the screen's thread."""
    later[p] = json.loads(json.dumps(v))
    bell.set()


def flush():
    """Write everything that save_later() collected."""
    with disk_lock:
        while later:
            p, v = later.popitem()
            try:
                save_json(p, v)
            except (OSError, ValueError, TypeError) as e:
                print("save", type(e).__name__, flush=True)


def saver():
    """Thread: writes the collected files."""
    while True:
        bell.wait()
        bell.clear()
        flush()


threading.Thread(target=saver, daemon=True).start()


def load_json(p, d):
    """Read a file; d when it is missing, damaged or of another type."""
    try:
        with open(p, encoding="utf-8") as f:
            v = json.load(f)
            return v if type(v) is type(d) else d
    except (OSError, ValueError):
        return d


class Settings:
    """The settings, used like a dict. Written at most once every few seconds, to spare the card."""

    F = "/etc/hcl3-settings.json"
    BASE = {
        "bright": 70,
        "volume": 60,
        "timeout": 120,
        "ambient": True,
        "rotate": False,
        "fill": False,
        "output": "auto",
        "shuffle": False,
        "repeat": 0,
        "station": 89.0,
        "immersive": False,
        "place": ["New Delhi", 28.6, 77.2],
        "fahrenheit": False,
        "placetime": False,
        "tzoff": 19800,
        "h24": False,
        "quiet": False,
        "dimcharge": True,
        "ringok": True,
        "deep": True,
        "check": 15,
        "tabname": "Home tablet",
    }

    def __init__(self):
        self.v = {**self.BASE, **load_json(self.F, {})}
        self.t = 0

    def __getitem__(self, k):
        return self.v[k]

    def __setitem__(self, k, v):
        if self.v.get(k) != v:
            self.v[k] = v
            self.t = self.t or mono() + 3

    def reset(self):
        """Back to normal, but keep the weather place and the name of the tablet."""
        keep = {k: self.v[k] for k in ("place", "tabname")}
        self.v = {**self.BASE, **keep}
        self.save()

    def flush(self, force=False):
        """Save if a change has waited long enough; force: at once."""
        if self.t and (force or mono() > self.t):
            self.t = 0
            self.save()

    def save(self):
        save_later(self.F, self.v)


class Pace:
    """Processor speed: 1000 MHz while the tablet is used, 400 MHz (the lowest it really has) otherwise.

    Measured: 0.4 to 0.5 W less.
    """

    F = "/sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq"

    def __init__(self):
        self.fast = None
        self.set(True)

    def set(self, fast):
        if fast != self.fast:
            self.fast = fast
            wr(self.F, 1000000 if fast else 400000)


class Backlight:
    """Brightness and the screen's sleep.

    ready   False from the moment the screen goes dark until the kernel says it is back
    turn    counts the sleeps, so a late answer of an old one is ignored
    soft    software dimmer (255 = none), only for a tablet without a brightness file
    """

    MIN = 5  # percent; the screen can never be dragged to black

    def __init__(self):
        d = next(
            (p for p in glob.glob("/sys/class/backlight/*") if os.access(p + "/brightness", os.W_OK)), None
        )
        self.d = d
        self.max = int(rd(d + "/max_brightness", "255")) if d else 255
        self.soft = 255
        self.raw = None
        self.asleep = None

    def set(self, pct):
        """5 to 100 percent."""
        pct = max(self.MIN, min(100, pct))
        lo = max(26, self.max * 0.1)
        if self.d:
            self.write(round(lo + (self.max - lo) * (pct - self.MIN) / (100 - self.MIN)))
            self.soft = 255
        else:
            self.soft = round(70 + 185 * (pct - self.MIN) / (100 - self.MIN))

    def write(self, raw):
        """The light ignores everything below 20 and stays as it was, so it can only be switched off by the
        screen's sleep.
        """
        self.goal = max(20, raw)
        if self.ready and self.goal != self.raw:
            self.raw = self.goal
            wr(self.d + "/brightness", self.goal)

    ready = True
    asleep = False
    goal = 128
    turn = 0

    def back(self, k, done=None):
        """The screen is there again after sleep number k."""
        if k == self.turn and not self.ready and not self.asleep:
            self.ready = True
            self.raw = None
            self.write(self.goal)
            if done:
                done()

    def power(self, on, done=lambda: None):
        """Android's screen sleep: screen, light, touch and camera go off.

        The wake lock keeps everything else running.
        """
        if on:
            if self.asleep is not False:
                self.asleep = False
                wr("/sys/power/state", "on")
        elif not self.asleep:
            self.write(20)
            self.asleep = True
            self.ready = False
            self.raw = None
            self.turn += 1
            wr("/sys/power/wake_lock", "hcl_linux")

            def f(k=self.turn):
                # the first reading says "not drawing any more", the second waits until the screen is back
                rd("/sys/power/wait_for_fb_sleep")
                rd("/sys/power/wait_for_fb_wake")
                self.back(k, done)

            wr("/sys/power/state", "mem")
            threading.Thread(target=f, daemon=True).start()


_a = ctypes.CDLL("libasound.so.2")
_a.snd_ctl_open.argtypes = [P, c_char_p, I]
for n in ("set_numid",):
    getattr(_a, "snd_ctl_elem_value_" + n).argtypes = [P, ctypes.c_uint]
_a.snd_ctl_elem_value_malloc.argtypes = [P]
_a.snd_ctl_elem_value_set_interface.argtypes = [P, I]
_a.snd_ctl_elem_value_set_integer.argtypes = [P, ctypes.c_uint, L]
_a.snd_ctl_elem_value_set_enumerated.argtypes = [P, ctypes.c_uint, ctypes.c_uint]
_a.snd_ctl_elem_write.argtypes = [P, P]


class Mixer:
    """Volume and output of the sound chip, through the ALSA library.

    Control numbers of this chip: 1 digital volume 0-84 (1.5 dB each), 2 amplifier (40 = 0 dB, 46 = +6 dB),
    11 speaker switch, 9 headphone switch. Another tablet has other numbers (`amixer contents`).
    """

    def __init__(self):
        self.h = P()
        self.ok = _a.snd_ctl_open(byref(self.h), b"hw:0", 0) == 0
        self.pct = 0
        self.mute = False
        self.loud = False
        self.lock = threading.Lock()

    def put(self, n, *v, enum=False):
        """Set control number n to the values v."""
        if not self.ok:
            return
        with self.lock:
            e = P()
            _a.snd_ctl_elem_value_malloc(byref(e))
            _a.snd_ctl_elem_value_set_interface(e, 2)  # 2 = mixer controls
            _a.snd_ctl_elem_value_set_numid(e, n)
            for i, x in enumerate(v):
                (_a.snd_ctl_elem_value_set_enumerated if enum else _a.snd_ctl_elem_value_set_integer)(e, i, x)
            _a.snd_ctl_elem_write(self.h, e)
            _a.snd_ctl_elem_value_free(e)

    def apply(self):
        """Up to 85 percent only the digital volume moves; above that the amplifier helps."""
        p = 0 if self.mute else self.pct
        d = 0 if p <= 0 else 54 + round(min(p, 85) / 85 * 30)
        a = 40 if p <= 85 else 40 + round((p - 85) / 15 * (3 if self.loud else 6))
        self.put(1, d, d)
        self.put(2, a, a)

    def set(self, pct):
        self.pct = max(0, min(100, round(pct)))
        self.mute = False
        self.apply()

    def output(self, phones):
        """True: headphones, False: speaker."""
        self.put(11, 0 if phones else 1, enum=True)
        self.put(9, 1 if phones else 0, enum=True)


def phones():
    """True when headphones are plugged in."""
    return rd("/sys/class/switch/h2w/state", "0") not in ("0", "")


BAT = "/sys/class/power_supply/battery/"


def battery():
    """(percent, is it on the charger)."""
    try:
        p = int(rd(BAT + "capacity", "0"))
    except ValueError:
        p = 0
    st = rd(BAT + "status")
    return (
        max(0, min(100, p)),
        st in ("Charging", "Full")
        or rd("/sys/class/power_supply/ac/online") == "1"
        or rd("/sys/class/power_supply/usb/online") == "1",
    )


def memory():
    """(total, in use) in MB."""
    m = {l.split(":")[0]: int(l.split()[1]) for l in rd("/proc/meminfo").splitlines() if ":" in l}
    free = m["MemFree"] + m["Buffers"] + m["Cached"] - m.get("Shmem", 0)
    return m["MemTotal"] // 1024, (m["MemTotal"] - free) // 1024


def disk(p):
    """(total, in use) in MB."""
    s = os.statvfs(p)
    return s.f_blocks * s.f_frsize / 1e6, (s.f_blocks - s.f_bfree) * s.f_frsize / 1e6


def signal():
    """WiFi strength from 1 to 3."""
    for l in rd("/proc/net/wireless").splitlines():
        if "wlan0" in l:
            try:
                q = float(l.split()[2].rstrip("."))
                if q >= 60:
                    return 3
                return 2 if q >= 35 else 1
            except ValueError:
                pass
    return 3


class Tilt(threading.Thread):
    """Motion sensor: calls cb with which way up the tablet is held (0..3).

    It only reads while auto-rotate is on.
    """

    LIMIT = 480

    def __init__(self, cb):
        super().__init__(daemon=True)
        self.cb = cb
        self.on = threading.Event()
        self.y = self.x = None
        self.start()

    def run(self):
        f = None
        while f is None:
            for q in glob.glob("/sys/class/input/event*"):
                if rd(q + "/device/name") == "mma7660":
                    f = os.open("/dev/input/" + os.path.basename(q), os.O_RDONLY | os.O_NONBLOCK)
            if f is None:
                time.sleep(5)
        last = None
        was = None
        n = 0
        while True:
            if not self.on.is_set():
                last = None
                self.on.wait()
            # only when clearly tilted, and steady for half a second
            time.sleep(0.3)
            x, y, z = (self.axis(f, a) for a in (0, 1, 2))
            now = self.way(x, y)
            n = n + 1 if now is not None and now == was else 0
            was = now
            if n >= 2 and now != last:
                last = now
                print("tilt", now, "x", x, "y", y, "z", z, flush=True)
                self.cb(now)

    @staticmethod
    def axis(f, a):
        """One axis of the sensor; about 900 is one full g. 0x80184540 is EVIOCGABS(axis), read its
        value now.
        """
        b = bytearray(24)
        fcntl.ioctl(f, 0x80184540 + a, b)
        return struct.unpack_from("<i", b)[0]

    def way(self, x, y):
        """Which way up: 0..3, or None when it lies flat or halfway between two sides."""
        # lying flat, or halfway between two sides
        if max(abs(x), abs(y)) < self.LIMIT or abs(abs(x) - abs(y)) < 220:
            return None
        return self.MAP[(0 if abs(x) > abs(y) else 1, x > 0 if abs(x) > abs(y) else y > 0)]

    # (which axis: 0 is x, is it positive) -> quarter turns; checked by eye on the tablet
    MAP = {(0, True): 0, (0, False): 2, (1, False): 1, (1, True): 3}
