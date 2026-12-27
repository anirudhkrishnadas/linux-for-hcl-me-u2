"""Settings: WiFi, sound, screen, updates, system.

A slim list of sections on the left, the section on the right (upright: sections on top). p_NAME draws
the section NAME; some of them are in pages.py.
"""

import os
import time
import subprocess
import theme as T
import gfx
import hw
import wifi
import power
import updates
from core import *
from home import Sheet, Ask
from pages import Pages
import tv

# of this interface. 1.1 start-up rescue; 1.2 lock turns the screen off, open apps, clock, battery page,
# pairing, weather place; 1.3 lists moved by the 2D chip; 1.3.1 deep sleep
VERSION = "1.3.1"


class Settings(Pages, View):
    name = "settings"
    TABS = [
        ("wifi", "WiFi", "wifi"),
        ("sound", "Sound", "vol"),
        ("screen", "Display", "sun"),
        ("battery", "Battery", "battery"),
        ("family", "Messages", "chat"),
        ("weather", "Weather", "cloud"),
        ("update", "Updates", "restart"),
        ("system", "System", "info"),
    ]

    def __init__(self, app, tab="wifi"):
        super().__init__(app)
        self.tab = tab
        self.nets = None
        self.busy = False
        self.msg = ""
        self.join = None
        self.sc = Scroll()
        self.info = {}
        self.up = app.updater
        self.box = False

    @property
    def refresh(self):
        """Seconds between two looks; depends on the section."""
        if self.tab in ("system", "sound", "family", "screen"):
            return 3
        if self.tab == "battery":
            return 30
        return 1 if self.tab == "update" and self.up.busy else 0

    def show(self):
        self.pick(self.tab)

    def media(self):
        self.app.inval()  # also when the music stops, so that its bar goes away

    def pick(self, t):
        """Show another section."""
        self.tab = t
        self.sc.y = 0
        self.app.next_refresh = 0
        if t == "wifi" and self.nets is None and not self.busy:
            self.look()
        if t == "system":
            self.stats()
        self.app.inval()

    def tick(self):
        if self.tab in ("family", "screen"):  # redraw only when something changed
            v = (self.app.notify.online, self.tab == "screen" and tv.found())
            if v != getattr(self, "was", None):
                self.was = v
                self.app.inval()
        elif self.tab == "system":
            self.stats()
        else:
            self.app.inval()

    def stats(self):
        """Collect memory, card and version in a helper thread."""

        def f():
            return {
                "ram": hw.memory(),
                "sd": hw.disk("/sd"),
                "sys": hw.disk("/"),
                "alpine": hw.rd("/etc/alpine-release"),
                "up": float(hw.rd("/proc/uptime", "0").split()[0]),
            }

        self.app.bg(f, lambda r: (setattr(self, "info", r), self.app.inval()))

    def look(self):
        """Scan for networks."""
        if self.busy or self.app.wifi_off:
            return
        self.busy = True
        self.app.inval()

        def ok(r):
            self.busy = False
            self.nets = r or []
            self.msg = "" if r is not None else "WiFi did not start"
            self.app.inval()

        self.app.bg(wifi.scan, ok, lambda e: ok(None))

    def tapped(self, n):
        """A network was tapped."""
        nm = n[0].decode("utf-8", "replace")
        if self.app.net[2] and n[0] == self.app.net[1]:
            self.app.sheet(
                Ask(
                    "Forget this network?",
                    "The tablet will need the password again to use %s." % nm,
                    "Forget",
                    self.forget,
                    True,
                )
            )
            return
        if n[2] == "psk":
            self.app.open(
                Keyboard(
                    self.app,
                    nm,
                    "",
                    lambda p: self.connect(n[0], p),
                    "Password",
                    "Connect",
                    hide=False,
                    maxlen=63,
                    private=True,
                )
            )
        elif n[2] == "open":
            self.app.sheet(
                Ask(
                    "Open network",
                    "%s has no password, so others nearby could see what the tablet sends." % nm,
                    "Connect",
                    lambda: self.connect(n[0], None),
                )
            )
        else:
            self.app.say("This type of network is not supported")

    def connect(self, ssid, pw):
        if pw is not None and len(pw) < 8:
            self.app.say("The password needs at least 8 characters")
            return
        self.join = ssid
        self.msg = "Connecting…"
        self.app.inval()

        def ok(m):
            self.join = None
            self.msg = m or ""
            self.app.say(m or "Connected")
            self.app.poll_net()

        self.app.bg(lambda: wifi.connect(ssid, pw), ok, lambda e: ok("Could not connect. Please try again"))

    def forget(self):
        def f():
            wifi.ctrl("REMOVE_NETWORK all")
            wifi.ctrl("SAVE_CONFIG")

        self.app.bg(f, lambda r: (self.app.poll_net(), self.app.say("Network forgotten")))

    def draw(self, c):
        a = self.app
        b = a.bottom
        c.text(24, 54, "Settings", 22, "s")
        if PORT:
            w = (W - 40) / 4
            for i, (k, L, ic) in enumerate(self.TABS):
                x = 20 + i % 4 * w
                z = i // 4 * 62
                on = self.tab == k
                c.press(
                    (x + 2, 78 + z, x + w - 2, 138 + z),
                    "s" + k,
                    lambda k=k: self.pick(k),
                    T.ACCENT_BOX if on else 0,
                    20,
                    pad=2,
                )
                c.icon(x + w / 2, 98 + z, ic, 22, T.ACCENT if on else T.TEXT2)
                c.text(x + w / 2, 122 + z, L, 12, "m", T.TEXT if on else T.TEXT2, "m")
                if k == "update" and self.up.count:
                    c.dot(x + w - 24, 90 + z, 5, T.WARN)
            c.lower(176)
            getattr(self, "p_" + self.tab)(c, 20, W - 20, b - 176)
            c.lower(0)
            return
        for i, (k, L, ic) in enumerate(self.TABS):
            q = min(48, (b - 82) / len(self.TABS))
            y = 78 + i * q
            h = (q - 4) / 2
            on = self.tab == k
            c.press(
                (14, y, 196, y + q - 4),
                "s" + k,
                lambda k=k: self.pick(k),
                T.ACCENT_BOX if on else 0,
                h,
                pad=2,
            )
            c.icon(40, y + h, ic, 22, T.ACCENT if on else T.TEXT2)
            c.text(64, y + h, L, 15, "m", T.TEXT if on else T.TEXT2)
            if k == "update" and self.up.count:
                c.dot(172, y + h, 5, T.WARN)
        getattr(self, "p_" + self.tab)(c, 212, W - 20, b)

    # --- pieces
    def head(self, c, x, y, t):
        c.text(x + 6, y, t, 13, "s", T.ACCENT)

    def row(self, c, x, y, x1, title, sub="", h=58, id=None, tap=None, room=80):
        """A card with a title and a small text; with tap it is a button."""
        if tap:
            c.press((x, y, x1, y + h), id, tap, T.CARD)
        else:
            c.card((x, y, x1, y + h))
        c.text(x + 20, y + h / 2 - (10 if sub else 0), title, 15, "m", w=x1 - x - 150)
        if sub:
            c.text(x + 20, y + h / 2 + 11, sub, 13, "r", T.TEXT2, w=x1 - x - 32 - room)

    def p_wifi(self, c, x, x1, b):
        a = self.app
        on = not a.wifi_off
        st, ssid, ip = a.net
        nm = ssid.decode("utf-8", "replace")
        self.row(
            c,
            x,
            40,
            x1,
            "WiFi",
            ("Connected to " + nm if ip else self.msg or ("Not connected" if on else "Off")),
        )
        c.toggle(x1 - 20, 69, "wt", on, a.toggle_wifi)
        self.head(c, x, 118, "Networks nearby")
        c.button((x1 - 104, 102, x1, 134), "wr", "Scan", "" or self.look, style="plain", size=14)
        if not on:
            c.empty("nowifi", "WiFi is off", "Radio, weather and family messages need WiFi.", y=270)
            return
        if self.nets is None or (self.busy and not self.nets):
            c.text((x + x1) / 2, 250, "Looking for networks…", 15, "r", T.TEXT2, "m")
            return
        v = (x, 140, x1, b - 6)
        c.within(v)
        c.scroll(v, self.sc, len(self.nets) * 56 + 4)
        for i, n in enumerate(self.nets):
            y = 140 + i * 56 - self.sc.y
            if y > b or y < 80:
                continue
            cur = ip and n[0] == ssid
            c.press(
                (x, y, x1, y + 52),
                "n%d" % i,
                lambda n=n: self.tapped(n),
                T.ACCENT_BOX if cur else T.CARD,
                16,
                pad=0,
            )
            c.icon(
                x + 30,
                y + 26,
                "wifi" if n[1] > -60 else "wifi2" if n[1] > -73 else "wifi1",
                22,
                T.ACCENT if cur else T.TEXT2,
            )
            c.text(
                x + 56,
                y + 26,
                n[0].decode("utf-8", "replace"),
                15,
                "m",
                w=x1 - x - (200 if cur or n[2] == "open" else 100),
            )
            c.text(
                x1 - (18 if cur or n[2] == "open" else 44),
                y + 26,
                (
                    "Connecting…"
                    if self.join == n[0]
                    else "Connected, saved" if cur else "Open" if n[2] == "open" else ""
                ),
                13,
                "r",
                T.ACCENT if cur else T.TEXT2,
                "r",
            )
            if n[2] != "open" and not cur:
                c.icon(x1 - 26, y + 26, "lock", 17, T.TEXT2)
        c.end()

    def p_sound(self, c, x, x1, b):
        a = self.app
        v = 0 if a.mix.mute else a.mix.pct
        self.head(c, x, 50, "Volume")
        c.slider(
            (x, 66, x1, 116),
            "sv",
            v / 100,
            a.set_volume,
            "mute" if not v else "vol",
            "%d%%" % v,
            c=T.TEAL_BOX,
            fg=T.TEAL,
        )
        self.row(c, x, 126, x1, "Mute", "Silence everything until you turn it back on")
        c.toggle(x1 - 20, 155, "sm", a.mix.mute, a.mute)
        self.head(c, x, 204, "Play sound through")
        w = (x1 - x - 10) / 2
        o = a.cfg["output"]
        act = a.route()
        for i, (k, L, ic, sub) in enumerate(
            (
                ("speaker", "Speaker", "speaker", "Built in"),
                ("phones", "Headphones", "phones", "Plugged in" if a.phones else "Nothing plugged in"),
            )
        ):
            r = (x + i * (w + 10), 220, x + i * (w + 10) + w, 286)
            on = act == k
            c.press(r, "o" + k, lambda k=k: a.set_output(k), T.ACCENT_BOX if on else T.CARD)
            c.icon(r[0] + 34, 253, ic, 26, T.ACCENT if on else T.TEXT2)
            c.text(r[0] + 62, 243, L, 15, "m")
            c.text(r[0] + 62, 264, sub, 13, "r", T.TEXT2)
            if on:
                c.icon(r[2] - 26, 253, "tick", 20, T.ACCENT)
        self.row(c, x, 296, x1, "Side buttons", "Volume Up sends no signal, so use the slider", 58, room=0)

    def p_screen(self, c, x, x1, b):
        a = self.app
        v = (x, 34, x1, b - 6)
        c.within(v)
        c.scroll(v, self.sc, 552)
        o = -self.sc.y
        self.head(c, x, 50 + o, "Brightness")
        c.slider(
            (x, 66 + o, x1, 116 + o),
            "sb",
            (a.cfg["bright"] - 5) / 95,
            a.set_bright,
            "sun",
            "%d%%" % a.cfg["bright"],
        )
        self.head(c, x, 142 + o, "When not in use")
        c.card((x, 158 + o, x1, 222 + o))
        if not PORT:
            c.text(x + 20, 190 + o, "After", 15, "m")
        L = ((60, "1 min"), (120, "2 min"), (300, "5 min"), (900, "15 min"), (0, "Never"))
        q = x + (16 if PORT else 74)
        for t, n in L:
            q = c.chip(
                q,
                174 + o,
                n,
                "to%d" % t,
                lambda t=t: (a.cfg.__setitem__("timeout", t), a.inval()),
                on=a.cfg["timeout"] == t,
            )
        for i, (k, t, sub, f) in enumerate(
            (
                (
                    "ambient",
                    "Dim clock when left alone",
                    (
                        "Only while charging, see Battery"
                        if a.cfg["dimcharge"]
                        else "Lock always turns the screen off"
                    ),
                    lambda: a.flipset("ambient"),
                ),
                ("rotate", "Auto-rotate", "The picture turns with the tablet", a.toggle_rotate),
                (
                    "h24",
                    "24-hour clock",
                    "13:30 instead of 1:30",
                    lambda: (a.flipset("h24"), H24.__setitem__(0, a.cfg["h24"])),
                ),
            )
        ):
            y = 230 + i * 66 + o
            self.row(c, x, y, x1, t, sub)
            c.toggle(x1 - 20, y + 29, "d" + k, a.cfg[k], f)
        self.tv_row(c, x, x1, 428 + o)
        self.row(
            c,
            x,
            494 + o,
            x1,
            "Check the screen edges",
            "All four corners should be visible",
            id="se",
            tap=lambda: a.open(Edges(a)),
        )
        c.end()

    def p_update(self, c, x, x1, b):
        u = self.up
        a = self.app
        c.card((x, 40, x1, 150))
        st = u.state()
        c.icon(x + 36, 80, st[0], 30, st[1])
        c.text(x + 64, 70, st[2], 17, "s", w=x1 - x - 90)
        for i, l in enumerate(gfx.wrap(st[3], 13, "r", x1 - x - 90, 2)):
            c.text(x + 64, 96 + i * 20, l, 13, "r", T.TEXT2)
        if u.busy:
            c.box((x + 24, 138, x1 - 24, 142), 2, T.HIGH)
            k = u.part
            c.box((x + 24, 138, x + 24 + (x1 - x - 48) * k, 142), 2, T.ACCENT)
        else:
            c.button((x, 162, x + 200, 206), "uc", "Check for updates", u.check, "restart")
            if u.count:
                c.button(
                    (x + 210, 162, x + 420, 206),
                    "uu",
                    "Install %d update%s" % (u.count, "" if u.count == 1 else "s"),
                    lambda: a.sheet(
                        Ask(
                            "Install updates?",
                            "This takes about 10 minutes. Keep the tablet plugged in and do not "
                            "switch it off. A safety copy is made first.",
                            "Install",
                            u.install,
                        )
                    ),
                    style="main",
                )
        self.row(
            c,
            x,
            218,
            x1,
            "Alpine Linux %s" % hw.rd("/etc/alpine-release"),
            u.newer and "Version %s is out" % u.newer or "Gets security fixes from the Alpine team",
        )
        if u.newer and not u.busy:
            c.button(
                (x1 - 150, 228, x1 - 14, 266),
                "un",
                "Move to %s" % u.newer,
                lambda: a.sheet(
                    Ask(
                        "Move to Alpine %s?" % u.newer,
                        "A bigger change, about 20 minutes. A safety copy is made first and put back if the "
                        "new version does not work.",
                        "Continue",
                        u.upgrade,
                    )
                ),
                style="tonal",
                size=14,
            )
        self.row(
            c, x, 284, x1, "Old core, 2010", "Cannot be updated. Avoid banking and passwords here", room=0
        )
        if b > 400:
            c.text(
                x + 6, 360, "Last checked: " + (a.ago(u.checked) if u.checked else "never"), 13, "r", T.TEXT2
            )

    def p_system(self, c, x, x1, b):
        a = self.app
        i = self.info
        v = (x, 34, x1, b - 6)
        c.within(v)
        c.scroll(v, self.sc, 424 + 52)
        o = -self.sc.y
        p, ch = a.bat
        w = (x1 - x - 10) / 2

        def gauge(q, y, t, sub, k, col=T.ACCENT):
            r = (q, y + o, q + w, y + 92 + o)
            c.card(r)
            c.text(q + 18, y + 22 + o, t, 15, "m")
            c.text(q + 18, y + 45 + o, sub, 13, "r", T.TEXT2, w=w - 30)
            c.box((q + 18, y + 68 + o, q + w - 18, y + 74 + o), 3, T.HIGHEST)
            c.box((q + 18, y + 68 + o, q + 18 + max(6, (w - 36) * k), y + 74 + o), 3, col)

        if i:
            t, u = i["sd"]
            gauge(x, 40, "SD card", "%.0f MB free of %.0f MB" % (t - u, t), u / t)
            t, u = i["sys"]
            gauge(x + w + 10, 40, "System space", "%.0f MB free of %.0f MB" % (t - u, t), u / t)
            t, u = i["ram"]
            gauge(x, 142, "Memory", "%d MB in use of %d MB" % (u, t), u / t, T.LAVENDER)
            gauge(
                x + w + 10,
                142,
                "Battery",
                "%d%%, %s" % (p, "charging" if ch else "on battery"),
                p / 100,
                T.OK if ch or p > 20 else T.BAD,
            )
            self.row(
                c,
                x,
                244 + o,
                x1,
                "HCL ME U2, version " + VERSION + (" (spare system)" if os.path.exists("/run/spare") else ""),
                "Alpine Linux %s, on for %s"
                % (i["alpine"], "%d h %d min" % (i["up"] // 3600, i["up"] // 60 % 60)),
            )
        c.button(
            (x, 314 + o, x + w, 362 + o),
            "yr",
            "Restart",
            lambda: a.sheet(
                Ask(
                    "Restart the tablet?",
                    power.HOW_BACK,
                    "Restart",
                    lambda: power.leave(a, "restart"),
                )
            ),
            "restart",
        )
        c.button(
            (x + w + 10, 314 + o, x1, 362 + o),
            "yp",
            "Turn off",
            lambda: a.sheet(
                Ask(
                    "Turn off?",
                    (
                        "Alarms cannot ring while it is off. "
                        if a.alarms.next() or a.alarms.end or a.alarms.naps
                        else ""
                    )
                    + "To start again, press the Power button. If the old Android appears, "
                    "start with Power and Volume Down held together.",
                    "Turn off",
                    lambda: power.leave(a, "off"),
                    True,
                )
            ),
            "power",
            style="bad",
        )
        self.row(
            c,
            x,
            372 + o,
            x1,
            "Reset settings",
            "Notes, alarms, WiFi and messages stay",
            id="yz",
            tap=lambda: a.sheet(
                Ask(
                    "Reset settings?",
                    "Brightness, sound, screen and other choices go back to normal.",
                    "Reset",
                    a.reset,
                    True,
                )
            ),
        )
        c.end()


class Edges(View):
    """A frame at the very edge, to see whether the screen shows all pixels."""

    status = nav = False
    dock = False

    def draw(self, c):
        c.ring((1, 1, W - 1, H - 1), 10, T.ACCENT, 2)
        c.ring((20, 20, W - 20, H - 20), 16, T.LINE)
        for x in (16, W - 16):
            for y in (16, H - 16):
                c.dot(x, y, 6, T.ACCENT)
        c.text(W / 2, H / 2 - 20, "You should see the whole blue outline", 18, "m", ax="m")
        c.text(W / 2, H / 2 + 10, "Tap anywhere to go back", 14, "r", T.TEXT2, "m")
        c.area(FULL, "ed", self.app.back, pad=0)
