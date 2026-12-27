"""Remembers the battery level and what the tablet was doing, for the Battery page.

One sample a minute in memory; the card is written every two hours at most.
"""

import time
import hw
from time import monotonic as mono


class Log:
    """The history. h: [time, percent, charging], use: {what: [minutes, mAh]} since the charger was
    pulled out.
    """

    F = "/etc/hcl-battery.json"

    def __init__(self, app):
        self.app = app
        v = hw.load_json(self.F, {})
        self.h = v.get("h", [])
        self.use = v.get("use", {})
        self.off = v.get("off")
        self.full = v.get("full", 0)
        self.t = mono()
        self.was = None
        self.rate = None
        self.seen = mono()

    def save(self):
        self.t = mono()
        hw.save_later(self.F, {"h": self.h, "use": self.use, "off": self.off, "full": self.full})

    def doing(self):
        """What to count this minute under."""
        a = self.app
        p = a.player
        play = p.active and p.state in ("playing", "buffering")
        snd = {"film": "video", "radio": "radio"}.get(p.kind, "music")
        if a.power != "on":
            if play:
                return snd
            return "off" if a.power == "off" else "dim"
        k = a.key_of(a.stack[1:]) or "home"
        return snd if play and k == "home" else k

    def minute(self):
        """One sample. After deep sleep only a part of the minute was awake."""
        # after deep sleep only a part of the minute was awake
        p, ch = self.app.bat = hw.battery()
        now = int(time.time())
        part = min(1, (mono() - self.seen) / 60)
        self.seen = mono()
        # the clock is not set yet
        if now < 1700000000:
            return
        if (
            self.was is not None
            and self.was != ch
            or self.was is None
            and self.h
            and self.h[-1][2] != int(ch)
        ):
            if ch:
                self.app.inval()
            else:  # just taken off the charger: count from here
                self.off = [now, p]
                self.use = {}
            self.h.append([now, p, int(ch)])
            self.save()
        self.was = ch
        if not self.h or now - self.h[-1][0] >= 600 or abs(p - self.h[-1][1]) >= 2:
            self.h.append([now, p, int(ch)])
            self.h = [x for x in self.h if 0 <= now - x[0] < 86400][-400:]
        if ch:
            if p >= 99 and now - self.full > 3600:
                self.full = now
        else:
            try:
                ma = abs(int(hw.rd(hw.BAT + "current_now", "0"))) / 1000
            except ValueError:
                ma = 0
            k = self.doing()
            u = self.use.setdefault(k, [0, 0])
            u[0] = round(u[0] + part, 1)
            u[1] = round(u[1] + max(ma, 1) * part / 60, 2)
        if mono() - self.t > 7200:
            self.save()

    def slept(self, sec):
        """Deep sleep has no minutes to count, so it is added afterwards."""
        self.t -= sec
        p, ch = self.app.bat = hw.battery()
        if ch:
            return
        u = self.use.setdefault("sleep", [0, 0])
        u[0] = round(u[0] + sec / 60, 1)
        u[1] = round(u[1] + self.SLEEP * sec / 3600, 2)

    SLEEP = 12  # mA in deep sleep

    def left(self):
        """Minutes until empty, or until full; None while there is too little to go by."""
        if not self.h:
            return None
        p, ch = self.app.bat
        now = time.time()
        L = []
        for x in reversed(self.h):
            if x[2] != int(ch) or now - x[0] > 4 * 3600:
                break
            L.append(x)
        if not L:
            return None
        t = (now - L[-1][0]) / 60
        d = (p - L[-1][1]) if ch else (L[-1][1] - p)
        if t < 10 or d < 2:
            return None
        return (100 - p if ch else p) * t / d

    def shares(self):
        """[(what, part 0..1, minutes)], the biggest first; by measured current."""
        z = sum(u[1] for u in self.use.values()) or 1
        return sorted(((k, u[1] / z, u[0]) for k, u in self.use.items()), key=lambda x: -x[1])
