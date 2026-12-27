"""Open apps: every app that was opened stays where you left it.

Tap a card to go back to it, push it up to close it.
"""

import gc
import theme as T
import gfx
import hw
from core import *
from home import Sheet


class Tasks:
    """Mixed into main.Tablet: remembers the pages of each app when you leave it."""

    tasks = ()

    def key_of(self, views):
        """A video opened from Home has no key of its own."""
        return getattr(views[0], "key", "video") if views else None

    def keep(self, views):
        """Called just before an app's pages leave the screen: keeps them, and a small picture for the
        card.
        """
        k = self.key_of(views)
        if not k:
            return
        if getattr(views[-1], "private", False):
            views = views[:-1]
        secret = self.view is not views[-1] and getattr(self.view, "private", False)
        old = self.task(k)
        v = views[-1]
        pic = None
        if not v.hole and v.turnable and not self.trans and not secret:
            self.whole()
            pic = gfx.picture(self.under.image().reduce(2 if self.turn % 2 else 3).convert("RGB"))
        elif old:
            pic = old["pic"]
        self.tasks = [
            {
                "k": k,
                "views": [x for x in views if x.turnable],
                "pic": pic,
                "up": self.turn % 2 == 1 if v.turnable or not old else old["up"],
            }
        ] + [t for t in self.tasks if t["k"] != k]

    def task(self, k):
        return next((t for t in self.tasks if t["k"] == k), None)

    def resume(self, k):
        """True when the app was still open."""
        now = self.key_of(self.stack[1:])
        if now == k and self.stack[-1].turnable:
            self.close_over()
            return True
        t = self.task(k)
        if not t or not t["views"]:
            return False
        old = self.view
        old.hide()
        if now != k:
            self.keep(self.stack[1:])
        self.stack = self.stack[:1] + t["views"]
        self.enter(self.stack[-1], old, 1)
        self.view.turned()
        return True

    def shut(self, k, last=True):
        """Close an app. last=False: more will follow, so tidy the memory later."""
        p = self.player
        mine = self.key_of(self.stack[1:]) == k
        self.tasks = [t for t in self.tasks if t["k"] != k]
        if p.active and p.kind == {"video": "film", "music": "music", "radio": "radio"}.get(k):
            p.stop()
        if k == "video":
            self.videos.rest()
        if mine:
            old = self.stack[-1]
            old.hide()
            self.stack = self.stack[:1]
            self.trans = None
            self.view.show()
            self.layout()
        self.pics.clear()
        if last:
            gc.collect()
        self.inval()

    def recents(self):
        self.keep(self.stack[1:])
        self.sheet(Recents())


class Recents(Sheet):
    """The row of cards."""

    def show(self):
        self.x = 0
        self.at = None
        self.off = {}
        self.mem = hw.memory()
        super().show()

    def size(self):
        return (240, 400) if PORT else (266, 160)

    def spots(self):
        """Left edge of every card."""
        n = len(self.app.tasks)
        w = self.size()[0] + 16
        all_ = n * w - 16
        self.max = max(0, all_ - (W - 48))
        self.x = max(0, min(self.max, self.x))
        x = (W - all_) / 2 if not self.max else 24 - self.x
        return [x + i * w for i in range(n)]

    def slide(self, x, y, end):
        """One finger does both: sideways moves the row, up closes a card."""
        L = self.app.tasks
        if self.at is None:
            w = self.size()[0]
            self.at = (
                x,
                y,
                self.x,
                next((L[i]["k"] for i, q in enumerate(self.spots()) if q <= x < q + w), None),
            )
            self.how = ""
        x0, y0, sx, k = self.at
        dx, dy = x - x0, y - y0
        if not self.how and max(abs(dx), abs(dy)) > 10:
            self.how = "h" if abs(dx) > abs(dy) else "v"
        if self.how == "h":
            self.x = sx - dx
        elif self.how == "v" and k:
            self.off[k] = min(0, dy)
        if end:
            self.at = None
            if not self.how:
                if k:
                    self.go(k)
                else:
                    self.close()
            elif self.how == "v" and k:
                if dy < -70:
                    self.toss(k)
                else:
                    self.drop(k)
        self.app.inval_over()

    def drop(self, k):
        """The card goes back to its place."""
        o = self.off.get(k, 0)
        self.app.anim(
            0.2 * T.SPEED,
            lambda q: (self.off.__setitem__(k, o * (1 - q)), self.app.inval_over()),
            lambda: self.off.pop(k, None),
        )

    def toss(self, k):
        """The card flies away and its app is closed."""
        o = self.off.get(k, 0)
        self.app.anim(
            0.24 * T.SPEED,
            lambda q: (self.off.__setitem__(k, o - (H - abs(o)) * q), self.app.inval_over()),
            lambda: self.gone(k),
        )

    def gone(self, k):
        self.off.pop(k, None)
        self.app.shut(k)
        self.mem = hw.memory()
        self.app.after(1, lambda: (setattr(self, "mem", hw.memory()), self.app.inval_over()))
        if self in self.app.over:
            if not self.app.tasks:
                self.close()
        self.app.inval_over()

    def go(self, k):
        if not self.app.resume(k):
            self.app.launch(k)

    def all(self):
        for t in list(self.app.tasks):
            self.app.shut(t["k"], False)
        gc.collect()
        self.close()
        self.app.say("All apps closed", 2)

    def draw(self, c):
        a = self.app
        self.scrim(c, 215)
        cw, ch = self.size()
        d = (1 - self.t) * 60
        top = (150 if PORT else 104) + d
        c.text(24, 44 if PORT else 40, "Open apps", 22, "s")
        c.text(W - 24, 45 if PORT else 41, "%d MB of memory in use" % self.mem[1], 13, "r", T.TEXT2, "r")
        if not a.tasks:
            c.empty("recents", "No open apps", "Apps you open show up here.")
            return
        c.area((0, top - 44, W, top + ch + 8), "cards", slide=self.slide, kind="slide", pad=0)
        for t, x in zip(a.tasks, self.spots()):
            if x > W or x + cw < 0:
                continue
            L, ic, bg, fg = T.APPS[t["k"]]
            y = top + self.off.get(t["k"], 0)
            c.box((x, y - 26, x + 22, y - 4), 7, bg)
            c.icon(x + 11, y - 15, ic, 15, fg)
            c.text(x + 30, y - 15, L, 14, "m", w=cw - 34)
            if t["pic"] and t["up"] == PORT:
                c.blit(t["pic"], int(x), int(y), 16)
                c.ring((int(x), int(y), int(x) + cw, int(y) + ch), 16, T.LINE)
            else:
                c.box((x, y, x + cw, y + ch), 16, T.CARD)
                c.icon(x + cw / 2, y + ch / 2, ic, 44, fg)
        y = top + ch + (46 if PORT else 40)
        c.text(W / 2, y, "Push a card up to close it", 13, "r", T.TEXT2, "m")
        c.button((W / 2 - 70, y + 22, W / 2 + 70, y + 62), "rall", "Close all", self.all, style="tonal")
