"""The heart of the interface: screen, touch, scrolling, animation, timers and the shared bars.

Everything on the screen is drawn here, by one thread, in App.run(). Pages never draw by themselves: they
ask for it with app.inval() and get a draw(c) call with a Ctx to draw on.

Main classes:
  View      a page (Home, Music, Settings ...). Every page inherits from it.
  Overlay   something that lies over a page (Quick Settings, a question, the dim clock).
  Ctx       what draw(c) receives: drawing calls plus ready-made parts, and the touch areas of the page.
  App       the main loop. main.py makes one object of the subclass Tablet.
  Scroll    the position of a list.
  Keyboard  a full page for typing text.

Rectangles are always (left, top, right, bottom) in pixels. Colours are 0xAARRGGBB.
W, H, FULL and PORT are changed in every module that uses them when the tablet is turned (App.layout), so
read them inside draw() and do not keep copies.
"""

import os
import sys
import time
import struct
import select
import glob
import threading
import mmap
import ctypes
import heapq
import itertools
import queue
import traceback
import theme as T
import gfx
import hw
import chip
from time import monotonic as mono
from gfx import Surface, g

os.environ["TZ"] = "IST-5:30"
time.tzset()
# the last three change when the tablet is turned: see App.layout
W, H = T.W, T.H
FULL = (0, 0, W, H)
PORT = False


def inside(r, x, y, m=0):
    """True when the point x,y lies in rectangle r, or at most m pixels beside it."""
    return r[0] - m <= x < r[2] + m and r[1] - m <= y < r[3] + m


def union(a, b):
    """The smallest rectangle around a and b. None means empty."""
    if not a:
        return b
    return a if not b else (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


H24 = [False]


def clock12(t=None):
    """The time as text, like '1:05'. It follows the 24-hour setting in H24."""
    t = t or time.localtime()
    return "%d:%02d" % (t.tm_hour if H24[0] else t.tm_hour % 12 or 12, t.tm_min)


def zone(off):
    """Set the time zone of this process; off is in seconds east of UTC."""
    os.environ["TZ"] = "LOC%s%d:%02d" % ("-" if off >= 0 else "+", abs(off) // 3600, abs(off) // 60 % 60)
    time.tzset()


def hms(s):
    """Seconds as text: '3:07' or '1:02:33'."""
    s = int(max(0, s))
    return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else "%d:%02d" % (s // 60, s % 60)


class Region:
    """One touch area on the screen. Ctx.area() makes them again at every drawing."""

    __slots__ = ("r", "id", "tap", "slide", "long", "kind", "pad", "obj")


class Scroll:
    """How far a list is scrolled. It carries on by itself after a flick."""

    def __init__(self):
        self.f = 0
        self.v = 0
        self.max = 0
        self.r = None
        self.drag = False
        self.at = 0  # where it was when last drawn

    # whole pixels, so a drawn list can be moved instead of drawn again
    y = property(lambda self: round(self.f), lambda self, v: setattr(self, "f", v))

    def limit(self, content, r):
        """Tell the list how high its content is and which rectangle shows it."""
        self.r = r
        self.max = max(0, content - (r[3] - r[1]))
        self.f = max(0, min(self.max, self.f)) if not self.drag else self.f

    def step(self, dt):
        """Move on by dt seconds after a flick; False once it stands still."""
        if self.drag or abs(self.v) < 20:
            self.v = 0
            return False
        self.f += self.v * dt
        self.v *= max(0, 1 - 3.2 * dt)
        if self.f < 0 or self.f > self.max:
            self.f = max(0, min(self.max, self.f))
            self.v = 0
        return True


class View:
    """A page. Subclasses change the settings below and write draw(c).

    status, nav, dock   show the status bar, the navigation bar, the small player bar
    turnable            False: the page always lies down (video)
    refresh             seconds between two calls of tick(); 0 = never
    hole                part of the screen where the video layer shows through
    """

    turnable = True

    def turned(self):
        """The tablet was turned; W and H have new values."""
        pass

    status = True
    nav = True
    dock = True
    refresh = 0
    hole = None
    name = ""

    def __init__(self, app):
        self.app = app

    def draw(self, c):
        """Draw the whole page. Only the part that changed really reaches the picture (clip box)."""
        pass

    def show(self):
        """The page comes to the front."""
        pass

    def hide(self):
        """The page is left."""
        pass

    def back(self):
        """The Back button; return True when the page used it itself."""
        return False

    def tick(self):
        """Called every `refresh` seconds while the page is on the screen."""
        self.app.inval()

    def minute(self):
        """Called when the minute changes."""
        pass

    def awake(self):
        """True keeps the screen from going dark."""
        return False


class Ctx:
    """What a page draws with: the surface plus the touch areas it registers.

    Calls that are not defined here (box, text, icon, blit, ring, fill ...) go to the gfx.Surface.
    """

    def __init__(self, app, surf):
        self.app = app
        self.s = surf
        self.hits = []
        self.lim = None
        self.dy = 0

    def lower(self, dy):
        """Draw everything dy further down; 0 ends it."""
        self.dy = dy
        self.s = gfx.Shifted(self.s, dy) if dy else self.s.o

    def __getattr__(self, n):
        return getattr(self.s, n)

    def area(self, r, id, tap=None, slide=None, long=None, kind="tap", pad=4, obj=None):
        """Make rectangle r touchable and return True while a finger is on it.

        id     a name that stays the same between two drawings
        tap    called when it is tapped; long: when it is held
        slide  called with (x, y, end) while a finger moves, for kind="slide"
        pad    how many pixels beside it still count
        """
        if self.lim:
            r = (
                max(r[0], self.lim[0]),
                max(r[1], self.lim[1]),
                min(r[2], self.lim[2]),
                min(r[3], self.lim[3]),
            )
            if r[0] >= r[2] or r[1] >= r[3]:
                return False
        if self.dy:
            r = (r[0], r[1] + self.dy, r[2], r[3] + self.dy)
        q = Region()
        q.r = r
        q.id = id
        q.tap = tap
        q.slide = slide
        q.long = long
        q.kind = kind
        q.pad = pad
        q.obj = obj
        self.hits.append(q)
        return self.app.pressed == id

    def scroll(self, r, sc, content):
        """Make rectangle r scroll the list sc, whose whole content is `content` pixels high."""
        sc.limit(content, (r[0], r[1] + self.dy, r[2], r[3] + self.dy))
        sc.at = sc.y
        self.area(r, "scroll%d" % id(sc), kind="scroll", pad=0, obj=sc)

    def within(self, r):
        """Draw only inside r (for lists). end() must follow."""
        self.old = self.s.r
        a = self.old
        self.lim = r
        self.s.clip(
            (
                max(a[0], r[0]),
                max(a[1], r[1]),
                max(a[0], r[0], min(a[2], r[2])),
                max(a[1], r[1], min(a[3], r[3])),
            )
        )

    def end(self):
        """Ends within()."""
        self.lim = None
        self.s.clip(self.old)

    # --- components
    def card(self, r, c=T.CARD, rad=T.R_CARD):
        self.s.box(r, rad, c)

    def press(self, r, id, tap, c=T.CARD, rad=T.R_CARD, long=None, pad=4, ring=None):
        """A touchable rounded box that lights up under the finger."""
        on = self.area(r, id, tap, long=long, pad=pad)
        self.s.box(
            r,
            rad,
            T.mix(c, T.TEXT | 0xFF000000, 0.12) if on and c >> 24 else T.alpha(T.TEXT, 28) if on else c,
        )
        if ring:
            self.s.ring(r, rad, ring)
        return on

    def button(self, r, id, label, tap, icon=None, style="tonal", size=15):
        """A button with text, an icon or both. style: main, tonal, on, bad or plain."""
        bg, fg = {
            "main": (T.ACCENT, T.ON_ACCENT),
            "tonal": (T.HIGH, T.TEXT),
            "on": (T.ACCENT_BOX, T.ACCENT),
            "bad": (T.BAD_BOX, T.BAD),
            "plain": (0, T.ACCENT),
        }[style]
        self.press(r, id, tap, bg, (r[3] - r[1]) / 2)
        w = gfx.width(label, size, "m") if label else 0
        n = (22 if label else 0) + 6 if icon else 0
        x = (r[0] + r[2]) / 2 - (w + n) / 2
        m = (r[1] + r[3]) / 2
        if icon:
            self.s.icon(x + (10 if label else 3), m, icon, 20 if label else 24, fg)
        if label:
            self.s.text(x + n, m, label, size, "m", fg, w=r[2] - r[0] - n - 12)

    def round(self, x, y, rad, id, icon, tap, bg=0, fg=T.TEXT, size=24, long=None):
        """A round button with an icon; x,y is the middle and rad the radius."""
        self.press((x - rad, y - rad, x + rad, y + rad), id, tap, bg, rad, long=long)
        self.s.icon(x, y, icon, size, fg)

    def slider(self, r, id, v, slide, icon=None, label=None, c=T.ACCENT_BOX, fg=T.ACCENT, track=T.HIGH):
        """A thick pill to drag, v from 0 to 1. slide(value, end) is called while it moves."""
        self.area(
            r,
            id,
            slide=lambda x, y, end: slide(max(0, min(1, (x - r[0] - 16) / (r[2] - r[0] - 32))), end),
            kind="slide",
            pad=6,
        )
        h = r[3] - r[1]
        self.s.box(r, h / 2, track)
        x = r[0] + h + (r[2] - r[0] - h) * v
        self.s.box((r[0], r[1], x, r[3]), h / 2, c)
        m = (r[1] + r[3]) / 2
        self.s.box((x - h / 2 - 1.5, m - h * 0.22, x - h / 2 + 1.5, m + h * 0.22), 1.5, fg)
        if icon:
            self.s.icon(r[0] + h / 2 + 2, m, icon, 22, fg if v > 0.06 else T.TEXT2)
        if label:
            self.s.text(r[2] - 16, m, label, 14, "m", T.TEXT if v < 0.86 else fg, "r", tab=True)

    def seek(self, r, id, v, slide, fg=T.ACCENT, track=T.HIGHEST, hold=False, extra=None):
        """A thin line with a knob, for the position in a song. extra: a second, paler bar."""
        m = int((r[1] + r[3]) / 2)
        x0, x1 = r[0], r[2]
        self.area(
            r,
            id,
            slide=lambda x, y, end: slide(max(0, min(1, (x - x0) / (x1 - x0))), end),
            kind="slide",
            pad=8,
        )
        self.s.box((x0, m - 2, x1, m + 2), 2, track)
        if extra:
            self.s.box((x0, m - 2, x0 + (x1 - x0) * extra, m + 2), 2, T.mix(track, fg, 0.35))
        x = x0 + (x1 - x0) * v
        self.s.box((x0, m - 2, x, m + 2), 2, fg)
        self.s.dot(x, m, 9 if hold else 6, fg)

    def toggle(self, x, y, id, on, tap):
        """An on/off switch; x is its right edge and y its middle."""
        r = (x - 48, y - 14, x, y + 14)
        self.area(r, id, tap, pad=12)
        self.s.box(r, 14, T.ACCENT if on else T.HIGHEST)
        if not on:
            self.s.ring(r, 14, T.LINE)
        self.s.dot(x - 14 if on else x - 34, y, 10 if on else 7, T.ON_ACCENT if on else T.TEXT2)

    def chip(self, x, y, label, id, tap, on=False, h=32, size=14):
        """A small choice button as wide as its text. Returns the x where the next one can start."""
        w = int(gfx.width(label, size, "m")) + 28
        r = (x, y, x + w, y + h)
        self.press(r, id, tap, T.ACCENT_BOX if on else T.CARD, h / 2, ring=None if on else T.LINE)
        self.s.text(x + w / 2, y + h / 2, label, size, "m", T.ACCENT if on else T.TEXT2, "m")
        return x + w + 8

    def empty(self, icon, a, b="", y=220):
        """The big icon and text of a page that has nothing to show."""
        m = W / 2
        y += 100 if PORT else 0
        self.s.dot(m, y - 34, 34, T.CARD)
        self.s.icon(m, y - 34, icon, 32, T.TEXT2)
        self.s.text(m, y + 26, a, 18, "m", T.TEXT, "m", w=W - 60)
        for i, l in enumerate(gfx.wrap(b, 14, "r", min(560, W - 70), 3) if b else []):
            self.s.text(m, y + 54 + i * 21, l, 14, "r", T.TEXT2, "m")


class App:
    """The main loop and everything the pages share. main.Tablet adds the services (sound, weather, ...).

    Only the thread that runs run() may touch pages, timers or the screen. Other threads hand their results
    over with post(). Two pictures are kept: `under` is the page alone, `surf` is the page plus everything
    that lies over it. `dirty` and `udirty` are the rectangles that must be drawn again.
    """

    def __init__(self):
        self.cfg = hw.Settings()
        self.bl = hw.Backlight()
        self.mix = hw.Mixer()
        self.surf = Surface(W, H)  # the page with everything over it
        self.under = Surface(W, H)  # the page alone
        self.spare = Surface(W, H)  # the old page, while a new one slides in
        fd = os.open("/dev/graphics/fb0", os.O_RDWR)
        # two screens high: the visible one, and a hidden one below it that the 2D chip uses (chip.py)
        self.mm = mmap.mmap(fd, W * H * 8)
        self.fb = ctypes.addressof(ctypes.c_char.from_buffer(self.mm))
        self.stack = []
        self.over = []
        self.dirty = FULL  # must reach the screen again
        self.udirty = FULL  # must be drawn again in `under`
        self.pressed = None  # id of the touch area under the finger
        self.hits = []  # touch areas of what lies on top
        self.uhits = []  # touch areas of the page and the bars
        self.timers = []  # heap of [time, number, function]
        self.count = itertools.count()
        self.anims = []
        self.posts = queue.SimpleQueue()
        self.rp, self.wp = os.pipe()  # a byte in here wakes select() in run()
        os.set_blocking(self.rp, False)
        os.set_blocking(self.wp, False)
        self.chip = chip.Chip()
        self.roll = self.lazy = self.stale = None
        self.nbar = []
        self.rolled = self.painted = 0
        self.dozing = False
        self.catching = False
        self.pace = hw.Pace()
        self.pacing = False
        self.hurried = 0
        self.jobs = queue.SimpleQueue()
        self.net_jobs = queue.SimpleQueue()
        for q in (self.jobs, self.jobs, self.net_jobs, self.net_jobs):
            threading.Thread(target=self.worker, args=(q,), daemon=True).start()
        self.power = "on"  # on, dim (the dim clock) or off
        self.touched = mono()
        self.turn = self.want = 0  # which way up: quarter turns 0..3, now and wished for
        self.hud = 0
        self.hud_hold = False
        self.banner = None
        self.toast = None
        self.net = ("", b"", "")
        self.sig = 3
        self.weather = None
        self.bat = hw.battery()
        self.phones = hw.phones()
        self.trans = None
        self.lat = []  # seconds from touch to picture, for the measurements
        self.frames = []  # seconds for one paint()
        self.scrolls = set()
        self.player = None
        self.unread = 0
        self.minute = ""

    # --- helpers for views
    def post(self, f):
        """Run f in the main thread soon. The only call that other threads may use. The pipe wakes
        select().
        """
        self.posts.put(f)
        try:
            os.write(self.wp, b"x")
        except BlockingIOError:
            pass

    def bg(self, f, done=None, fail=None, net=False):
        """Run f() in a helper thread, then done(result) or fail(error) in the main thread.

        net=True: f may wait for the internet, so it uses other threads than reading the card.
        """
        (self.net_jobs if net else self.jobs).put((f, done, fail))

    def worker(self, jobs):
        """A helper thread: takes jobs from its queue for ever."""
        while True:
            f, done, fail = jobs.get()
            try:
                r = f()
                if done:
                    self.post(lambda done=done, r=r: done(r))
            except Exception as e:
                print("job", type(e).__name__, str(e)[:120], flush=True)
                if fail:
                    self.post(lambda fail=fail, e=e: fail(e))
            f = done = fail = r = None  # nothing is kept alive while waiting

    def after(self, sec, f):
        """Call f in sec seconds, once. Returns a token for cancel()."""
        t = [mono() + sec, next(self.count), f]
        heapq.heappush(self.timers, t)
        return t

    def cancel(self, t):
        if t:
            t[2] = None

    def anim(self, dur, step, end=None):
        """Call step(k) for dur seconds while k goes from 0 to 1 and slows down, then end()."""
        self.anims.append([mono(), dur, step, end])

    def inval(self, r=None):
        """The page must be drawn again, all of it or only rectangle r."""
        self.udirty = union(self.udirty, r or FULL)
        self.dirty = union(self.dirty, r or FULL)

    def inval_over(self, r=None):
        """Only what lies over the page must be drawn again."""
        self.dirty = union(self.dirty, r or FULL)

    @property
    def view(self):
        """The page on the screen."""
        return self.stack[-1]

    def keep(self, views):
        """Called before the pages of an app leave the screen; recents.Tasks fills it in."""
        pass

    def each_minute(self):
        """Called when the minute changes; main.Tablet fills it in."""
        pass

    def idle(self):
        """Nobody touched the tablet for a while."""
        if self.cfg["ambient"]:
            self.ambient()
        else:
            self.off()

    def open(self, v, root=False):
        """Show page v. root=True: directly above Home, so Back leads to Home."""
        old = self.stack[-1] if self.stack else None
        if old:
            old.hide()
        if root:
            self.keep(self.stack[1:])
            self.stack = self.stack[:1] if self.stack else []
        self.stack.append(v)
        self.enter(v, old, 1)

    def enter(self, v, old, way):
        """Put page v on the screen in place of old; way 1 slides up, -1 slides down."""
        self.close_over()
        self.pressed = None
        self.still()
        if self.power == "dim":
            self.power = "on"
            self.light()
            self.sensor()
        v.show()
        self.inval()
        if self.layout():
            pass
        elif old and not old.hole and not v.hole and self.power == "on" and not self.lazy:
            self.settle()
            self.trans = (mono(), way)
            self.spare.clip()
            self.spare.copy(self.surf)
        else:
            self.trans = None
        self.next_refresh = mono() + v.refresh

    def layout(self, force=False):
        """Which way up this page is drawn; full-screen video always lies down."""
        t = self.want if self.view.turnable else 0
        if t == self.turn and not force:
            return False
        self.turn = t
        p = t % 2 == 1
        w, h = (T.H, T.W) if p else (T.W, T.H)
        for m in list(sys.modules.values()):
            # `from core import *` gave every page module its own W, H, FULL and PORT
            if hasattr(m, "PORT") and hasattr(m, "FULL"):
                m.W, m.H, m.FULL, m.PORT = w, h, (0, 0, w, h), p
        for f in (self.surf, self.under, self.spare):
            f.shape(w, h)
        self.trans = None
        self.anims = []
        self.over = [o for o in self.over if isinstance(o, self.make_ambient) or getattr(o, "stay", 0)]
        self.still()
        self.let_go()
        self.lazy = self.stale = None
        self.dirty = self.udirty = FULL
        self.gone = True
        self.pressed = self.cur = None
        self.view.turned()
        return True

    def back(self):
        """The Back button: closes what lies on top, or goes one page back."""
        if self.over:
            if not self.over[-1].back():
                self.close_over()
            return
        if self.view.back():
            return
        if len(self.stack) > 1:
            if len(self.stack) == 2:
                self.keep(self.stack[1:])
            old = self.stack.pop()
            old.hide()
            self.enter(self.stack[-1], old, -1)

    def home(self):
        """The Home button."""
        self.close_over()
        if len(self.stack) > 1:
            self.keep(self.stack[1:])
            old = self.stack.pop()
            old.hide()
            self.stack = self.stack[:1]
            self.enter(self.stack[0], old, -1)
        elif self.view.back():
            pass

    def sheet(self, v):
        """Put the overlay v over the page."""
        self.over.append(v)
        v.app = self
        v.show()
        self.inval_over()

    def close_over(self, v=None):
        """Take away one overlay, or all of them."""
        for o in ([v] if v else self.over[:]):
            if o in self.over:
                self.over.remove(o)
                o.hide()
        self.inval()

    def say(self, text, sec=3):
        """Show a short message at the bottom."""
        self.toast = (text, mono() + sec)
        self.inval_over()
        self.after(sec + 0.05, self.inval_over)

    # --- drawing
    def bars(self, c):
        """Draw the status bar, the navigation bar and the small player bar."""
        v = self.view
        if self.docked():
            self.dock(c)
        self.place_video()
        if v.status:
            t = time.localtime()
            m = 14
            c.text(20, m, clock12(t), 14, "s", T.TEXT, tab=True)
            x = 24 + gfx.width(clock12(t), 14, "s") + 14
            if self.weather:
                c.icon(x + 8, m, self.weather[1], 18, T.TEXT2)
                c.text(x + 22, m, self.weather[0], 13, "m", T.TEXT2)
            x = W - 20
            p, ch = self.bat
            x -= c.text(x, m, "%d%%" % p, 13, "m", T.TEXT2, "r", tab=True)
            r = (x - 28, m - 6, x - 6, m + 6)
            c.ring(r, 3.5, T.TEXT2, 1)
            c.box((r[2] + 1, m - 2, r[2] + 3, m + 2), 1, T.TEXT2)
            w = (r[2] - r[0] - 4) * p / 100
            c.box(
                (r[0] + 2, m - 4, r[0] + 2 + max(2, w), m + 4),
                2,
                T.OK if ch else T.BAD if p <= 15 else T.TEXT,
            )
            if ch:
                c.icon(r[0] - 9, m, "bolt", 15, T.OK)
                x = r[0] - 18
            else:
                x = r[0]
            c.icon(
                x - 14,
                m,
                ("wifi1", "wifi2", "wifi")[self.sig - 1] if self.net[2] else "nowifi",
                19,
                T.TEXT if self.net[2] else T.TEXT2,
            )
            x -= 28
            if self.phones:
                c.icon(x - 10, m, "phones", 17, T.TEXT2)
                x -= 24
            if self.player and self.player.state == "playing":
                c.icon(x - 10, m, "music" if self.player.kind != "radio" else "radio", 16, T.TEXT2)
                x -= 24
            if self.unread:
                c.icon(x - 10, m, "chat", 16, T.OK)
                x -= 24
            c.area((0, 0, W, T.STATUS), "status", kind="shade", pad=0)
        if v.nav:
            y = H - T.NAV / 2
            c.fill((0, H - T.NAV, W, H), T.alpha(T.LOWEST, 150))
            for x, i, f, n in (
                (W / 2 - 150, "back", self.back, "nb"),
                (W / 2, "home", self.home, "nh"),
                (W / 2 + 150, "recents", self.recents, "nq"),
            ):
                if c.area((x - 62, H - T.NAV, x + 62, H), n, f, pad=0):
                    c.box((x - 38, y - 15, x + 38, y + 15), 15, T.alpha(T.TEXT, 30))
                c.icon(x, y, i, 22, T.TEXT2)

    def docked(self):
        """True while the small player bar is shown."""
        v = self.view
        return v.nav and v.dock and self.player is not None and self.player.active

    @property
    def bottom(self):
        """The y where page content must stop."""
        return H - T.NAV - (62 if self.docked() else 0)

    def shade(self):
        """Open Quick Settings."""
        self.sheet(self.make_shade())

    def paint(self):
        """Bring what changed to the screen. Returns True while a page change is still moving.

        There are three ways, the cheapest first: the 2D chip moves a scrolled list (slide), the page goes
        straight to the screen (plain), or page and overlays are put together in `surf` first.
        """
        now = mono()
        v = self.view
        anim = False
        roll, self.roll = self.roll, None
        if roll and roll.y != roll.at:
            if self.slide(roll, now):
                self.painted = now
                self.frames.append(mono() - now)
                del self.frames[:-200]
                return False
            self.inval(roll.r)
        elif roll:  # not moved by a whole pixel yet
            self.painted = now
        if self.trans:
            k = (now - self.trans[0]) / (0.24 * T.SPEED)
            if k >= 1:
                self.trans = None
                self.dirty = FULL
            else:
                anim = True
                self.dirty = FULL
        if not self.dirty:
            return anim
        if self.lazy:
            self.inval(self.lazy)
            self.lazy = None
        r = tuple(int(a) for a in self.dirty)
        self.dirty = None
        self.painted = now
        if self.udirty:
            u = tuple(int(a) for a in self.udirty)
            self.udirty = None
            self.under_draw(u)
        if self.toast and self.toast[1] <= now:
            self.toast = None
        if self.plain(now):  # straight to the screen
            self.hits = self.uhits
            self.top = []
            self.stale = union(self.stale, r)
            g.g_present(self.fb, self.under.p, *r, self.turn, self.bl.soft)
            self.frames.append(mono() - now)
            if self.frames[-1] > 0.4:
                print("slow draw %.2f s" % self.frames[-1], type(v).__name__, flush=True)
            del self.frames[:-200]
            return anim
        self.settle()
        f = self.surf
        f.clip(r)
        if self.trans:
            k = 1 - (1 - (now - self.trans[0]) / (0.24 * T.SPEED)) ** 3
            f.copy(self.spare)
            f.blit(self.under, 0, int((1 - k) * 26 * self.trans[1]), al=int(k * 255))
        else:
            f.copy(self.under)
        self.hits = self.uhits
        for o in self.over:
            c = Ctx(self, f)
            o.draw(c)
            self.hits = c.hits
        c = Ctx(self, f)
        extra = []
        if self.hud > now or self.hud_hold:
            self.draw_hud(c)
            extra += c.hits
        if self.banner:
            c.hits = []
            self.banner.draw(c)
            extra += c.hits
        self.top = extra
        if self.toast:
            if self.toast[1] > now:
                tx = gfx.fit(self.toast[0], 14, "m", W - 60)
                w = gfx.width(tx, 14, "m") + 40
                y = H - T.NAV - 52
                c.box((W / 2 - w / 2, y, W / 2 + w / 2, y + 38), 19, T.HIGHEST)
                c.text(W / 2, y + 19, tx, 14, "m", T.TEXT, "m")
            else:
                self.toast = None
        g.g_present(self.fb, f.p, *f.r, self.turn, self.bl.soft)
        self.frames.append(mono() - now)
        if self.frames[-1] > 0.4:
            print("slow draw %.2f s" % self.frames[-1], type(self.view).__name__, flush=True)
        del self.frames[:-200]
        return anim

    # --- floating volume bar
    HUD = property(lambda self: (W - 76, 96, W - 24, 372))

    def volume(self, d=None, to=None):
        """Louder or quieter by d percent, or set to `to` percent, and show the bar."""
        self.mix.set(self.mix.pct + d if to is None else to)
        self.cfg["volume"] = self.mix.pct
        self.show_hud()
        if self.player and self.player.state != "playing" and to is None:
            self.player.tick()

    def show_hud(self):
        self.hud = mono() + 2.5
        self.inval()
        self.inval_over()
        self.after(2.55, self.inval_over)

    def mute(self):
        self.mix.mute = not self.mix.mute
        self.mix.apply()
        self.inval()

    def draw_hud(self, c):
        x0, y0, x1, y1 = self.HUD
        p = 0 if self.mix.mute else self.mix.pct / 100
        c.box((x0 - 6, y0 - 6, x1 + 6, y1 + 6), 30, T.CARD)
        c.ring((x0 - 6, y0 - 6, x1 + 6, y1 + 6), 30, T.LINE)
        b = (x0, y0 + 34, x1, y1 - 52)
        h = b[3] - b[1]
        c.text(
            (x0 + x1) / 2, y0 + 16, str(0 if self.mix.mute else self.mix.pct), 14, "s", T.TEXT, "m", tab=True
        )
        c.box(b, 20, T.HIGH)
        y = b[3] - 40 - (h - 40) * p
        c.box((x0, y, x1, b[3]), 20, T.ACCENT_BOX)
        c.box((x0 + 17, y + 18, x1 - 17, y + 21), 1.5, T.ACCENT)

        def slide(x, y, end):
            self.volume(to=round(max(0, min(1, (b[3] - 20 - y) / (h - 40))) * 100))
            self.hud_hold = not end

        c.area(b, "hudv", slide=slide, kind="slide", pad=8)
        c.round(
            (x0 + x1) // 2,
            y1 - 24,
            22,
            "hudm",
            "mute" if p == 0 else "phones" if self.phones else "vol",
            lambda: (self.mute(), self.show_hud()),
            fg=T.ACCENT,
        )

    # --- screen on, dim clock, off
    def light(self):
        """Switch the backlight on. If the kernel never reports the screen as back, carry on after 2.5 s."""
        if not self.bl.ready:
            self.after(2.5, lambda k=self.bl.turn: self.bl.back(k, self.inval))
        self.bl.power(True)
        self.bl.set(self.cfg["bright"])

    def wake(self):
        """Screen on, from the dim clock or from off."""
        self.touched = mono()
        self.hurry()
        if self.nap:
            self.nap.screen(True)
        if self.power != "on":
            self.power = "on"
            self.close_over()
            self.after(0.02, self.light)
            self.sensor()

    def doze(self, sec, was):
        """The screen lit up by itself: dark again soon if nobody touches it."""
        if was != "on":
            self.dozing = True  # a slideshow or film does not hold it open
        t = self.touched
        if was != "on":
            self.after(sec, lambda: self.power == "on" and self.touched == t and self.idle())

    def still(self):
        """Every list stops where it is."""
        for q in self.scrolls:
            q.v = 0
        self.scrolls.clear()
        self.roll = None

    def let_go(self):
        """Forget a finger that is still down: its finger-up may never come."""
        self.hud_hold = False
        q = getattr(self, "sc", None)
        if q:
            q.drag = False

    def off(self):
        """Lock: the screen goes dark and touches are ignored. Deep sleep (nap.py) may follow."""
        self.still()
        self.let_go()
        if not self.working():
            self.pace.set(False)
        self.close_over()
        self.power = "off"
        ctypes.memset(self.fb, 0, 800 * 480 * 4)  # black, so the old picture does not flash up later
        self.bl.power(False, lambda: self.post(self.inval))
        self.cfg.flush(True)
        self.sensor()
        if self.nap:
            self.nap.screen(False)

    nap = None

    def slept(self, sec, n):
        """After deep sleep: everything that was waiting moves up by the time slept.

        n: only timers made before number n were waiting.
        """
        for t in self.timers:
            if t[1] < n:
                t[0] -= sec
        heapq.heapify(self.timers)
        self.minute = ""

    def sensor(self):
        """The motion sensor is read only while the screen is on: nobody sees how a dark tablet is held."""
        t = getattr(self, "tilt", None)
        if t:
            (t.on.set if self.cfg["rotate"] and self.power == "on" else t.on.clear)()

    def ambient(self):
        """Show the dim clock."""
        self.power = "dim"
        self.dim_at = mono()
        self.sensor()
        self.close_over()
        self.sheet(self.make_ambient())
        self.bl.set(min(12, self.cfg["bright"]))

    def key(self, c, v):
        """A side button. c is the Linux key code, v is 1 down, 0 up, 2 repeat.

        116 lock, 114/115 volume, 102 home, 158 back.
        """
        if c == 116:
            # this worn button sends one press as up to four, so only the first after a quiet moment counts
            q = mono() - self.pk
            self.pk = mono()
            if self.nap:
                self.nap.stir.set()
            if v != 1 or q < 0.6:
                return
            self.dozing = False
            if self.over and hasattr(self.over[-1], "key"):
                self.over[-1].key(c)
                return
            if self.power != "on":
                self.wake()
            else:  # always fully off, to save the battery; the dim clock is for when the tablet is left alone
                self.off()
            return
        if not v:
            return
        self.dozing = False
        if self.over and hasattr(self.over[-1], "key"):
            if v == 1:
                self.over[-1].key(c)
            return
        # any button wakes it, in case the lock button does not register (114 and 115 are the volume keys)
        if self.power == "off" or self.power == "dim" and c not in (114, 115):
            if v == 1:
                self.wake()
            return
        self.touched = mono()
        if v == 1:
            print("key", c, flush=True)
        if c in (114, 115):
            self.volkey = mono()
            self.volume(5 if c == 115 else -5)
        elif v == 1 and c in (102, 158):
            # the volume key can brush past these two on the way, so wait a moment and see
            t = mono()
            f = self.home if c == 102 else self.back
            self.after(0.35, lambda: abs(getattr(self, "volkey", -9) - t) > 0.7 and f())

    # --- touch
    def find(self, x, y, kinds=None):
        """The touch area at x,y, or the nearest one within its pad. Areas drawn last come first.

        kinds: look only for areas of these kinds.
        """
        for L in (self.top, self.hits):
            best = None
            bd = 99
            for q in reversed(L):
                if kinds and q.kind not in kinds:
                    continue
                if not kinds and q.kind == "scroll":
                    continue
                d = max(q.r[0] - x, x - q.r[2] + 1, q.r[1] - y, y - q.r[3] + 1, 0)
                if d <= q.pad and d < bd:
                    best = q
                    bd = d
                if d == 0 and best is q:
                    return q
            if best:
                return best

    def hurry(self):
        """Full speed now, slower again after a few quiet seconds."""
        self.pace.set(True)
        self.hurried = mono()
        if not self.pacing:
            self.pacing = True
            self.after(6, self.calm)

    def calm(self):
        """Slow the processor down again when nothing needs it."""
        self.pacing = False
        q = self.power == "on" and mono() - self.hurried < 5.5 or self.working()
        if q:
            self.pacing = True
            self.after(3, self.calm)
        else:
            self.pace.set(False)

    def working(self):
        """True when something needs the full speed."""
        return False

    def touch(self, ev, x, y, t):
        """One finger event: down, move or up at x,y; t is the time from the touch driver.

        What the finger is doing is kept in self.grab: "slide" moves a slider, "scroll" a list, "shade" pulls
        Quick Settings down, "none" is a swipe that was used up. None is a tap that is not finished yet.
        """
        if ev != "move":
            self.hurry()
        t0 = self.turn
        # from the glass to the picture, which may be turned
        if t0 == 0:
            x, y = (x, y)
        elif t0 == 1:
            x, y = (479 - y, x)
        else:
            x, y = (799 - x, 479 - y) if t0 == 2 else (y, 799 - x)
        now = mono()
        if ev == "down":
            self.gone = self.dozing = False
            self.sx, self.sy = x, y
            self.grab = None
            self.hist = [(t, x, y)]
            self.long = None
            # only the buttons wake a locked screen, so it stays off in a bag
            if self.power == "off":
                self.gone = True
                return
            if self.power == "dim" and not (self.over and self.over[-1].touchable and self.find(x, y)):
                self.wake()
                self.gone = True
                return
            self.touched = now
            q = self.find(x, y)
            self.cur = q
            sc = self.find(x, y, ("scroll",))
            self.sc = sc.obj if sc else None
            flying = self.sc and abs(self.sc.v) > 60
            self.still()
            # a touch stops a moving list and nothing else
            if flying:
                self.cur = q = None
            if q and q.kind == "slide":
                self.grab = "slide"
                q.slide(x, y, False)
            elif q and q.id:
                self.pressed = q.id
                self.redraw(q)
                if q.long:
                    self.long = self.after(0.5, lambda: self.held(q))
        elif ev == "move" and not self.gone:
            self.touched = now
            self.hist.append((t, x, y))
            del self.hist[:-6]
            dx, dy = x - self.sx, y - self.sy
            if self.grab == "slide":
                self.cur.slide(x, y, False)
            elif self.grab == "scroll":
                self.sc.y = self.sy0 - dy
                self.sc.y = max(-40, min(self.sc.max + 40, self.sc.y))
                self.moved(self.sc)
            elif self.grab == "shade":
                if self.over and hasattr(self.over[-1], "pull"):
                    self.over[-1].pull(y)
            elif max(abs(dx), abs(dy)) > 10:
                was, self.pressed = self.pressed, None
                self.cancel(self.long)
                if was and self.cur:
                    self.redraw(self.cur)
                if (
                    self.sy < 34
                    and dy > 0
                    and not self.over
                    and self.view.status is not None
                    and self.power == "on"
                ):
                    self.shade()
                    self.grab = "shade"
                    self.over[-1].pull(y)
                    self.cur = None
                elif self.sc and abs(dy) > abs(dx) and self.sc.max:
                    self.grab = "scroll"
                    self.sy0 = self.sc.y + dy
                    self.sc.drag = True
                    self.cur = None
                else:
                    top = self.over[-1] if self.over else self.view
                    f = getattr(top, "swipe", None)
                    self.grab = "none"
                    if f and f(dx, dy, self.sx, self.sy):
                        self.cur = None
                    elif self.cur and not inside(self.cur.r, x, y, 16):
                        self.cur = None
                    elif self.cur:
                        self.grab = None
                        self.pressed = self.cur.id
                        self.sx, self.sy = x, y
                        self.redraw(self.cur)
        elif ev == "up":
            if self.gone:
                return
            q = self.cur
            self.cancel(self.long)
            g0 = self.grab
            self.grab = None
            if g0 == "slide":
                q.slide(x, y, True)
            elif g0 == "scroll":
                self.sc.drag = False
                a = self.hist[0]
                dt = t - a[0]
                v = -(y - a[2]) / dt if dt > 0.01 else 0
                self.sc.v = max(-2600, min(2600, v)) if mono() - self.touched < 0.1 else 0
                self.sc.y = max(0, min(self.sc.max, self.sc.y))
                self.moved(self.sc)
                self.scrolls.add(self.sc)
            elif g0 == "shade":
                if self.over and hasattr(self.over[-1], "pull"):
                    self.over[-1].release(y)
            elif q and self.pressed:
                self.pressed = None
                self.redraw(q)
                if q.kind == "shade":
                    self.shade()
                elif q.tap:
                    q.tap()
            self.pressed = None
            self.cur = None

    def held(self, q):
        """A finger stayed on q for half a second."""
        if self.pressed == q.id:
            self.pressed = None
            self.cur = None
            self.redraw(q)
            q.long()

    def redraw(self, q):
        """Draw one touch area again, because it lights up or goes dark."""
        r = (q.r[0] - 3, q.r[1] - 3, q.r[2] + 3, q.r[3] + 3)
        (self.inval_over if self.over or q in self.top else self.inval)(r)

    def moved(self, sc):
        """A list was scrolled. The newest position is used at the next paint()."""
        if self.over:
            self.inval_over(sc.r)
        elif self.roll in (None, sc):
            self.roll = sc
        else:
            self.inval(sc.r)

    # --- moving a list: the 2D chip moves what is on the screen, and only the new strip is drawn
    def settle(self):
        """`surf` gets what plain() put directly on the screen from `under`."""
        if self.stale:
            self.surf.clip(self.stale)
            self.surf.copy(self.under)
            self.stale = None

    def whole(self):
        """Make `under` complete again: slide() draws only the new strip of a list into it."""
        if self.lazy:
            self.under_draw(tuple(int(a) for a in self.lazy))
            self.stale = union(self.stale, self.lazy)
            self.lazy = None

    def under_draw(self, u):
        """Draw rectangle u of the page and the bars into `under`."""
        v = self.view
        q = self.under
        q.clip(u)
        q.clear(u, T.CANVAS)
        c = Ctx(self, q)
        if v.hole:
            q.clear(v.hole, 0)
        v.draw(c)
        n = len(c.hits)
        self.bars(c)
        self.uhits = c.hits
        self.nbar = c.hits[n:]

    def plain(self, now):
        """True when nothing lies over the page."""
        return not (self.trans or self.over or self.hud > now or self.hud_hold or self.banner or self.toast)

    def slide(self, sc, now):
        """Move a scrolled list with the 2D chip and draw only the strip that came into view.

        Returns False when that is not possible; then the list is drawn the usual way. `under` gets only
        the new strip, so self.lazy remembers which part of it is out of date.
        """
        d = sc.y - sc.at
        v = self.view
        if (
            self.chip.fd is None
            or self.dirty
            or self.udirty
            or v.hole
            or self.bl.soft < 255
            or not sc.r
            or not self.plain(now)
            or not any(q.obj is sc for q in self.uhits)
        ):
            return False
        x0, y0, x1, y1 = (int(a) for a in sc.r)
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        if abs(d) > (y1 - y0) * 0.7 or x0 >= x1:
            return False
        u = (x0, y1 - d, x1, y1) if d > 0 else (x0, y0, x1, y0 - d)
        was = (sc.r, sc.max, sc.y)
        q = self.under
        q.clip(u)
        q.clear(u, T.CANVAS)
        c = Ctx(self, q)
        self.lazy = union(self.lazy, (x0, y0, x1, y1))
        v.draw(c)
        if (sc.r, sc.max, sc.y) != was:
            return False
        r, dx, dy = {
            0: ((x0, y0, x1, y1), 0, -d),
            1: ((y0, 480 - x1, y1, 480 - x0), -d, 0),
            2: ((800 - x1, 480 - y1, 800 - x0, 480 - y0), 0, d),
            3: ((800 - y1, x0, 800 - y0, x1), d, 0),
        }[self.turn]
        if not self.chip.move(r, dx, dy):
            return False
        g.g_present(self.fb, q.p, *u, self.turn, 255)
        self.uhits = self.hits = c.hits + self.nbar
        self.rolled = now
        if not self.catching:
            self.catching = True
            self.after(0.35, self.catch)
        return True

    def catch(self):
        """The list has come to rest: draw it once completely."""
        if self.lazy and (mono() - self.rolled < 0.3 or self.scrolls):
            self.after(0.35, self.catch)
            return
        self.catching = False
        if self.lazy:
            self.inval(self.lazy)

    # --- main loop
    def devices(self):
        """Find the touch screen and the buttons by the names of their drivers. Waits for the touch screen."""
        self.tf = None
        self.kf = []
        while self.tf is None:
            for q in sorted(glob.glob("/sys/class/input/event*")):
                n = hw.rd(q + "/device/name")
                f = "/dev/input/" + os.path.basename(q)
                if n.startswith("ft5x") and self.tf is None:
                    self.tf = os.open(f, os.O_RDONLY | os.O_NONBLOCK)
                elif n in ("adc_keypad", "axp20-supplyer", "key_input") and len(self.kf) < 3:
                    self.kf.append(os.open(f, os.O_RDONLY | os.O_NONBLOCK))
            if self.tf is None:
                time.sleep(1)

    @staticmethod
    def events(fd):
        """Read the waiting input events: yields (time, type, code, value).

        One event is 16 bytes on a 32-bit kernel. On a 64-bit kernel it is 24 bytes.
        """
        try:
            data = os.read(fd, 16 * 64)
        except BlockingIOError:
            return
        for o in range(0, len(data) // 16 * 16, 16):
            a, b, t, c, v = struct.unpack_from("<IIHHi", data, o)
            yield a + b / 1e6, t, c, v

    def run(self):
        """The main loop. One round: wait, handle posts, keys, touch, timers and animations, then paint.

        It sleeps in select() until something happens, so a tablet that shows a still page uses almost no
        processor time.
        """
        self.devices()
        self.light()
        self.pk = 0
        x = y = 0
        down = busy = dark = False
        self.top = []
        last = mono()
        self.next_refresh = last + 1
        sync = last
        while True:
            # sleep until the next minute, or until something is due
            now = mono()
            wait = 60.02 - time.time() % 60
            if self.cfg.t:
                wait = min(wait, max(0, self.cfg.t - now) + 0.01)
            if self.timers:
                wait = min(wait, max(0, self.timers[0][0] - now))
            if self.power == "on":
                if self.view.refresh:
                    wait = min(wait, max(0, self.next_refresh - now))
                if self.trans:
                    wait = 0
                if self.cfg["timeout"]:
                    wait = min(wait, max(0.05, self.touched + self.cfg["timeout"] - now + 0.05))
            # touches made in the dark do not count
            if self.power != "off" and dark:
                list(self.events(self.tf))
                down = busy = False
            dark = self.power == "off"
            if self.anims or ((self.dirty or self.roll) and self.power != "off"):
                wait = 0
            elif not self.posts.empty():
                wait = 0
            elif self.scrolls:  # the screen shows 60 pictures a second, more would be wasted
                wait = min(wait, max(0, self.painted + 0.0155 - now))
            ready = select.select(([] if dark else [self.tf]) + [self.rp] + self.kf, [], [], wait)[0]
            now = mono()
            t0 = None
            try:
                if self.rp in ready:
                    try:
                        os.read(self.rp, 4096)
                    except BlockingIOError:
                        pass
                while not self.posts.empty():
                    self.posts.get()()
                for k in self.kf:
                    if k in ready:
                        [self.key(c, v) for _, t, c, v in self.events(k) if t == 1]
                if self.tf in ready:
                    move = None
                    # type 3 is a position (53 = x, 54 = y), type 1 a key (330 = finger on the glass), and
                    # type 0 says that one complete report is there. Moves are collected: only the last
                    # counts.
                    for tm, t, c, v in self.events(self.tf):
                        if t == 3 and c == 53:
                            x = v
                        elif t == 3 and c == 54:
                            y = v
                        elif t == 1 and c == 330:
                            down = bool(v)
                        elif t == 0:
                            if down and not busy:
                                busy = True
                                t0 = tm
                                self.touch("down", x, y, tm)
                            elif down:
                                move = (x, y, tm)
                            elif busy:
                                if move:
                                    self.touch("move", *move)
                                    move = None
                                busy = False
                                self.touch("up", x, y, tm)
                    if move:
                        self.touch("move", *move)
                while self.timers and self.timers[0][0] <= now:
                    f = heapq.heappop(self.timers)[2]
                    if f:
                        f()
                for a in self.anims[:]:
                    k = min(1, (now - a[0]) / a[1])
                    if k >= 1:
                        self.anims.remove(a)
                    try:
                        a[2](1 - (1 - k) ** 3)
                    except Exception:
                        if a in self.anims:
                            self.anims.remove(a)
                        raise
                    if k >= 1 and a[3]:
                        a[3]()
                dt = min(0.05, now - last)
                last = now
                for sc in list(self.scrolls):
                    if sc.step(dt):
                        self.moved(sc)
                    else:
                        self.scrolls.discard(sc)
                m = time.strftime("%H%M")
                if m != self.minute:
                    self.minute = m
                    self.each_minute()
                    if self.view.status:
                        self.inval((0, 0, W, T.STATUS))
                    self.view.minute()
                    for o in self.over:
                        o.minute()
                if self.view.refresh and now >= self.next_refresh and self.power == "on":
                    self.next_refresh = now + self.view.refresh
                    self.view.tick()
                if self.power == "on" and not self.dozing and self.view.awake():
                    self.touched = now
                # busy: something may be lying on the glass
                if (
                    self.power == "on"
                    and self.cfg["timeout"]
                    and now - self.touched > self.cfg["timeout"] * (3 if busy else 1)
                ):
                    self.idle()
                self.cfg.flush()
                if self.power == "off":
                    continue
                self.paint()
                if t0 is not None:
                    self.lat.append(mono() - t0)
                    del self.lat[:-100]
            except Exception:
                # first try the Home page, then let the start script take over
                traceback.print_exc()
                sys.stderr.flush()
                n = mono()
                self.errors = getattr(self, "errors", 0) + 1 if n - getattr(self, "err_at", -99) < 60 else 1
                self.err_at = n
                self.inval()
                time.sleep(0.05)
                if self.errors == 3:
                    self.close_over()
                    self.anims = []
                    self.trans = None
                    self.stack = self.stack[:1]
                    self.inval()
                elif self.errors > 8:
                    self.leaving()
                    sys.exit(3)


class Overlay:
    """Something that lies over a page and gets the touches first. stay=True: turning does not close it."""

    touchable = True

    def show(self):
        pass

    def hide(self):
        pass

    def back(self):
        return False

    def minute(self):
        pass


class Keyboard(View):
    """A full page for typing: a field on top, keys below. done(text) is called with the result.

    hide: show dots at first. private: never keep a small picture of this page for the open apps.
    """

    nav = False
    private = False
    ROWS = {
        "abc": ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"),
        "sym": ("1234567890", "!@#$%^&*()", "-_=+[]{}\\|", ";:'\",.<>/?`~"),
    }

    def __init__(
        self, app, title, text="", done=None, hint="", label="Done", hide=False, maxlen=300, private=False
    ):
        super().__init__(app)
        self.private = private
        self.t = title
        self.x = text
        self.done = done
        self.hint = hint
        self.label = label
        self.secret = hide
        self.hid = hide
        self.max = maxlen
        self.shift = False
        self.mode = "abc"
        self.rep = None

    def type(self, c):
        if len(self.x) < self.max:
            self.x += c
        if self.shift:
            self.shift = False
            self.app.inval()
        else:
            self.app.inval((0, 28, W, 130))

    def erase(self):
        self.x = self.x[:-1]
        self.app.inval((0, 28, W, 130))

    def wipe(self):
        self.x = ""
        self.app.inval((0, 28, W, 130))

    def set(self, **k):
        """Change some fields (mode, shift, hid) and draw again."""
        self.__dict__.update(k)
        self.app.inval()

    def go(self):
        v = self.x.strip()
        if v:
            self.app.back()
            self.done(v)

    def draw(self, c):
        c.round(36, 56, 22, "kc", "close", self.app.back)
        c.text(72, 56, self.t, 17, "m", w=W - 280)
        c.button((W - 132, 36, W - 16, 76), "kd", self.label, self.go, style="main")
        c.box((16, 88, W - 16, 136), 16, T.CARD)
        c.ring((16, 88, W - 16, 136), 16, T.ACCENT_BOX)
        t = "•" * len(self.x) if self.hid else self.x
        sz = 18
        w = W - (110 if self.secret else 70)
        y = 112
        while t and gfx.width(t, sz) > w:
            t = t[1:]
        a = 34 + (c.text(34, y, t, sz) if t else c.text(34, y, self.hint, sz, c=T.TEXT2) * 0)
        c.box((a, y - 12, a + 2, y + 12), 1, T.ACCENT)
        if self.secret:
            c.round(
                W - 42,
                y,
                20,
                "ks",
                "lock" if self.hid else "tick",
                lambda: self.set(hid=not self.hid),
                fg=T.TEXT2,
                size=20,
            )
        kw, kh = (47, 66) if PORT else (76, 62)
        top = H - 5 * kh - (20 if PORT else 14)
        c.fill((0, top - 8, W, H), T.LOWEST)
        X = lambda x: W / 2 + (x - 400) * kw / 76

        def key(r, id, tap, label=None, icon=None, bg=T.CARD, fg=T.TEXT, size=21, long=None):
            on = c.area((r[0] - 3, r[1] - 3, r[2] + 3, r[3] + 3), id, tap, long=long, pad=6)
            c.box(r, 12, T.ACCENT_BOX if on else bg)
            x, m = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
            if icon:
                c.icon(x, m, icon, 24, fg)
            else:
                c.text(x, m, label, size, "m", fg, "m")

        for i, row in enumerate(self.ROWS[self.mode]):
            n = len(row)
            y = top + i * kh
            k = min(kw, (W - 8) / n)
            x0 = (W - n * k) / 2
            for j, ch in enumerate(row):
                ch = ch.upper() if self.shift and self.mode == "abc" else ch
                x = x0 + j * k
                g2 = 2 if PORT else 3
                key(
                    (x + g2, y + 3, x + k - g2, y + kh - 3),
                    "k" + ch,
                    lambda ch=ch: self.type(ch),
                    ch,
                    bg=T.LOW if i == 0 and self.mode == "abc" else T.CARD,
                )
        y = top + 3 * kh
        if self.mode == "abc":
            key(
                (X(23), y + 3, X(131), y + kh - 3),
                "kS",
                lambda: self.set(shift=not self.shift),
                icon="shift",
                bg=T.ACCENT_BOX if self.shift else T.HIGH,
                fg=T.ACCENT if self.shift else T.TEXT,
            )
            key((X(669), y + 3, X(777), y + kh - 3), "kB", self.erase, icon="bksp", bg=T.HIGH, long=self.wipe)
        y = top + 4 * kh
        key(
            (X(23), y + 3, X(149), y + kh + 3),
            "kM",
            lambda: self.set(mode="sym" if self.mode == "abc" else "abc"),
            "?123" if self.mode == "abc" else "ABC",
            bg=T.HIGH,
            size=16,
        )
        key((X(155), y + 3, X(225), y + kh + 3), "k,", lambda: self.type(","), ",")
        key((X(231), y + 3, X(569), y + kh + 3), "k ", lambda: self.type(" "), "space", fg=T.TEXT2, size=14)
        key((X(575), y + 3, X(645), y + kh + 3), "k.", lambda: self.type("."), ".")
        key(
            (X(651), y + 3, X(777), y + kh + 3),
            "kB2" if self.mode == "sym" else "kE",
            self.erase if self.mode == "sym" else self.go,
            icon="bksp" if self.mode == "sym" else "tick",
            bg=T.HIGH if self.mode == "sym" else T.ACCENT_BOX,
            fg=T.TEXT if self.mode == "sym" else T.ACCENT,
        )
