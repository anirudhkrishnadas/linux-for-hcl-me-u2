"""Alarms, timer and stopwatch.

They ring while the screen is off, and also from deep sleep, but not while the tablet is turned off.
"""

import time
import theme as T
import gfx
import hw
from core import *
from home import Sheet

DAYS = "Mon Tue Wed Thu Fri Sat Sun".split()


def at(h, m):
    """The time as text, like '7:05 AM'."""
    return "%d:%02d %s" % (h % 12 or 12, m, "AM" if h < 12 else "PM")


def days(d):
    """Days of the week as text; 0 is Monday."""
    if not d:
        return "Once"
    if len(d) == 7:
        return "Every day"
    if d == [0, 1, 2, 3, 4]:
        return "Monday to Friday"
    return "Weekend" if d == [5, 6] else ", ".join(DAYS[i] for i in d)


class Alarms:
    """Alarms, timer, snoozes and stopwatch. Times to go use mono(), so setting the clock does not matter.

    a       list of {h, m, d: days, on}
    end     when the timer ends; left: seconds left while it is paused
    naps    snoozes as [time, title, text]
    """

    # timer and snoozes are kept too, so a restart does not lose them
    F = "/etc/hcl-alarms.json"
    G = "/etc/hcl-timers.json"

    def __init__(self, app):
        self.app = app
        self.a = hw.load_json(self.F, [])
        self.end = 0
        self.left = 0
        self.total = 0
        self.tok = None
        self.sw0 = 0
        self.sw = 0
        self.seen = 0
        self.rung = {}
        self.queue = []
        self.naps = []
        v = hw.load_json(self.G, {})
        now = time.time()
        try:
            if v.get("timer") and v["timer"] - now > -1800:
                self.total = v["total"]
                self.end = mono() + max(3, v["timer"] - now)
                self.tok = app.after(max(3, v["timer"] - now), self.done)
            for w, t, b in v.get("snooze", []):
                if w - now > -1800:
                    self.nap(max(3, w - now), t, b)
        except (KeyError, TypeError, ValueError):
            pass

    def save(self):
        self.a.sort(key=lambda x: (x["h"], x["m"]))
        hw.save_later(self.F, self.a)
        self.app.inval()

    def note(self):
        hw.save_later(
            self.G,
            {
                "timer": time.time() + self.end - mono() if self.end else 0,
                "total": self.total,
                "snooze": self.naps,
            },
        )

    def minute(self):
        """Every minute, screen on or off; minutes that were skipped are looked at too, and none rings
        twice.
        """
        n = int(time.time()) // 60
        # the clock is not set yet
        if n < 28000000:
            return
        a = self.seen + 1 if self.seen and 0 < n - self.seen <= 30 else n
        self.seen = n
        due = []
        once = False
        for k in range(a, n + 1):
            t = time.localtime(k * 60)
            for x in self.a:
                key = (t.tm_yday, x["h"], x["m"], id(x))
                if (
                    x["on"]
                    and (x["h"], x["m"]) == (t.tm_hour, t.tm_min)
                    and (not x["d"] or t.tm_wday in x["d"])
                    and key not in self.rung
                ):
                    self.rung[key] = 1
                    due.append(at(x["h"], x["m"]))
                    if not x["d"]:
                        x["on"] = False
                        once = True
        if len(self.rung) > 200:
            self.rung = {k: 1 for k in list(self.rung)[-50:]}
        if once:
            self.save()
        if due:
            self.ring("Alarm", ", ".join(dict.fromkeys(due)))

    def next(self):
        """(minutes from now, text) of the soonest alarm."""
        t = time.localtime()
        n = t.tm_hour * 60 + t.tm_min
        best = None
        for x in self.a:
            if not x["on"]:
                continue
            for k in range(8):
                w = k * 1440 + x["h"] * 60 + x["m"] - n
                if w > 0 and (not x["d"] or (t.tm_wday + k) % 7 in x["d"]):
                    if best is None or w < best[0]:
                        best = (
                            w,
                            at(x["h"], x["m"])
                            + (
                                ""
                                if w <= 1440 and k < 1
                                else " tomorrow" if k == 1 else " " + DAYS[(t.tm_wday + k) % 7]
                            ),
                        )
                    break
        return best

    def ring(self, title, sub, snooze=True):
        """Ring now, or wait in line when something rings already."""
        a = self.app
        r = next((o for o in a.over if isinstance(o, Ringing)), None)
        # waits its turn
        if r and not (snooze and not r.sn):
            if len(self.queue) < 5:
                self.queue.append((title, sub, snooze))
            return
        was = r.was if r else a.power
        a.wake()
        a.banner = None
        a.close_over()
        x = Ringing(title, sub, snooze)
        x.was = was
        a.sheet(x)

    def following(self):
        if self.queue:
            self.ring(*self.queue.pop(0))

    def nap(self, sec, title, sub):
        z = [time.time() + sec, title, sub]
        self.naps.append(z)

        def go():
            """Start or stop the stopwatch."""
            if z in self.naps:
                self.naps.remove(z)
            self.note()
            self.ring(title, sub)

        self.app.after(sec, go)

    def snooze(self, title, sub):
        self.nap(600, title, sub)
        self.note()
        self.app.say("Rings again in 10 minutes")

    # --- timer and stopwatch
    def start(self, sec):
        self.stop()
        self.total = self.total if self.left else sec
        self.end = mono() + sec
        self.left = 0
        self.tok = self.app.after(sec, self.done)
        self.note()
        self.app.inval()

    def done(self):
        self.tok = None
        self.end = 0
        self.note()
        self.ring("Timer", "Time is up", False)

    def pause(self):
        r = self.end - mono()
        self.stop()
        self.left = max(1, r)
        self.note()
        self.app.inval()

    def stop(self):
        self.app.cancel(self.tok)
        self.tok = None
        self.end = 0

    def reset(self):
        self.stop()
        self.left = 0
        self.note()
        self.app.inval()

    def lap(self):
        """Seconds on the stopwatch."""
        return self.sw + (mono() - self.sw0 if self.sw0 else 0)

    def go(self):
        self.sw = self.lap() if self.sw0 else self.sw
        self.sw0 = 0 if self.sw0 else mono()
        self.app.inval()


class Ringing(Overlay):
    """The full screen while an alarm rings."""

    stay = True  # turning the tablet must not make it disappear

    def __init__(self, title, sub, snooze=True):
        self.t, self.sub, self.sn = title, sub, snooze

    def show(self):
        a = self.app
        self.on = a.ringing = True
        self.t0 = mono()
        if a.player.state == "buffering":
            a.player.stop()
        self.old = (a.mix.pct, a.mix.mute)
        a.mix.set(max(75, a.mix.pct))
        a.mix.output(False)
        a.after(0.1, lambda: self.on and a.bl.set(max(60, a.cfg["bright"])))
        self.beep()

    def beep(self):
        """Again every 1.5 seconds; gives up after 5 minutes."""
        a = self.app
        if not self.on:
            return
        if mono() - self.t0 > 300:
            self.stop()
            a.say("Missed: %s, %s" % (self.t, self.sub), 60)
            return
        a.touched = mono()
        a.player.send(op="fx", name="alarm")
        a.after(1.5, self.beep)

    def hide(self):
        if not self.on:
            return
        a = self.app
        self.on = a.ringing = False
        a.mix.set(self.old[0])
        a.mix.mute = self.old[1]
        a.mix.apply()
        a.set_route()
        if a.power == "on":
            a.light()
        a.touched = mono()
        a.doze(30, self.was)
        a.after(0.3, a.alarms.following)

    def stop(self):
        self.app.close_over(self)

    def later(self):
        self.stop()
        if self.sn:
            self.app.alarms.snooze(self.t, self.sub)

    def back(self):
        self.later()
        return True

    def key(self, c):
        """Any button: ring again later, so it is not switched off half asleep."""
        if self.sn:
            self.later()
        else:
            self.stop()
        return True

    def draw(self, c):
        m = W / 2
        y = H / 2 - 240
        c.clear(FULL, 0xFF0B1020)
        c.area(FULL, "rb", pad=0)
        c.dot(m, y + 92, 40, T.ACCENT_BOX)
        c.icon(m, y + 92, "bell", 42, T.ACCENT)
        c.text(m, y + 188, self.sub if self.sn else self.t, 56 if self.sn else 44, "l", T.TEXT, "m", w=W - 40)
        c.text(m, y + 246, self.t if self.sn else self.sub, 18, "m", T.TEXT2, "m", w=W - 60)
        if self.sn:
            c.button(
                (m - 210, y + 300, m - 10, y + 372),
                "rs",
                "10 more minutes",
                self.later,
                style="tonal",
                size=17,
            )
            c.button((m + 10, y + 300, m + 210, y + 372), "rx", "Stop", self.stop, style="main", size=19)
        else:
            c.button((m - 120, y + 300, m + 120, y + 372), "rx", "Stop", self.stop, style="main", size=19)


class Edit(Sheet):
    """Make or change an alarm."""

    def __init__(self, x=None):
        t = time.localtime()
        self.x = x
        self.h, self.m, self.d = (x["h"], x["m"], list(x["d"])) if x else ((t.tm_hour + 1) % 24, 0, [])

    def step(self, k):
        super().step(k)

    def put(self, h=None, m=None):
        self.h = self.h if h is None else h % 24
        self.m = self.m if m is None else m % 60
        self.app.inval_over()

    def day(self, i):
        self.d = sorted(set(self.d) ^ {i})
        self.app.inval_over()

    def save(self):
        L = self.app.alarms
        v = {"h": self.h, "m": self.m, "d": self.d, "on": True}
        if self.x in L.a:
            self.x.update(v)
        else:
            L.a.append(v)
        L.save()
        self.close()
        n = L.next()
        self.app.say("Alarm set for " + at(self.h, self.m), 3)

    def drop(self):
        L = self.app.alarms
        if self.x in L.a:
            L.a.remove(self.x)
        L.save()
        self.close()

    def draw(self, c):
        self.scrim(c, 170)
        w = min(520, W - 24)
        x = (W - w) / 2
        e = x + w
        y = (H - 404) / 2 + (1 - self.t) * 40
        c.box((x, y, e, y + 404), 28, T.CARD)
        c.area((x, y, e, y + 404), "eb", pad=0)
        c.text(W / 2, y + 58, at(self.h, self.m), 52, "l", T.TEXT, "m", tab=True)
        for k, (L, v, n, f) in enumerate(
            (("Hour", self.h, 23, lambda q: self.put(h=q)), ("Minute", self.m, 59, lambda q: self.put(m=q)))
        ):
            q = y + 112 + k * 70
            c.round(x + 38, q + 24, 22, "e-%d" % k, "back", lambda f=f, v=v: f(v - 1), bg=T.HIGH, size=20)
            c.round(e - 38, q + 24, 22, "e+%d" % k, "fwd", lambda f=f, v=v: f(v + 1), bg=T.HIGH, size=20)
            c.slider(
                (x + 72, q, e - 72, q + 48),
                "es%d" % k,
                v / n,
                lambda p, end, f=f, n=n: f(round(p * n)),
                label=L,
            )
        k = (w - 40) / 7
        for i, d in enumerate(DAYS):
            on = i in self.d
            r = (x + 20 + i * k + 3, y + 260, x + 20 + (i + 1) * k - 3, y + 302)
            c.press(r, "ed%d" % i, lambda i=i: self.day(i), T.ACCENT_BOX if on else T.HIGH, 16, pad=1)
            c.text((r[0] + r[2]) / 2, y + 281, d, 14, "m", T.ACCENT if on else T.TEXT2, "m")
        c.text(x + 26, y + 322, days(self.d), 13, "r", T.TEXT2)
        if self.x:
            c.button((x + 20, y + 342, x + 130, y + 386), "ex", "Delete", self.drop, style="bad")
        c.button((e - 250, y + 342, e - 140, y + 386), "ec", "Cancel", self.close, style="plain")
        c.button((e - 130, y + 342, e - 20, y + 386), "es", "Save", self.save, style="main")


class Clock(View):
    """The page with alarms, timer and stopwatch."""

    name = "clock"

    def __init__(self, app):
        super().__init__(app)
        self.tab = "a"
        self.sc = Scroll()
        self.min = 10

    @property
    def refresh(self):
        L = self.app.alarms
        return 1 if self.tab == "t" and L.end or self.tab == "s" and L.sw0 else 0

    def media(self):
        self.app.inval()

    def minute(self):
        self.app.inval()

    def tick(self):
        """Only the digits and the bar."""
        y = (128 if PORT else 88) + self.app.bottom
        self.app.inval((0, y // 2 - 130, W, y // 2 + 20))

    def pick(self, t):
        self.tab = t
        self.app.next_refresh = 0
        self.app.inval()

    def flip(self, x):
        x["on"] = not x["on"]
        self.app.alarms.save()

    def draw(self, c):
        a = self.app
        L = a.alarms
        b = a.bottom
        m = W / 2
        c.text(24, 54, "Clock", 22, "s")
        x = 24 + gfx.width("Clock", 22, "s") + 20
        if PORT:
            x = 20
        for k, n in (("a", "Alarms"), ("t", "Timer"), ("s", "Stopwatch")):
            x = c.chip(x, 84 if PORT else 38, n, "ct" + k, lambda k=k: self.pick(k), on=self.tab == k)
        top = 128 if PORT else 88
        if self.tab == "a":
            c.button(
                (W - 150, 36, W - 20, 72), "cn", "New alarm", lambda: a.sheet(Edit()), "plus", style="main"
            )
            if not L.a:
                c.empty(
                    "bell",
                    "No alarms yet",
                    "They ring when the screen is off too, but not when the tablet is turned off.",
                )
                return
            v = (0, top, W, b)
            c.within(v)
            c.scroll(v, self.sc, len(L.a) * 80 + 8)
            for i, q in enumerate(L.a):
                y = top + i * 80 - self.sc.y
                if y > b or y < top - 80:
                    continue
                on = q["on"]
                c.press(
                    (20, y, W - 20, y + 72),
                    "cl%d" % i,
                    lambda q=q: a.sheet(Edit(q)),
                    T.CARD if on else T.LOW,
                    pad=0,
                )
                c.text(42, y + 28, at(q["h"], q["m"]), 28, "l", T.TEXT if on else T.TEXT2, tab=True)
                c.text(42, y + 55, days(q["d"]), 13, "r", T.TEXT2)
                c.toggle(W - 42, y + 36, "cg%d" % i, on, lambda q=q: self.flip(q))
            c.end()
            return
        y = (top + b) / 2 - (40 if PORT else 34)
        if self.tab == "t":
            run = L.end or L.left
            v = max(0, L.end - mono()) if L.end else L.left
            if run:
                c.text(m, y - 28, hms(v + 0.99 if L.end else v), 84, "l", T.TEXT, "m", tab=True)
                w = min(400, W - 80)
                k = v / max(1, L.total)
                c.box((m - w / 2, y + 40, m + w / 2, y + 46), 3, T.HIGHEST)
                c.box((m - w / 2, y + 40, m - w / 2 + max(6, w * k), y + 46), 3, T.ACCENT)
                c.button(
                    (m - 150, y + 76, m - 8, y + 126),
                    "tp",
                    "Pause" if L.end else "Continue",
                    (L.pause if L.end else lambda: L.start(L.left)),
                    style="main",
                )
                c.button((m + 8, y + 76, m + 150, y + 126), "tx", "Cancel", L.reset)
            else:
                c.text(m, y - 60, "%d min" % self.min, 60, "l", T.TEXT, "m")
                w = min(480, W - 60)
                c.slider(
                    (m - w / 2, y - 4, m + w / 2, y + 44),
                    "ts",
                    (self.min - 1) / 119,
                    lambda p, end: (setattr(self, "min", 1 + round(p * 119)), a.inval()),
                    "clock",
                )
                P = (1, 3, 5, 10, 15, 30, 60)
                k = w / len(P)
                for i, n in enumerate(P):
                    r = (m - w / 2 + i * k + 3, y + 58, m - w / 2 + (i + 1) * k - 3, y + 96)
                    on = self.min == n
                    c.press(
                        r,
                        "tq%d" % n,
                        lambda n=n: (setattr(self, "min", n), a.inval()),
                        T.ACCENT_BOX if on else T.CARD,
                        19,
                        pad=2,
                    )
                    c.text((r[0] + r[2]) / 2, y + 77, str(n), 15, "m", T.ACCENT if on else T.TEXT2, "m")
                c.button(
                    (m - 80, y + 114, m + 80, y + 162),
                    "tg",
                    "Start",
                    lambda: L.start(self.min * 60),
                    "play",
                    style="main",
                )
        else:
            c.text(m, y - 20, hms(L.lap()), 84, "l", T.TEXT, "m", tab=True)
            c.button(
                (m - 150, y + 66, m - 8, y + 116), "sg", "Stop" if L.sw0 else "Start", L.go, style="main"
            )
            c.button(
                (m + 8, y + 66, m + 150, y + 116),
                "sr",
                "Reset",
                lambda: (setattr(L, "sw", 0), setattr(L, "sw0", mono() if L.sw0 else 0), a.inval()),
            )
