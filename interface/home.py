"""Home page, app drawer, Quick Settings, dim clock, small player bar, message banner, question box.

Sheet is the base of everything that slides in over a page; Ask is the ready-made question with two
buttons. Both are used by many other pages.
"""

import time
import theme as T
import gfx
import hw
from core import *


def play_icon(p):
    """Pause sign while it plays, play sign otherwise."""
    return "pause" if p.state in ("playing", "buffering") else "play"


def date(t=None):
    """'Friday, 5 January'."""
    t = t or time.localtime()
    return time.strftime("%A, ", t) + str(t.tm_mday) + time.strftime(" %B", t)


def art(app, item, size):
    """Small picture of what is playing, or None."""
    f = app.artwork
    return f(item, size) if item else None


def thumb(c, app, item, r, rad=10):
    """Draw the small picture of a track, or an icon in a coloured box."""
    s = r[2] - r[0]
    im = art(app, item, (int(s), int(r[3] - r[1])))
    if im:
        c.blit(im, r[0], r[1], rad)
    else:
        k = {"music": ("music", T.LAVENDER_BOX, T.LAVENDER), "radio": ("radio", T.TEAL_BOX, T.TEAL)}.get(
            item.kind if item else "", ("video", T.ACCENT_BOX, T.ACCENT)
        )
        c.box(r, rad, k[1])
        c.icon((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, k[0], int(min(30, s * 0.5)), k[2])


def media_card(c, app, r, id):
    """The card that shows what is playing, with buttons."""
    p = app.player
    it = p.item
    x0, y0, x1, y1 = r
    h = y1 - y0
    c.press(r, id, app.now_playing, T.CARD)
    a = h - 20
    wide = it and it.kind == "film"
    tw = int(a * 16 / 9) if wide else a
    thumb(c, app, it, (x0 + 10, y0 + 10, x0 + 10 + tw, y0 + 10 + a))
    x = x0 + tw + 24
    n = 2 if it.kind == "radio" else 3
    bx = x1 - 26 - (n - 1) * 46
    w = bx - 34 - x
    st = {"buffering": "Loading…", "paused": "Paused"}.get(p.state) or it.artist
    c.text(x, y0 + h / 2 - (11 if st else 0), it.title, 15, "m", T.TEXT, w=w)
    if st:
        c.text(x, y0 + h / 2 + 12, st, 13, "r", T.TEXT2, w=w)
    L = [
        (play_icon(p) if it.kind != "radio" else ("stop" if p.active else "play"), app.playpause),
        ("next", app.next),
    ]
    if n == 3:
        L.append(("stop", p.stop))
    for i, (ic, f) in enumerate(L):
        c.round(
            bx + i * 46,
            y0 + h / 2,
            21,
            id + ic + str(i),
            ic,
            f,
            bg=T.HIGH if f == app.playpause else 0,
            size=22,
        )


class Home(View):
    """The start page: clock, weather, next alarm, what is playing, messages, list and the main apps."""

    name = "home"
    dock = False
    refresh = 0

    def show(self):
        self.drawer = False

    def media(self):
        self.app.inval()

    def minute(self):
        self.app.inval()

    def swipe(self, dx, dy, x, y):
        """A swipe up opens all apps."""
        if dy < -10 and abs(dy) > abs(dx) and y > 120:
            self.app.sheet(Drawer())
            return True

    def draw(self, c):
        a = self.app
        t = time.localtime()
        c.grad((0, 0, W, H), 0xFF121824, T.CANVAS)
        m = time.strftime("%H%M", t)
        c.text(36, 118, clock12(t), 104, "l", T.TEXT, tab=True)
        c.text(40, 196, date(t), 18, "m", T.TEXT)
        y = 228
        if a.weather:
            c.icon(50, y, a.weather[1], 22, T.WARN if a.weather[1] in ("sun", "partly") else T.TEXT2)
            c.text(70, y, a.weather[0] + "  " + a.weather[2] + "  ·  Open-Meteo.com", 15, "r", T.TEXT2)
        else:
            c.text(40, y, a.cfg["place"][0], 15, "r", T.TEXT2)
        n = a.alarms.next()
        if n and n[0] < 1440:
            c.icon(50, y + 30, "bell", 20, T.TEXT2)
            c.text(70, y + 30, n[1], 15, "r", T.TEXT2)
        c.area((20, 50, 400, y + 42), "hc", lambda: a.launch("clock"), pad=0)
        # right side: what matters now
        x0, x1, y = (20, W - 20, 272) if PORT else (432, W - 20, 46)
        if a.player.item and a.player.active:
            media_card(c, a, (x0, y, x1, y + 84), "hm")
            y += 94
        N = a.notify
        left = [i for i in N.list if not i["d"]]
        msg = next((i for i in N.items if not i["mine"]), None)

        def row(y, id, app, big, small, h=76):
            n, ic, bg, fg = T.APPS[app]
            c.press((x0, y, x1, y + h), id, lambda: a.launch(app), T.LOW)
            c.box((x0 + 14, y + h / 2 - 20, x0 + 54, y + h / 2 + 20), 14, bg)
            c.icon(x0 + 34, y + h / 2, ic, 22, fg)
            c.text(x0 + 70, y + h / 2 - 11, big, 15, "m", T.TEXT, w=x1 - x0 - 90)
            c.text(x0 + 70, y + h / 2 + 12, small, 13, "r", T.TEXT2, w=x1 - x0 - 90)

        row(
            y,
            "hs",
            "messages",
            msg["text"] if msg else "No messages yet",
            (
                "%s, %s" % (msg["title"], a.ago(msg["time"]))
                if msg
                else "Messages from the family show here"
            ),
        )
        y += 86
        row(
            y,
            "hl",
            "list",
            "%d to get" % len(left) if left else "The list is clear",
            ", ".join(i["t"] for i in left[:4]) or "Add something to the list",
        )
        # dock
        by = H - 480
        hw2 = min(52, (W - 40) / 12)
        c.box((20, 336 + by, W - 20, 432 + by), 28, T.alpha(T.LOWEST, 170))
        D = ["video", "music", "radio", "photos", "messages"]
        n = len(D) + 1
        cw = (W - 40) / n
        for i, k in enumerate(D + ["all"]):
            x = 20 + cw * i + cw / 2
            if k == "all":
                on = c.area((x - hw2, 338 + by, x + hw2, 430 + by), "dall", lambda: a.sheet(Drawer()), pad=0)
                L, ic, bg, fg = "All apps", "grid", T.HIGH, T.TEXT
            else:
                L, ic, bg, fg = T.APPS[k]
                on = c.area((x - hw2, 338 + by, x + hw2, 430 + by), "d" + k, lambda k=k: a.launch(k), pad=0)
            q = 26 if on else 28
            c.box((x - q, 372 + by - q, x + q, 372 + by + q), T.R_ICON, bg)
            c.icon(x, 372 + by, ic, 28, fg)
            c.text(x, 416 + by, L, 13, "m", T.TEXT, "m")
            if k == "messages" and a.unread:
                c.dot(x + 24, 348 + by, 9, T.OK)
                c.text(x + 24, 348 + by, str(min(9, a.unread)), 11, "s", T.CANVAS, "m")


class Sheet(Overlay):
    """Something that slides over the page; t runs from 0 (away) to 1 (there)."""

    HGT = 300
    SIDE = "up"

    def show(self):
        self.t = 0
        self.app.anim(0.28 * T.SPEED, self.step)
        self.dragging = False

    def step(self, k):
        self.t = max(self.t, k) if not self.dragging else self.t
        self.app.inval_over()

    def back(self):
        self.close()
        return True

    def close(self):
        if getattr(self, "closing", 0):
            return
        self.closing = 1
        t0 = self.t

        def st(k):
            self.t = t0 * (1 - k)
            self.app.inval_over()

        self.app.anim(0.2 * T.SPEED, st, lambda: self.app.close_over(self))

    def scrim(self, c, a=150):
        """Darken the page behind; a tap there closes the sheet."""
        c.fill(FULL, T.alpha(0, a * min(1, self.t)))
        c.area(FULL, "dismiss", self.close, pad=0)


class Drawer(Sheet):
    """All apps."""

    def swipe(self, dx, dy, x, y):
        if dy > 10:
            self.close()
            return True

    def draw(self, c):
        a = self.app
        self.scrim(c)
        y0 = H - T.NAV - 318 + (1 - self.t) * 330
        c.box((0, y0, W, H + 40), 28, T.CARD)
        c.area((0, y0, W, H), "dbody", pad=0)
        c.box((W / 2 - 18, y0 + 10, W / 2 + 18, y0 + 14), 2, T.LINE)
        for i, k in enumerate(
            ("video", "music", "radio", "photos", "messages", "list", "notes", "clock", "settings")
        ):
            L, ic, bg, fg = T.APPS[k]
            x = 48 + i % 5 * 96 if PORT else 88 + i % 5 * 156
            y = y0 + 82 + i // 5 * 132
            hw2 = 46 if PORT else 72
            on = c.area((x - hw2, y - 46, x + hw2, y + 76), "a" + k, lambda k=k: a.launch(k), pad=0)
            q = 30 if on else 33
            c.box((x - q, y - q, x + q, y + q), T.R_ICON, bg)
            c.icon(x, y, ic, 32, fg)
            c.text(x, y + 53, L, 14, "m", T.TEXT, "m")


class Shade(Sheet):
    """Quick Settings, pulled down from the top edge."""

    PH = property(lambda self: 424 if PORT else 356)

    def pull(self, y):
        """The finger is at height y."""
        self.dragging = True
        self.t = max(0.02, min(1, y / self.PH))
        self.app.inval_over()

    def release(self, y):
        """The finger let go: close it or open it fully."""
        self.dragging = False
        if y < 90:
            self.close()
        else:
            t0 = self.t
            self.app.anim(
                0.16 * T.SPEED, lambda k: (setattr(self, "t", t0 + (1 - t0) * k), self.app.inval_over())
            )

    def media(self):
        self.app.inval_over()

    def swipe(self, dx, dy, x, y):
        if dy < -10 and abs(dy) > abs(dx):
            self.close()
            return True

    def draw(self, c):
        a = self.app
        self.scrim(c, 140)
        d = (self.t - 1) * self.PH
        Y = lambda y: y + d
        e = 68 if PORT else 0
        tw = (W - 40 - 8 * (1 if PORT else 3)) / (2 if PORT else 4)
        live = a.player.active and a.player.item
        ph = self.PH if live else self.PH - 86
        c.box((0, -40, W, Y(ph)), 28, T.alpha(T.CARD, 246))
        c.area((0, 0, W, Y(ph)), "sbody", pad=0)
        c.text(28, Y(34), clock12(), 26, "m", T.TEXT, tab=True)
        c.text(34 + gfx.width(clock12(), 26, "m") + 12, Y(35), date(), 14, "r", T.TEXT2)
        p, ch = a.bat
        c.text(
            W - 84,
            Y(34),
            ("Charging  " if ch and not PORT else "") + "%d%%" % p,
            14,
            "m",
            T.OK if ch else T.TEXT2,
            "r",
        )
        c.round(W - 46, Y(34), 20, "sset", "gear", lambda: a.launch("settings"), bg=T.HIGH, size=20)
        st, ssid, ip = a.net
        tiles = [
            (
                "wifi" if ip else "nowifi",
                "WiFi",
                ("Connected" if ip else "Off" if a.wifi_off else "Not connected"),
                bool(ip),
                a.toggle_wifi,
                lambda: a.launch("settings", "wifi"),
            ),
            (
                "rotate",
                "Auto-rotate",
                "On" if a.cfg["rotate"] else "Locked",
                a.cfg["rotate"],
                a.toggle_rotate,
                None,
            ),
            (
                "clock",
                "Clock when idle",
                "On" if a.cfg["ambient"] else "Screen off",
                a.cfg["ambient"],
                lambda: a.flipset("ambient"),
                None,
            ),
            ("moon", "Dim clock", "Show it now", False, a.ambient, a.off),
        ]
        for i, (ic, n, sub, on, f, lg) in enumerate(tiles):
            n2 = 2 if PORT else 4
            x = 20 + i % n2 * (tw + 8)
            ty = i // n2 * 68
            r = (x, Y(64 + ty), x + tw, Y(124 + ty))
            c.press(r, "t%d" % i, f, T.ACCENT_BOX if on else T.HIGH, 20, long=lg)
            fg = T.ACCENT if on else T.TEXT
            c.icon(x + 30, Y(94 + ty), ic, 24, fg)
            c.text(x + 54, Y(84 + ty), n, 14, "m", T.TEXT, w=tw - 60)
            c.text(x + 54, Y(105 + ty), sub, 12, "r", T.ACCENT if on else T.TEXT2, w=tw - 60)
        c.slider(
            (20, Y(140 + e), W - 20, Y(188 + e)),
            "sb",
            (a.cfg["bright"] - 5) / 95,
            a.set_bright,
            "sun",
            "%d%%" % a.cfg["bright"],
        )
        v = 0 if a.mix.mute else a.mix.pct
        c.slider(
            (20, Y(200 + e), W - 20, Y(248 + e)),
            "sv",
            v / 100,
            a.set_volume,
            "mute" if not v else "phones" if a.phones else "vol",
            "%d%%" % v,
            c=T.TEAL_BOX,
            fg=T.TEAL,
        )
        if live:
            media_card(c, a, (20, Y(260 + e), W - 20, Y(336 + e)), "sm")
        c.box((W / 2 - 18, Y(ph) - 10, W / 2 + 18, Y(ph) - 6), 2, T.LINE)


class Ambient(Overlay):
    """The dim clock for a tablet left on its stand, with small controls while something plays.

    It moves a little each minute, so the same spots of the screen are not always lit.
    """

    touchable = True

    def minute(self):
        self.app.inval_over()

    def media(self):
        self.app.inval_over()

    def draw(self, c):
        # shifts a little each minute, kind to the screen
        a = self.app
        t = time.localtime()
        k = t.tm_min
        dx = (k % 5 - 2) * 12
        dy = (k // 5 % 5 - 2) * 8
        c.clear(FULL, 0xFF000000)
        p = a.player
        it = p.item if p.active else None
        if it and it.kind != "film" and PORT:
            m = W / 2 + dx
            thumb(c, a, it, (int(m) - 110, 120 + dy, int(m) + 110, 340 + dy), 24)
            c.fill((m - 120, 110 + dy, m + 120, 350 + dy), 0x70000000)
            c.text(m, 430 + dy, clock12(t), 104, "l", 0xFFB8C2D0, "m", tab=True)
            c.text(m, 508 + dy, date(t), 17, "r", 0xFF7E8A9A, "m")
            c.text(m, 570 + dy, it.title, 17, "m", 0xFFA8B3C2, "m", w=400)
            c.text(m, 596 + dy, it.artist, 14, "r", 0xFF6E7A8A, "m", w=400)
            for i, (ic, f) in enumerate(
                (
                    ("prev", a.prev),
                    (play_icon(p) if it.kind != "radio" else "stop", a.playpause),
                    ("next", a.next),
                    ("stop", p.stop),
                )[: 3 if it.kind == "radio" else 4]
            ):
                c.round(
                    m - (66 if it.kind == "radio" else 99) + i * 66,
                    660 + dy,
                    28,
                    "am%d" % i,
                    ic,
                    f,
                    fg=0xFFA8B3C2,
                    size=26,
                )
        elif it and it.kind != "film":
            thumb(c, a, it, (70 + dx, 130 + dy, 290 + dx, 350 + dy), 24)
            c.fill((60 + dx, 120 + dy, 300 + dx, 360 + dy), 0x70000000)
            x = 350 + dx
            c.text(x, 170 + dy, clock12(t), 92, "l", 0xFFB8C2D0, tab=True)
            c.text(x + 4, 240 + dy, date(t), 17, "r", 0xFF7E8A9A)
            c.text(x + 4, 290 + dy, it.title, 17, "m", 0xFFA8B3C2, w=400)
            c.text(x + 4, 314 + dy, it.artist, 14, "r", 0xFF6E7A8A, w=400)
            for i, (ic, f) in enumerate(
                (
                    ("prev", a.prev),
                    (play_icon(p) if it.kind != "radio" else "stop", a.playpause),
                    ("next", a.next),
                    ("stop", p.stop),
                )[: 3 if it.kind == "radio" else 4]
            ):
                c.round(x + 24 + i * 62, 360 + dy, 26, "am%d" % i, ic, f, fg=0xFFA8B3C2, size=24)
        else:
            m = W / 2 + dx
            dy += H / 2 - 240
            c.text(m, 205 + dy, clock12(t), 130 if PORT else 150, "l", 0xFFB8C2D0, "m", tab=True)
            sub = date(t) + ("   %s" % a.weather[0] if a.weather else "")
            c.text(m, 312 + dy, sub, 20, "r", 0xFF7E8A9A, "m")
            if a.unread:
                c.icon(m - 62, 360 + dy, "chat", 20, T.OK)
                c.text(m - 42, 360 + dy, "%d new" % a.unread, 15, "m", 0xFF7E8A9A)


class Banner:
    """A new message at the top of the screen."""

    def __init__(self, app, m):
        self.app = app
        self.m = m

    def draw(self, c):
        r = (12, 34, W - 12, 122) if PORT else (110, 34, 690, 122)
        x = r[0]
        tw = r[2] - x - 150
        c.box((r[0] - 1, r[1] - 1, r[2] + 1, r[3] + 1), 24, T.LINE)
        c.press(r, "bn", self.open, T.HIGH, 23)
        c.box((x + 16, 56, x + 60, 100), 15, T.OK_BOX)
        c.icon(x + 38, 78, "chat", 24, T.OK)
        c.text(x + 76, 56, self.m["title"], 13, "m", T.OK, w=tw)
        for i, l in enumerate(gfx.wrap(self.m["text"], 16, "m", tw, 2)):
            c.text(x + 76, 80 + i * 22, l, 16, "m")
        c.round(r[2] - 30, 78, 20, "bx", "close", lambda: self.app.unbanner(), fg=T.TEXT2, size=20)

    def open(self):
        self.app.unbanner()
        self.app.launch("messages")


class Ask(Sheet):
    """A question with two answers. do() is called for yes."""

    def __init__(self, title, text, yes, do, bad=False):
        self.title = title
        self.text = text
        self.yes = yes
        self.do = do
        self.bad = bad

    def draw(self, c):
        self.scrim(c, 170)
        w = min(460, W - 32)
        x = (W - w) / 2
        e = x + w
        L = gfx.wrap(self.text, 15, "r", w - 64, 7)
        h = 150 + len(L) * 23
        y = (H - h) / 2 + (1 - self.t) * 30
        r = (x, y, e, y + h)
        c.box(r, 28, T.CARD)
        c.area(r, "qb", pad=0)
        c.text(x + 30, y + 38, self.title, 20, "s", w=w - 56)
        for i, l in enumerate(L):
            c.text(x + 30, y + 74 + i * 23, l, 15, "r", T.TEXT2)
        c.button((e - 260, y + h - 58, e - 140, y + h - 16), "qn", "Cancel", self.close, style="plain")
        c.button(
            (e - 134, y + h - 58, e - 18, y + h - 16),
            "qy",
            self.yes,
            lambda: (self.app.close_over(self), self.do()),
            style="bad" if self.bad else "main",
        )


def dock(app, c):
    """Draw the small player bar above the navigation bar."""
    p = app.player
    it = p.item
    y = H - T.NAV - 60
    r = (12, y, W - 12, y + 54)
    c.press(r, "dk", app.now_playing, T.HIGH, 18, pad=0)
    live = app.live_picture()
    tw = 84 if it.kind == "film" else 42
    q = (20, y + 6, 20 + tw, y + 48)
    if live:
        c.clear(q, 0)
    else:
        thumb(c, app, it, q, 9)
    x = q[2] + 14
    st = {"buffering": "Loading…", "paused": "Paused"}.get(p.state) or it.artist
    c.text(x, y + 18, it.title, 14, "m", w=W - 182 - x)
    c.text(x, y + 38, st, 12, "r", T.TEXT2, w=W - 182 - x)
    c.round(
        W - 150, y + 27, 21, "dkp", play_icon(p) if it.kind != "radio" else "stop", app.playpause, size=22
    )
    if it.kind != "film":
        c.round(W - 100, y + 27, 21, "dkn", "next", app.next, size=22)
    c.round(W - 48, y + 27, 21, "dkx", "close" if it.kind == "radio" else "stop", p.stop, fg=T.TEXT2, size=20)
    if it.dur:
        c.box((30, y + 51, 30 + (W - 60) * min(1, p.pos() / it.dur), y + 53), 1, T.ACCENT)
