"""Photos, Notes, List and Messages: small pages built from the same parts. Good examples for a new page."""

import os
import glob
import json
import time
from PIL import Image, ImageOps
import theme as T
import gfx
import hw
import notify
from core import *
from home import Sheet, Ask


class Photos(View):
    """All photos as squares."""

    name = "photos"
    SZ = 182

    def __init__(self, app):
        super().__init__(app)
        self.f = None
        self.sc = Scroll()
        self.load = set()

    def show(self):
        def newest(f):
            """Time of a photo; one that has just been deleted goes to the end."""
            try:
                return os.path.getmtime(f)
            except OSError:
                return 0

        self.app.bg(
            lambda: sorted(
                (
                    f
                    for d in ("/sd/Photos", "/sd/DCIM", "/sd/Pictures")
                    for e in ("jpg", "jpeg", "png", "JPG", "JPEG", "PNG")
                    for f in glob.glob(d + "/**/*." + e, recursive=True)
                    if "/." not in f
                ),
                key=newest,
                reverse=True,
            ),
            lambda r: (setattr(self, "f", r), self.app.inval()),
        )

    def media(self):
        self.app.inval()

    def pic(self, f):
        """The small picture of file f, or None until it is ready."""
        k = (f, self.SZ)
        im = self.app.pics.get(k)
        if im is None and k not in self.load:
            self.load.add(k)

            def go():
                i = gfx.load(f, self.SZ * 2, self.SZ * 2)
                return gfx.picture(gfx.cover(ImageOps.exif_transpose(i), self.SZ, self.SZ))

            self.app.bg(
                go,
                lambda r: (self.app.pics.put(k, r), self.load.discard(k), self.app.inval()),
                lambda e: None,
            )
        return im

    def draw(self, c):
        a = self.app
        b = a.bottom
        c.text(24, 54, "Photos", 22, "s")
        if self.f is None:
            return
        if not self.f:
            c.empty("photo", "No photos yet", "Put pictures in the Photos folder on the SD card.")
            return
        c.text(24 + gfx.width("Photos", 22, "s") + 12, 55, str(len(self.f)), 15, "m", T.TEXT2)
        c.button(
            (W - 160, 36, W - 20, 72), "ps", "Slideshow", lambda: a.open(Photo(a, self.f, 0, True)), "play"
        )
        self.SZ = 215 if PORT else 182
        N = 2 if PORT else 4
        n = (len(self.f) + N - 1) // N
        h = self.SZ + 10
        v = (0, 82, W, b)
        c.within(v)
        c.scroll(v, self.sc, n * h + 10)
        for i in range(int(self.sc.y // h) * N, min(len(self.f), (int((self.sc.y + b - 82) // h) + 1) * N)):
            x = (20 if PORT else 21) + i % N * (self.SZ + 10)
            y = int(86 + i // N * h - self.sc.y)
            im = self.pic(self.f[i])
            c.area(
                (x, y, x + self.SZ, y + self.SZ), "p%d" % i, lambda i=i: a.open(Photo(a, self.f, i)), pad=0
            )
            if im:
                c.blit(im, x, y, 18)
            else:
                c.box((x, y, x + self.SZ, y + self.SZ), 18, T.CARD)
        c.end()


class Photo(View):
    """One photo on the full screen, or a slideshow."""

    status = nav = dock = False

    def __init__(self, app, f, i, show=False):
        super().__init__(app)
        self.f = f
        self.i = i
        self.on = show
        self.im = None
        self.ctl = not show

    refresh = 8

    def awake(self):
        return self.on

    def show(self):
        self.get()

    def turned(self):
        self.im = None
        self.get()

    def get(self):
        f = self.f[self.i]

        def go():
            i = gfx.load(f, W, H)
            i = ImageOps.exif_transpose(i).convert("RGB")
            i.thumbnail((W, H))
            return f, gfx.picture(i)

        self.app.bg(go, lambda r: r[0] == self.f[self.i] and (setattr(self, "im", r[1]), self.app.inval()))

    def step(self, k):
        self.i = (self.i + k) % len(self.f)
        self.get()

    def tick(self):
        if self.on:
            self.step(1)

    def swipe(self, dx, dy, x, y):
        if abs(dx) > abs(dy):
            self.step(-1 if dx > 0 else 1)
            return True

    def draw(self, c):
        c.clear(FULL, 0xFF000000)
        if self.im:
            c.blit(self.im, (W - self.im.w) // 2, (H - self.im.h) // 2)
        c.area(FULL, "pt", lambda: (setattr(self, "ctl", not self.ctl), self.app.inval()), pad=0)
        if self.ctl:
            c.grad((0, 0, W, 90), 0xB0000000, 0)
            c.round(40, 40, 24, "pb", "back", self.app.back, size=26)
            c.text(80, 40, "%d of %d" % (self.i + 1, len(self.f)), 15, "m")
            c.button(
                (W - 150, 22, W - 20, 58),
                "pl",
                "Stop" if self.on else "Slideshow",
                lambda: (setattr(self, "on", not self.on), self.app.inval()),
                style="tonal",
                size=14,
            )
            c.round(44, H // 2, 26, "pp", "back", lambda: self.step(-1), bg=0x70000000)
            c.round(W - 44, H // 2, 26, "pn", "fwd", lambda: self.step(1), bg=0x70000000)


class Notes(View):
    """The notes as cards."""

    name = "notes"
    F = "/etc/hcl-notes.json"

    def __init__(self, app):
        super().__init__(app)
        self.n = hw.load_json(self.F, [])
        self.sc = Scroll()

    def media(self):
        self.app.inval()

    def save(self):
        hw.save_later(self.F, self.n)
        self.app.inval()

    def write(self, i=None):
        def ok(t):
            if i is None:
                self.n.insert(0, t)
            else:
                self.n[i] = t
            self.save()

        self.app.open(
            Keyboard(
                self.app,
                "New note" if i is None else "Edit note",
                "" if i is None else self.n[i],
                ok,
                "Type your note",
                "Save",
                maxlen=1500,
            )
        )

    def draw(self, c):
        a = self.app
        b = a.bottom
        c.text(24, 54, "Notes", 22, "s")
        c.button((W - 150, 36, W - 20, 72), "na", "New note", self.write, "plus", style="main")
        if not self.n:
            c.empty("note", "No notes yet", "Tap New note to write one.")
            return
        v = (0, 84, W, b)
        h = 122
        c.within(v)
        N = 1 if PORT else 2
        cw = (W - 40 - 8 * (N - 1)) / N
        c.scroll(v, self.sc, (len(self.n) + N - 1) // N * h + 8)
        for i, t in enumerate(self.n):
            x = 20 + i % N * (cw + 8)
            y = 88 + i // N * h - self.sc.y
            if y > b or y < -h:
                continue
            c.press((x, y, x + cw, y + 112), "n%d" % i, lambda i=i: a.sheet(Note(self, i)), T.CARD, pad=0)
            for k, l in enumerate(gfx.wrap(t, 16, "m", cw - 40, 4)):
                c.text(
                    x + 20,
                    y + 24 + k * 22,
                    l,
                    16 if k == 0 else 15,
                    "m" if k == 0 else "r",
                    T.TEXT if k == 0 else T.TEXT2,
                )
        c.end()


class Note(Sheet):
    """One note, opened."""

    def __init__(self, v, i):
        self.v, self.i, self.text = v, i, v.n[i]

    def show(self):
        super().show()
        self.sc = Scroll()

    def gone(self):
        if self.i < len(self.v.n) and self.v.n[self.i] == self.text:
            del self.v.n[self.i]
            self.v.save()

    def draw(self, c):
        a = self.app
        self.scrim(c)
        y = 60 + (1 - self.t) * 60
        xl = 16 if PORT else 110
        xr = W - xl
        e = H - 50
        r = (xl, y, xr, e)
        c.box(r, 28, T.CARD)
        c.area(r, "nb", pad=0)
        v = (xl + 24, int(y + 20), xr - 24, e - 64)
        L = gfx.wrap(self.text, 17, "r", xr - xl - 60)
        c.within(v)
        c.scroll(v, self.sc, len(L) * 27 + 10)
        for i, l in enumerate(L):
            c.text(xl + 30, v[1] + 14 + i * 27 - self.sc.y, l, 17, "r")
        c.end()
        c.button(
            (xl + 24, e - 54, xl + 144, e - 14),
            "nd",
            "Delete",
            lambda: (
                a.close_over(self),
                a.sheet(Ask("Delete this note?", "It cannot be brought back.", "Delete", self.gone, True)),
            ),
            "trash",
            style="bad",
        )
        c.button((xr - 270, e - 54, xr - 150, e - 14), "nc", "Close", self.close, style="plain")
        c.button(
            (xr - 144, e - 54, xr - 24, e - 14),
            "ne",
            "Edit",
            lambda: (a.close_over(self), self.v.write(self.i)),
            "edit",
            style="main",
        )


class List(View):
    """The shopping list; the family can add to it from their phones."""

    name = "list"

    def __init__(self, app):
        super().__init__(app)
        self.sc = Scroll()

    def media(self):
        self.app.inval()

    def add(self):
        self.app.open(
            Keyboard(
                self.app,
                "Add to the list",
                "",
                lambda t: (self.app.notify.add(t), self.app.inval()),
                "milk, eggs, rice",
                "Add",
            )
        )

    def draw(self, c):
        a = self.app
        N = a.notify
        b = a.bottom
        L = N.list
        left = sum(not i["d"] for i in L)
        c.text(24, 54, "List", 22, "s")
        c.text(24 + gfx.width("List", 22, "s") + 12, 55, "%d to get" % left if L else "", 15, "m", T.TEXT2)
        c.button((W - 120, 36, W - 20, 72), "la", "Add", self.add, "plus", style="main")
        if left < len(L):
            c.button(
                (W - 270, 36, W - 130, 72),
                "lc",
                "Clear ticked",
                lambda: (N.tidy(), a.inval()),
                style="plain",
                size=14,
            )
        if not L:
            c.empty("check", "The list is empty", 'Add things here, or send "+ milk, eggs" from a phone.')
            return
        v = (0, 84, W, b)
        c.within(v)
        c.scroll(v, self.sc, len(L) * 56 + 8)
        for i, t in enumerate(L):
            y = 88 + i * 56 - self.sc.y
            if y > b or y < 20:
                continue
            c.press(
                (20, y, W - 20, y + 50),
                "l%d" % i,
                lambda i=i: (N.tick(i), a.inval()),
                T.LOW if t["d"] else T.CARD,
                16,
                pad=0,
            )
            m = y + 25
            if t["d"]:
                c.dot(50, m, 12, T.ACCENT)
                c.icon(50, m, "tick", 17, T.ON_ACCENT, 2.4)
            else:
                c.ring((38, m - 12, 62, m + 12), 12, T.TEXT2, 2)
            w = c.text(78, m, t["t"], 16, "m", T.TEXT2 if t["d"] else T.TEXT, w=W - 130)
            if t["d"]:
                c.fill((78, m, 76 + w, m + 1), T.TEXT2)
        c.end()


class Messages(View):
    """Messages from the family, and ready-made answers."""

    name = "messages"
    QUICK = ["I am OK", "Please call me", "Please come here", "Need water", "Thank you", "Good night"]

    def __init__(self, app):
        super().__init__(app)
        self.sc = Scroll()
        self.busy = False

    def show(self):
        self.app.unread = 0
        self.app.notify.unread = 0

    def media(self):
        self.app.inval()

    def send(self, t):
        if self.busy:
            return
        if not notify.topic():
            self.app.say("Pair a phone first, in Settings, Messages", 4)
            return
        self.busy = True
        self.app.inval()
        self.app.bg(
            lambda: self.app.notify.send(t, t in ("Please call me", "Please come here")),
            lambda r: self.sent("Sent to the family"),
            lambda e: self.sent("Not sent. Check the WiFi"),
        )

    def sent(self, m):
        self.busy = False
        self.sc.y = 0
        self.app.say(m)
        self.app.inval()

    def draw(self, c):
        a = self.app
        N = a.notify
        b = a.bottom
        a.unread = 0
        c.text(24, 54, "Messages", 22, "s")
        c.text(
            24 + gfx.width("Messages", 22, "s") + 12,
            55,
            "Sending…" if self.busy else "Connected" if N.online else "Not connected",
            13,
            "r",
            T.WARN if self.busy or not N.online else T.OK,
        )
        if N.items:
            c.round(
                W - 40,
                54,
                20,
                "mx",
                "trash",
                lambda: a.sheet(
                    Ask(
                        "Clear all messages?",
                        "They are removed from this tablet only.",
                        "Clear",
                        lambda: (N.clear(), a.inval()),
                        True,
                    )
                ),
                fg=T.TEXT2,
                size=20,
            )
        c.round(
            W - (88 if N.items else 40),
            54,
            20,
            "mg",
            "gear",
            lambda: a.launch("settings", "family"),
            fg=T.TEXT2,
            size=20,
        )
        q2 = 46 if PORT else 0
        v = (0, 78, W, b - 104 - q2)
        c.within(v)
        y0 = self.sc.y
        y = 84 - y0
        h = 0
        if not N.items:
            c.end()
            c.empty(
                "chat", "No messages yet", "Messages the family sends from the ntfy app appear here.", y=190
            )
        else:
            for m in N.items:
                L = gfx.wrap(m["text"], 16, "r", min(470, W - 130), 8)
                bh = len(L) * 23 + 34
                w = (
                    max(
                        [gfx.width(l, 16, "r") for l in L]
                        + [gfx.width(m["title"] + "   " + a.ago(m["time"]), 12, "m")]
                    )
                    + 36
                )
                x = W - 20 - w if m["mine"] else 20
                if y + bh > 78 and y < v[3]:
                    c.box((x, y, x + w, y + bh), 18, T.ACCENT_BOX if m["mine"] else T.CARD)
                    c.text(
                        x + 18,
                        y + 15,
                        m["title"] + "   " + a.ago(m["time"]),
                        12,
                        "m",
                        T.ACCENT if m["mine"] else T.OK,
                    )
                    [c.text(x + 18, y + 38 + i * 23, l, 16, "r") for i, l in enumerate(L)]
                y += bh + 8
                h += bh + 8
            c.scroll(v, self.sc, h + 10)
            c.end()
            if self.sc.y != y0:
                a.inval()
        y = b - 98 - q2
        x = 20
        for q in self.QUICK:
            if x + gfx.width(q, 14, "m") + 28 > W - 10:
                x = 20
                y += 46
            x = c.chip(x, y, q, "mq" + q, lambda q=q: self.send(q), h=38)
        c.press(
            (20, b - 52, W - 20, b - 8),
            "mw",
            lambda: a.open(Keyboard(a, "Message to the family", "", self.send, "Type a message", "Send")),
            T.CARD,
            22,
        )
        c.text(44, b - 30, "Write a message…", 15, "r", T.TEXT2)
        c.icon(W - 46, b - 30, "send", 21, T.ACCENT)
