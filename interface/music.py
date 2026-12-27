"""Music and Radio: the song queue, the full-screen player, the list of songs and the radio dial.

Radio stations come from stations.json: [number on the dial, name, address of the stream].
"""

import os
import glob
import json
import random
import hashlib
import io
from PIL import Image
import theme as T
import gfx
import hw
from core import *
from time import monotonic as mono
from home import Sheet, Ambient, play_icon, date, thumb
from player import Track

DIRS = ("/sd/Music", "/sd/Download")
EXT = ("mp3", "m4a", "aac", "ogg", "opus", "flac", "wav")
TINTS = (0xFF3A4A7A, 0xFF2C5C5A, 0xFF5A3F6E, 0xFF6A4634, 0xFF35566E, 0xFF5E3A48)


def name_of(f):
    """[title, artist] from a file name like 'Title - Artist.mp3'."""
    n = os.path.splitext(os.path.basename(f))[0].replace("_", " ")
    return (n.split(" - ", 1) + [""])[:2]


class Library:
    """Songs on the card. Tags are read once and remembered."""

    F = "/etc/hcl3-songs.json"

    def __init__(self, app):
        self.app = app
        self.tracks = []
        self.art = {}
        self.tint = {}
        self.ready = False
        app.bg(self.scan, self.done)

    def scan(self):
        """In a helper thread: find the songs. A file is known by its name, size and time."""
        old = hw.load_json(self.F, {})
        new = {}
        out = []
        for f in sorted(
            (
                f
                for d in DIRS
                for e in EXT + tuple(x.upper() for x in EXT)
                for f in glob.glob(d + "/**/*." + e, recursive=True)
                if "/." not in f
            ),
            key=str.lower,
        ):
            st = os.stat(f)
            k = "%s|%d|%d" % (f, st.st_size, st.st_mtime)
            v = old.get(k)
            if v is None:
                try:
                    j = json.loads(
                        hw.probe(
                            "ffprobe",
                            f,
                            "-show_entries",
                            "format=duration:format_tags=title,artist,album"
                            ":stream_tags=title,artist,album:stream=codec_type",
                            "-of",
                            "json",
                            "-i",
                            "fd:",
                        )
                    )
                    g = {a.lower(): b for a, b in j["format"].get("tags", {}).items()}
                    v = [
                        str(g.get("title", ""))[:200],
                        str(g.get("artist", ""))[:200],
                        float(j["format"].get("duration", 0)),
                        any(x.get("codec_type") == "video" for x in j.get("streams", [])),
                    ]
                except Exception:
                    v = ["", "", 0, False]
            new[k] = v
            a, b = name_of(f)
            t = Track("music", f, v[0] or a, v[1] or b or "Unknown artist", v[2])
            t.pic = v[3]
            out.append(t)
        if new != old:
            hw.save_later(self.F, new)
        return out

    def done(self, r):
        self.tracks = r
        self.ready = True
        self.app.inval()

    def cover(self, t):
        """PIL picture for a song, made off the main thread."""
        k = t.src
        if k in self.art:
            return self.art[k]
        self.art[k] = None

        def go():
            im = None
            if getattr(t, "pic", False):
                d = hw.probe(
                    "ffmpeg",
                    t.src,
                    "-i",
                    "fd:",
                    "-an",
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=360:-2",
                    "-c:v",
                    "mjpeg",
                    "-f",
                    "image2pipe",
                    "pipe:1",
                )
                im = gfx.load(io.BytesIO(d), 480, 480, web=True).convert("RGB") if d else None
            else:
                for n in ("cover.jpg", "folder.jpg", "cover.png"):
                    p = os.path.join(os.path.dirname(t.src), n)
                    if os.path.exists(p):
                        im = gfx.load(p, 480, 480)
                        im = im.convert("RGB")
                        im.thumbnail((480, 480))
                        break
            if im:
                r, g, b = im.resize((1, 1), Image.BOX).getpixel((0, 0))
                m = max(r, g, b, 1)
                k2 = 110 / m
                return im, 0xFF000000 | int(min(255, r * k2)) << 16 | int(min(255, g * k2)) << 8 | int(
                    min(255, b * k2)
                )

        def ok(r):
            if r:
                self.art[k], self.tint[k] = r
                self.app.inval()
                self.app.inval_over()
            if len(self.art) > 12:
                for x in list(self.art)[:3]:
                    if x != k:
                        self.art.pop(x)

        self.app.bg(go, ok)

    def shade(self, t):
        """The colour behind a song: from its cover, or one that fits its title."""
        return self.tint.get(t.src) or TINTS[int(hashlib.md5(t.title.encode()).hexdigest(), 16) % len(TINTS)]


class Music:
    """The queue; keeps playing whatever page is open."""

    def __init__(self, app):
        self.app = app
        self.lib = Library(app)
        self.q = []
        self.i = 0
        self.past = []

    @property
    def cur(self):
        if self.q:
            return self.q[self.i]
        return self.lib.tracks[0] if self.lib.tracks else None

    def start(self, t, at=0):
        self.q = self.lib.tracks
        self.i = next((i for i, x in enumerate(self.q) if x.src == t.src), 0)
        self.app.player.play(self.q[self.i], at, on_end=self.ended)

    def playing(self):
        return self.app.player.kind == "music" and self.app.player.active

    def pick(self, k):
        """Number of the song k places on, or a random one."""
        n = len(self.q)
        if self.app.cfg["shuffle"] and n > 1:
            if k < 0 and self.past:
                return self.past.pop()
            self.past.append(self.i)
            del self.past[:-200]
            return random.choice([x for x in range(n) if x != self.i])
        return (self.i + k) % n

    def step(self, k):
        if not self.q:
            self.q = self.lib.tracks
        if not self.q:
            return
        if k < 0 and self.playing() and self.app.player.pos() > 4:
            self.app.player.seek(0)
            return
        self.i = self.pick(k)
        self.app.player.play(self.q[self.i], 0, on_end=self.ended)

    def ended(self, st):
        """A song is over: what comes next? Gives up after 4 broken ones in a row."""
        r = self.app.cfg["repeat"]
        if st == "error":
            self.app.say("Could not play that song")
        if r == 2 and st != "error":
            self.app.player.play(self.q[self.i], 0, on_end=self.ended)
            return
        if r == 0 and not self.app.cfg["shuffle"] and self.i == len(self.q) - 1:
            return
        self.bad = getattr(self, "bad", 0) + 1 if st == "error" else 0
        if self.bad < 4:
            self.i = self.pick(1)
            self.app.player.play(self.q[self.i], 0, on_end=self.ended)

    def toggle(self):
        if self.playing():
            self.app.player.toggle()
        elif self.cur:
            p = self.app.player
            self.start(self.cur, p.left if p.item and p.item.src == self.cur.src else 0)


class Hero:
    """Shared drawing for the music and radio pages."""

    def backdrop(self, c, tint):
        c.grad((0, 0, W, H), T.mix(T.CANVAS, tint, 0.42), T.CANVAS)

    def cover(self, c, app, t, r):
        x0, y0, x1, y1 = r
        im = app.artwork(t, (x1 - x0, y1 - y0))
        if im:
            c.blit(im, x0, y0, 26)
        else:
            tint = app.music.lib.shade(t) if t else TINTS[0]
            c.box(r, 26, T.mix(tint, T.CANVAS, 0.25))
            m = (x1 - x0) / 2
            cx, cy = x0 + m, y0 + m
            for k, a in ((0.78, 18), (0.58, 22), (0.38, 30)):
                c.box((cx - m * k, cy - m * k, cx + m * k, cy + m * k), m * k, T.alpha(T.TEXT, a))
            c.icon(cx, cy, "music", int(m * 0.46), T.alpha(T.TEXT, 215), 1.4)

    def top(self, c, y, full, items):
        x = W - 40
        for ic, id, f in items:
            c.round(x, y, 22, id, ic, f, bg=T.alpha(T.TEXT, 16), size=22)
            x -= 52


class Player(View, Hero):
    """The full-screen music page. bar: the part that changes every second."""

    dock = False
    refresh = 1

    def show(self):
        self.drag = None
        self.full(self.app.cfg["immersive"])

    def full(self, on):
        self.status = self.nav = not on
        self.app.cfg["immersive"] = on
        self.app.inval()

    def media(self):
        self.app.inval()

    def awake(self):
        return False

    def tick(self):
        if self.drag is None and self.app.player.state == "playing":
            self.app.inval(self.bar)

    bar = (350, 200, W, 262)

    def swipe(self, dx, dy, x, y):
        m = self.app.music
        if y > 28 and dy < -10 and abs(dy) > abs(dx):
            self.app.sheet(Queue())
            return True
        if abs(dx) > 30 and (y < 460 if PORT else x < 350):
            m.step(-1 if dx > 0 else 1)
            return True

    def seek(self, v, end):
        t = self.app.music.cur
        if not (t and t.dur):
            return
        self.drag = None if end else v
        if end:
            if self.app.music.playing():
                self.app.player.seek(v * t.dur)
            else:
                self.app.music.start(t, v * t.dur)
        self.app.inval(self.bar)

    def draw(self, c):
        a = self.app
        m = a.music
        t = m.cur
        p = a.player
        im = not self.nav
        on = m.playing()
        if not t:
            self.backdrop(c, TINTS[0])
            c.empty(
                "music",
                "No music yet" if m.lib.ready else "Looking for music…",
                "Put songs in the Music folder on the SD card." if m.lib.ready else "",
            )
            return
        self.backdrop(c, m.lib.shade(t))
        oy = 0 if im else 14
        if PORT:
            k = 352
            self.cover(c, a, t, (64, 100, 416, 452))
            x = 36
            x1 = W - 36
            oy = 372 if im else 352
            self.bar = (0, 200 + oy, W, 276 + oy)
        else:
            k = 308 if im else 276
            y0 = (H - k) / 2 - 6 if im else 62
            self.cover(c, a, t, (36, int(y0), 36 + k, int(y0) + k))
            x = 36 + k + 36
            x1 = W - 36
            self.bar = (x - 14, 206 + oy, W, 272 + oy)
        self.top(
            c,
            60 if PORT else 44 + oy * 0.6,
            im,
            (
                ("unfull" if im else "full", "mf", lambda: self.full(not im)),
                ("moon", "ma", a.ambient),
                ("queue", "mq", lambda: a.sheet(Queue())),
            ),
        )
        if im:
            c.round(x + 6, 60 if PORT else 44, 20, "mb", "back", a.back, fg=T.TEXT2, size=22)
        L = gfx.wrap(t.title, 26, "s", x1 - x, 1 if PORT else 2)
        y = (132 if len(L) == 1 else 112) + oy
        for i, l in enumerate(L):
            c.text(x, y + i * 32, l, 26, "s")
        c.text(x, y + len(L) * 32, t.artist, 16, "r", T.TEXT2, w=x1 - x)
        if on:
            pos = p.pos()
        else:
            pos = p.left if p.item and p.item.src == t.src else 0
        if self.drag is not None:
            v = self.drag
        else:
            v = min(1, pos / t.dur) if t.dur else 0
        c.seek((x, 216 + oy, x1, 240 + oy), "mk", v, self.seek, hold=self.drag is not None)
        c.text(x, 254 + oy, hms(v * t.dur), 13, "m", T.TEXT2, tab=True)
        c.text(x1, 254 + oy, hms(t.dur), 13, "m", T.TEXT2, "r", tab=True)
        y = 314 + oy
        w = x1 - x
        X = lambda f: x + w * f
        r = a.cfg["repeat"]
        sh = a.cfg["shuffle"]
        c.round(
            X(0.06),
            y,
            24,
            "m1",
            "shuffle",
            lambda: a.flipset("shuffle"),
            bg=T.ACCENT_BOX if sh else 0,
            fg=T.ACCENT if sh else T.TEXT2,
            size=22,
        )
        c.round(X(0.27), y, 28, "m2", "prev", lambda: m.step(-1), size=30)
        bz = on and p.state == "buffering"
        c.press(
            (X(0.5) - 44, y - 34, X(0.5) + 44, y + 34),
            "m3",
            m.toggle,
            T.ACCENT,
            26 if on and p.state == "playing" else 34,
        )
        c.icon(X(0.5), y, play_icon(p) if on else "play", 34, T.ON_ACCENT)
        c.round(X(0.73), y, 28, "m4", "next", lambda: m.step(1), size=30)
        c.round(
            X(0.94),
            y,
            24,
            "m5",
            "repeat",
            lambda: a.flipset("repeat", (r + 1) % 3),
            bg=T.ACCENT_BOX if r else 0,
            fg=T.ACCENT if r else T.TEXT2,
            size=22,
        )
        if r == 2:
            c.text(X(0.94), y, "1", 9, "s", T.ACCENT, "m")
        y = 384 + oy
        mid = X(0.5)
        lab = "Headphones" if a.phones else "Speaker"
        w = int(gfx.width(lab, 14, "m")) + 128
        sw = 100 if on else 0
        z = mid - (w + sw) / 2
        r0 = (z + sw, y - 19, z + sw + w, y + 19)
        c.press(r0, "mv", a.show_hud, T.alpha(T.TEXT, 16), 19)
        c.icon(r0[0] + 22, y, "phones" if a.phones else "speaker", 19, T.TEXT2)
        c.text(r0[0] + 38, y, lab, 14, "m", T.TEXT2)
        c.text(r0[2] - 18, y, "Muted" if a.mix.mute else "%d%%" % a.mix.pct, 14, "m", T.ACCENT, "r")
        if on:
            c.press((z, y - 19, z + 90, y + 19), "ms", p.stop, T.alpha(T.TEXT, 16), 19)
            c.icon(z + 24, y, "stop", 20, T.TEXT)
            c.text(z + 40, y, "Stop", 14, "m", T.TEXT)


class Queue(Sheet):
    """The list of all songs."""

    def show(self):
        super().show()
        self.sc = Scroll()
        i = self.app.music.i if self.app.music.q else 0
        self.sc.y = max(0, i * 60 - 120)
        self.sc.max = 9e9

    def media(self):
        self.app.inval_over()

    def draw(self, c):
        a = self.app
        m = a.music
        self.scrim(c, 120)
        y0 = 70 + (1 - self.t) * 420
        xl = 0 if PORT else 150
        xr = W if PORT else W - 20
        y0 += 160 if PORT else 0
        r = (xl, y0, xr, H + 30)
        c.box(r, 28, T.alpha(T.CARD, 244))
        c.area((xl, y0, xr, H), "qb", pad=0)
        L = m.lib.tracks
        c.text(xl + 28, y0 + 34, "All songs", 18, "s")
        c.text(xl + 28 + gfx.width("All songs", 18, "s") + 12, y0 + 35, str(len(L)), 14, "m", T.TEXT2)
        c.round(xr - 34, y0 + 34, 20, "qx", "close", self.close, fg=T.TEXT2, size=20)
        v = (xl + 12, int(y0 + 62), xr - 12, H)
        c.within(v)
        if self.t < 1:
            self.sc.limit(len(L) * 60 + 20, v)
        else:
            c.scroll(v, self.sc, len(L) * 60 + 20)
        for i in range(max(0, int(self.sc.y // 60)), min(len(L), int((self.sc.y + v[3] - v[1]) // 60) + 1)):
            t = L[i]
            y = v[1] + i * 60 - self.sc.y
            on = m.playing() and m.cur is t
            c.press(
                (v[0], y + 2, v[2], y + 58),
                "q%d" % i,
                lambda t=t: m.start(t),
                T.ACCENT_BOX if on else 0,
                16,
                pad=0,
            )
            thumb(c, a, t, (v[0] + 10, int(y) + 9, v[0] + 52, int(y) + 51), 10)
            c.text(v[0] + 66, y + 20, t.title, 15, "m", T.ACCENT if on else T.TEXT, w=v[2] - v[0] - 136)
            c.text(v[0] + 66, y + 41, t.artist, 13, "r", T.TEXT2, w=v[2] - v[0] - 136)
            c.text(v[2] - 14, y + 30, hms(t.dur) if t.dur else "", 13, "r", T.TEXT2, "r")
        c.end()


class Radio(View, Hero):
    """The radio dial from 88 to 108 and the station buttons."""

    dock = False
    refresh = 0
    X0 = property(lambda self: 28 if PORT else 44)
    X1 = property(lambda self: W - self.X0)
    ST = [
        Track("radio", u, n, "%.1f FM" % f, 0, f)
        for f, n, u in hw.load_json(os.path.dirname(os.path.abspath(__file__)) + "/stations.json", [])
    ]

    def __init__(self, app):
        super().__init__(app)
        self.f = float(app.cfg["station"])
        self.drag = False
        self.sx = 0
        self.chips()

    def show(self):
        if self.app.player.kind == "radio" and self.app.player.item:
            self.f = self.app.player.item.key

    def media(self):
        if self.app.player.active and not self.drag:
            self.show()
        self.app.inval()

    def chips(self):
        self.pg = 0

    @classmethod
    def near(k, f, w=0.4):
        """The station at most w beside f."""
        m = min(k.ST, key=lambda t: abs(t.key - f), default=None)
        return m if m and abs(m.key - f) <= w + 1e-6 else None

    def on(self):
        return self.app.player.kind == "radio" and self.app.player.active

    @classmethod
    def tune(k, app, t, tries=0):
        """Play station t."""
        app.cfg["station"] = t.key
        t0 = mono()
        p = app.player

        def over(st):
            """A dropped stream is tried again a few times before giving up."""
            n = p.n
            k2 = 0 if mono() - t0 > 30 else tries + 1
            if p.why == "cut" and k2 < 5:
                p.state = "buffering"
                app.after(1 + 2 * k2, lambda: p.n == n and k.tune(app, t, k2))
            else:
                app.say("%s is not answering" % t.title)

        p.play(t, on_end=over)

    @classmethod
    def skip(k, app, d):
        """The next or previous station."""
        f = float(app.cfg["station"])
        L = k.ST
        if not L:
            return
        i = next((i for i, t in enumerate(L) if abs(t.key - f) < 0.05), 0)
        k.tune(app, L[(i + d) % len(L)])

    def play(self):
        t = self.near(self.f)
        self.f = t.key if t else self.f
        if t:
            self.tune(self.app, t)
        self.app.inval()

    def fine(self, d):
        """One step of 0.1 on the dial."""
        self.f = round(max(88, min(108, self.f + d * 0.1)), 1)
        t = self.near(self.f, 0.05)
        if t:
            self.tune(self.app, t)
        elif self.on():
            self.app.player.stop()
        self.app.inval()

    def slide(self, v, end):
        self.drag = not end
        self.f = round(88 + 20 * v, 1)
        if end:
            self.play()
        self.app.inval()

    def draw(self, c):
        a = self.app
        p = a.player
        t = self.near(self.f, 0.05)
        on = self.on() and not self.drag
        self.backdrop(c, 0xFF1F4A48)
        m = W / 2
        if PORT:
            c.lower(60)
        c.text(m, 96, "%.1f" % self.f, 84, "l", T.TEXT, "m", tab=True)
        c.text(
            m + gfx.width("000.0" if self.f >= 100 else "00.0", 84, "l") / 2 + 16, 114, "FM", 18, "m", T.TEXT2
        )
        c.text(m, 162, t.title if t else "No station here", 19, "m", T.TEXT if t else T.TEXT2, "m")
        st = {"playing": "On air", "buffering": "Tuning in…", "error": "Not answering"}.get(
            p.state if on else "", ""
        )
        if st:
            c.text(m, 186, st, 13, "m", T.OK if p.state == "playing" else T.TEXT2, "m")
        if PORT:
            c.lower(0)
            c.lower(100)
        x0, x1 = self.X0, self.X1
        F = lambda f: x0 + (f - 88) * (x1 - x0) / 20
        c.area(
            (x0 - 16, 204, x1 + 16, 276),
            "rd",
            slide=lambda x, y, end: self.slide(max(0, min(1, (x - x0) / (x1 - x0))), end),
            kind="slide",
            pad=2,
        )
        for i in range(81):
            f = 88 + i / 4
            big = i % 16 == 0
            mid = i % 4 == 0
            near = max(0, 1 - abs(f - self.f) / 3)
            c.fill(
                (
                    F(f) - 1,
                    232 - (12 if big else 8 if mid else 4),
                    F(f) + 1,
                    232 + (12 if big else 8 if mid else 4),
                ),
                T.mix(T.LINE, T.TEAL, near * 0.8),
            )
            if big:
                c.text(F(f), 262, "%d" % f, 12, "m", T.TEXT2, "m")
        [c.dot(F(q.key), 212, 2.5, T.TEAL if q is t else T.TEXT2) for q in self.ST]
        c.box((F(self.f) - 2, 206, F(self.f) + 2, 252), 2, T.TEAL)
        c.dot(F(self.f), 206, 6, T.TEAL)
        if PORT:
            c.lower(0)
            c.lower(130)
        y = 312
        for i, (ic, f) in enumerate(
            (
                ("back", lambda: self.fine(-1)),
                ("prev", lambda: self.skip(a, -1)),
                ("play", None),
                ("next", lambda: self.skip(a, 1)),
                ("fwd", lambda: self.fine(1)),
            )
        ):
            x = m + (i - 2) * (84 if PORT else 92)
            if i == 2:
                c.press(
                    (x - 40, y - 30, x + 40, y + 30),
                    "rp",
                    (p.stop if self.on() else self.play),
                    T.TEAL,
                    22 if self.on() else 30,
                )
                c.icon(x, y, "stop" if self.on() else "play", 32, T.TEAL_BOX)
            else:
                c.round(
                    x,
                    y,
                    26,
                    "r%d" % i,
                    ic,
                    f,
                    size=28 if i in (1, 3) else 22,
                    fg=T.TEXT if i in (1, 3) else T.TEXT2,
                )
        # station chips, eight to a page
        n = max(1, (len(self.ST) + 7) // 8)
        L = self.ST[self.pg * 8 : self.pg * 8 + 8]
        for i, q in enumerate(L):
            n4 = 2 if PORT else 4
            cw = (W - 56 - 6) / 2 if PORT else 169
            x = 28 + i % n4 * (cw + 6)
            yy = 354 + i // n4 * (48 if PORT else 43) + (20 if PORT else 0)
            r = (x, yy, x + cw, yy + 38)
            me = q is t
            c.press(
                r,
                "rs%d" % i,
                lambda q=q: self.tune(a, q),
                T.TEAL_BOX if me else T.alpha(T.TEXT, 14),
                19,
                pad=2,
            )
            c.text(x + cw / 2, yy + 19, q.title, 13, "m", T.TEAL if me else T.TEXT2, "m", w=cw - 19)
        c.round(
            *((m, 592) if PORT else (W - 40, 394)),
            22,
            "rm",
            "fwd",
            lambda: (setattr(self, "pg", (self.pg + 1) % n), a.inval()),
            bg=T.alpha(T.TEXT, 14),
            size=20,
        )
        if PORT:
            c.lower(0)
