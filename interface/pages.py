"""Settings pages for the battery, family messages and pairing, weather, and a TV.

Pages is mixed into settings.Settings. Each p_NAME(c, x, x1, b) draws one section between x and x1, down
to b.
"""

import json
import time
import urllib.parse
import theme as T
import gfx
import hw
import qr
import tv
import notify
import video
from core import *
from home import Sheet, Ask


def span(m):
    """Minutes as text."""
    m = int(m)
    if m < 60:
        return "%d min" % m
    return "%d h %d min" % (m // 60, m % 60) if m < 600 else "about %d hours" % round(m / 60)


def name(k):
    """(text, icon, colour) for something that used the battery."""
    return {
        "off": ("Locked, awake", "moon", T.TEXT2),
        "sleep": ("Deep sleep", "moon", T.OK),
        "dim": ("Dim clock", "clock", T.TEXT2),
        "home": ("Home screen", "home", T.TEXT2),
    }.get(k) or (T.APPS[k][0], T.APPS[k][1], T.APPS[k][3])


class Pair(Sheet):
    """The family address and its QR code, shown only while this is open."""

    def show(self):
        super().show()
        if not notify.topic():
            self.app.notify.fresh()
        self.t0 = notify.topic()

    def draw(self, c):
        a = self.app
        t = self.t0
        self.scrim(c, 190)
        w = min(700, W - 24)
        h = 640 if PORT else 420
        x = (W - w) / 2
        y = (H - h) / 2 + (1 - self.t) * 40
        e = x + w
        c.box((x, y, e, y + h), 28, T.CARD)
        c.area((x, y, e, y + h), "pb", pad=0)
        c.text(x + 28, y + 36, "Pair a phone", 20, "s")
        c.round(e - 36, y + 36, 22, "px", "close", self.close, fg=T.TEXT2, size=22)
        q = qr.make("https://ntfy.sh/" + t)
        n = len(q)
        k = 6
        sz = (n + 8) * k
        qx = int((W - sz) / 2 if PORT else x + 28)
        qy = int(y + 70)
        c.box((qx, qy, qx + sz, qy + sz), 14, 0xFFFFFFFF)
        for i, row in enumerate(q):
            j = 0
            while j < n:
                if row[j]:
                    m = j
                    while m < n and row[m]:
                        m += 1
                    c.fill(
                        (qx + (j + 4) * k, qy + (i + 4) * k, qx + (m + 4) * k, qy + (i + 5) * k), 0xFF000000
                    )
                    j = m
                else:
                    j += 1
        tx = x + 28 if PORT else qx + sz + 28
        ty = qy + sz + 26 if PORT else qy + 14
        tw = e - tx - 24
        for l, wt, col in (
            ("1.  Install the free ntfy app on the phone.", "r", T.TEXT),
            ("2.  In the app tap +, and type this address:", "r", T.TEXT),
            *[(t[i : i + 28], "s", T.ACCENT) for i in range(0, len(t), 28)],
            ("Or point the camera at the code to open it in the browser.", "r", T.TEXT2),
        ):
            for z in gfx.wrap(l, 15, wt, tw, 3) or [l]:
                c.text(tx, ty, z, 15, wt, col)
                ty += 23
            ty += 9
        [
            c.text(tx, ty + 6 + i * 20, z, 13, "r", T.WARN)
            for i, z in enumerate(
                gfx.wrap(
                    "Anyone with this address can read and send messages, so share it only with family.",
                    13,
                    "r",
                    tw,
                    3,
                )
            )
        ]


class KeepTV(Overlay):
    """Asks on the TV whether the picture is there. Without an answer it goes back after 20 seconds."""

    stay = True

    def show(self):
        self.n = 20
        self.go = True
        self.tick()

    def tick(self):
        if not self.go:
            return
        if self.n <= 0:
            self.end(False)
            return
        self.n -= 1
        self.app.touched = mono()
        self.app.inval_over()
        self.app.after(1, self.tick)

    def end(self, keep):
        self.go = False
        a = self.app
        a.close_over(self)
        if not keep:
            to_tv(a, False)

    def hide(self):
        """An alarm or message took over: go back to the tablet's own screen."""
        if self.go:
            self.go = False
            to_tv(self.app, False)

    def back(self):
        self.end(False)
        return True

    def key(self, c):
        self.end(False)
        return True

    def draw(self, c):
        c.fill(FULL, 0xD0000000)
        c.area(FULL, "kb", pad=0)
        y = H / 2
        c.text(W / 2, y - 70, "Can you see this on the TV?", 24, "s", T.TEXT, "m")
        c.text(W / 2, y - 34, "Going back to the tablet in %d seconds" % self.n, 15, "r", T.TEXT2, "m")
        c.button((W / 2 - 170, y, W / 2 - 10, y + 60), "k0", "Go back", lambda: self.end(False))
        c.button((W / 2 + 10, y, W / 2 + 170, y + 60), "k1", "Keep", lambda: self.end(True), style="main")


def to_tv(a, on):
    """Picture to the TV, or back."""
    tv.show(on)
    a.videos.axis = None
    a.inval()
    if on:
        a.sheet(KeepTV())


class Pages:
    """Mixed into Settings."""

    found = None
    seek = False

    def scrolled(self, c, x, x1, b, h):
        """Make the section a list that is h high. Returns the shift for everything in it."""
        v = (x, 34, x1, b - 6)
        c.within(v)
        c.scroll(v, self.sc, h)
        return -self.sc.y

    def switch(self, c, x, x1, y, t, sub, k, f=None):
        """A row with a switch for setting k."""
        self.row(c, x, y, x1, t, sub)
        c.toggle(x1 - 20, y + 29, "w" + k, self.app.cfg[k], f or (lambda: self.app.flipset(k)))

    def p_battery(self, c, x, x1, b):
        a = self.app
        L = a.power_log
        p, ch = a.bat
        use = L.shares()[:6]
        o = self.scrolled(c, x, x1, b, 322 + (len(use) * 44 if use else 40) + 202)
        if ch:
            col = T.OK
        else:
            col = T.BAD if p <= 15 else T.ACCENT
        m = L.left()
        c.card((x, 40 + o, x1, 132 + o))
        c.text(x + 22, 76 + o, "%d%%" % p, 38, "l", tab=True)
        tx = x + 140
        c.text(
            tx,
            66 + o,
            "Full" if ch and p >= 99 else "Charging" if ch else "On battery",
            16,
            "s",
            col,
            w=x1 - tx - 10,
        )
        c.text(
            tx,
            91 + o,
            (
                ("Full in " if ch else "Lasts ") + span(m)
                if m
                else "Fully charged" if ch and p >= 99 else "Working out the time left…"
            ),
            14,
            "r",
            T.TEXT2,
            w=x1 - tx - 10,
        )
        c.box((x + 22, 113 + o, x1 - 22, 119 + o), 3, T.HIGHEST)
        c.box((x + 22, 113 + o, x + 22 + max(6, (x1 - x - 44) * p / 100), 119 + o), 3, col)
        self.head(c, x, 152 + o, "Last 24 hours")
        c.card((x, 168 + o, x1, 276 + o))
        gx, gy, gw, gh = x + 20, 182 + o, x1 - x - 62, 66
        now = time.time()
        [c.fill((gx, gy + gh * k, gx + gw, gy + gh * k + 1), T.HIGH) for k in (0, 0.5, 1)]
        [
            c.text(x1 - 12, gy + gh * (1 - k / 100) + (4 if k else -2), str(k), 10, "r", T.TEXT2, "r")
            for k in (100, 50, 0)
        ]
        P = L.h + [[now, p, int(ch)]]
        step = 4
        j = 0
        for i in range(0, int(gw), step):
            t = now - 86400 * (1 - i / gw)
            q = None
            while j < len(P) - 1 and P[j + 1][0] <= t:
                j += 1
            if j < len(P) - 1 and P[j][0] <= t and P[j + 1][0] - P[j][0] < 4500:
                q = P[j]
            if q:
                hgt = max(2, gh * q[1] / 100)
                c.fill((gx + i, gy + gh - hgt, gx + i + step - 1, gy + gh), T.OK if q[2] else T.ACCENT)
        [
            c.text(gx + gw * k, 264 + o, l, 10, "r", T.TEXT2, ax)
            for k, l, ax in ((0, "24 h ago", "l"), (0.5, "12 h", "m"), (1, "now", "r"))
        ]
        self.head(c, x, 296 + o, "Used by, since it left the charger")
        y = 312 + o
        if use:
            c.card((x, y, x1, y + len(use) * 44 + 6))
            for i, (k, v, mn) in enumerate(use):
                n, ic, fg = name(k)
                q = y + 25 + i * 44
                c.icon(x + 30, q, ic, 20, fg)
                c.text(x + 54, q - 8, n, 14, "m")
                c.text(x1 - 20, q - 8, "%d%%" % round(v * 100), 14, "m", ax="r", tab=True)
                c.text(x1 - 66, q - 8, span(mn), 12, "r", T.TEXT2, "r")
                c.box((x + 54, q + 7, x1 - 20, q + 11), 2, T.HIGHEST)
                c.box((x + 54, q + 7, x + 54 + max(4, (x1 - x - 74) * v), q + 11), 2, fg)
            y += len(use) * 44 + 14
        else:
            c.text(x + 6, y + 10, "Shows up after a while on battery.", 13, "r", T.TEXT2)
            y += 34
        self.switch(c, x, x1, y, "Deep sleep when locked", "On battery only. Saves power while locked", "deep")
        y += 66
        m = a.cfg["check"]
        self.row(
            c,
            x,
            y,
            x1,
            "Look for messages while asleep",
            (
                (
                    "Every hour"
                    if m == 60
                    else "Every %d minutes" % m if m else "Not until you wake the tablet"
                )
                if a.cfg["deep"]
                else "Always connected"
            ),
            id="bc",
            tap=self.checks if a.cfg["deep"] else None,
        )
        if a.cfg["deep"]:
            c.text(x1 - 20, y + 29, "Change", 14, "m", T.ACCENT, "r")
        y += 66
        self.switch(c, x, x1, y, "Save battery", "Dim clock only while charging", "dimcharge")
        if L.off:
            c.text(
                x1 - 6, 152 + o, "Unplugged %s at %d%%" % (a.ago(L.off[0]), L.off[1]), 12, "r", T.TEXT2, "r"
            )
        c.end()

    def checks(self):
        """The next choice for how often to look for messages."""
        L = (5, 15, 30, 60, 0)
        m = self.app.cfg["check"]
        self.app.flipset("check", L[(L.index(m) + 1) % 5] if m in L else 15)

    def p_family(self, c, x, x1, b):
        a = self.app
        N = a.notify
        o = self.scrolled(c, x, x1, b, 520)
        self.row(c, x, 40 + o, x1, "Family messages", "Connected" if N.online else "Not connected")
        c.button(
            (x1 - 150, 49 + o, x1 - 12, 89 + o),
            "fp",
            "Pair a phone",
            lambda: a.sheet(Pair()),
            style="main",
            size=14,
        )
        self.switch(
            c,
            x,
            x1,
            106 + o,
            "Phones can ring the tablet",
            'Send "ring", or a message with top priority',
            "ringok",
        )
        self.switch(c, x, x1, 172 + o, "Quiet at night", '10 PM to 7 AM. Only "ring" is still heard', "quiet")
        self.row(
            c,
            x,
            238 + o,
            x1,
            "Name of this tablet",
            a.cfg["tabname"],
            id="fn",
            tap=lambda: a.open(
                Keyboard(
                    a, "Name of this tablet", a.cfg["tabname"], self.named, "Home tablet", "Save", maxlen=24
                )
            ),
        )
        self.row(
            c,
            x,
            304 + o,
            x1,
            "Send a test message",
            "Goes to every paired phone",
            id="ft",
            tap=lambda: a.sheet(
                Ask("Send a test message?", "Every paired phone gets it.", "Send", self.test)
            ),
        )
        self.row(
            c,
            x,
            370 + o,
            x1,
            "Use another address",
            "To join a group that already exists",
            id="fj",
            tap=lambda: a.open(
                Keyboard(
                    a,
                    "Address of the group",
                    "",
                    self.joined,
                    "Type it exactly as on the phone",
                    "Join",
                    maxlen=64,
                    private=True,
                )
            ),
        )
        self.row(
            c,
            x,
            436 + o,
            x1,
            "Make a new address",
            "If a stranger may know the old one",
            id="fm",
            tap=lambda: a.sheet(
                Ask(
                    "Make a new address?",
                    "All phones stop getting messages until you pair them again.",
                    "Make new",
                    lambda: (N.fresh(), a.sheet(Pair())),
                    True,
                )
            ),
        )
        c.end()

    def named(self, v):
        self.app.cfg["tabname"] = self.app.notify.title = v

    def test(self):
        if not notify.topic():
            self.app.say("Pair a phone first", 4)
            return
        self.app.bg(
            lambda: self.app.notify.send("Test from the tablet"),
            lambda r: self.app.say("Sent"),
            lambda e: self.app.say("Not sent. Check the WiFi"),
            net=True,
        )

    def joined(self, v):
        self.app.say(
            "Address changed" if self.app.notify.join(v) else "Use 16 to 64 letters, numbers, - or _", 4
        )

    def p_weather(self, c, x, x1, b):
        a = self.app
        p = a.cfg["place"]
        n = len(self.found or [])
        o = self.scrolled(c, x, x1, b, 340 + n * 56)
        w = a.weather
        self.row(c, x, 40 + o, x1, p[0], "%s, %s" % (w[0], w[2]) if w else "Waiting for the weather")
        c.button(
            (x1 - 150, 49 + o, x1 - 12, 89 + o),
            "wc",
            "Change place",
            lambda: a.open(
                Keyboard(a, "Town or city", "", self.look_up, "London, Dubai, Berlin", "Search", maxlen=50)
            ),
            style="main",
            size=14,
        )
        y = 106 + o
        if self.seek:
            c.text(x + 6, y + 14, "Searching…", 14, "r", T.TEXT2)
            y += 36
        elif self.found is not None:
            c.text(
                x + 6,
                y + 14,
                "Choose one:" if n else "Nothing found. Check the spelling and the WiFi.",
                14,
                "r",
                T.TEXT2,
            )
            y += 32
            for i, q in enumerate(self.found):
                c.press((x, y, x1, y + 50), "wp%d" % i, lambda q=q: self.choose(q), T.ACCENT_BOX, 16, pad=0)
                c.text(x + 20, y + 25, q[0] + (", " + q[3] if q[3] else ""), 15, "m", w=x1 - x - 40)
                y += 56
        self.switch(
            c,
            x,
            x1,
            y,
            "Fahrenheit",
            "Off: degrees Celsius",
            "fahrenheit",
            lambda: (a.flipset("fahrenheit"), setattr(a, "weather", None), a.resky.set()),
        )
        self.switch(
            c,
            x,
            x1,
            y + 66,
            "Use the time of this place",
            "Off: Indian time",
            "placetime",
            lambda: (a.flipset("placetime"), a.placetime(), a.resky.set()),
        )
        c.text(
            x + 6, y + 146, "Weather data by Open-Meteo.com, places by GeoNames (CC BY 4.0)", 13, "r", T.TEXT2
        )
        c.end()

    def look_up(self, v):
        """Search a town; the internet service gives its position."""
        a = self.app
        self.seek = True
        self.sc.y = 0
        a.inval()

        def f():
            return [
                (
                    str(r["name"])[:60],
                    float(r["latitude"]),
                    float(r["longitude"]),
                    ", ".join(str(q)[:40] for q in (r.get("admin1"), r.get("country")) if q),
                )
                for r in json.loads(
                    video.get(
                        "https://geocoding-api.open-meteo.com/v1/search?count=6&name=" + urllib.parse.quote(v)
                    )
                ).get("results", [])[:6]
            ]

        def ok(r):
            self.seek = False
            self.found = r
            a.inval()

        a.bg(f, ok, lambda e: ok([]), net=True)

    def choose(self, q):
        a = self.app
        a.cfg["place"] = [q[0], q[1], q[2]]
        a.weather = None
        self.found = None
        self.sc.y = 0
        a.resky.set()
        a.say("Weather for " + q[0])
        a.inval()

    def tv_row(self, c, x, x1, y):
        a = self.app
        f = tv.found()
        self.row(
            c,
            x,
            y,
            x1,
            "TV over HDMI",
            (
                "Showing on the TV"
                if tv.on
                else "TV found, tap to show the picture there" if f else "No TV connected"
            ),
            id="tv",
            tap=lambda: (
                to_tv(a, False)
                if tv.on
                else (
                    a.sheet(
                        Ask(
                            "Show the picture on the TV?",
                            "The tablet goes dark. It comes back after 20 seconds unless you tap Keep.",
                            "Show",
                            lambda: to_tv(a, True),
                        )
                    )
                    if tv.found()
                    else a.say("Connect a TV with an HDMI cable first")
                )
            ),
        )
