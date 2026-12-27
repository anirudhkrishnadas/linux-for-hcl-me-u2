"""The interface's side of the media engine (media.py).

It starts the engine, sends requests and keeps track of what is playing and where.
"""

import subprocess
import json
import threading
import time
import sys
import os
import hw
from time import monotonic as mono

HERE = os.path.dirname(os.path.abspath(__file__))


class Track:
    """Anything that can be played. kind: "music", "radio" or "film"; src: a file or an address."""

    def __init__(self, kind, src, title, artist="", dur=0, key=None):
        self.kind, self.src, self.title, self.artist, self.dur, self.key = (
            kind,
            src,
            title,
            artist,
            dur,
            key or src,
        )


class Player:
    """state is idle, buffering, playing, paused, ended or error.

    Every request has a number (n); answers to an older one are ignored.
    """

    def __init__(self, app):
        self.app = app
        self.n = 0
        self.p = None
        self.state = "idle"
        self.kind = None
        self.item = None
        self.at = 0
        self.t = 0
        self.why = ""
        self.on_end = None
        self.extra = {}
        self.lock = threading.Lock()
        self.fails = 0
        self.at0 = 0
        self.left = 0
        self.stats = {}
        self.start()

    def start(self):
        self.p = subprocess.Popen(
            [sys.executable, "-B", HERE + "/media.py"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=open("/tmp/media.log", "wb"),
            text=True,
        )
        threading.Thread(target=self.read, args=(self.p,), daemon=True).start()

    def read(self, p):
        """Thread: reads the answers of engine p."""
        for l in p.stdout:
            try:
                m = json.loads(l)
            except ValueError:
                continue
            self.app.post(lambda m=m: self.got(m))
        self.app.post(lambda: self.gone(p))

    def gone(self, p):
        """Engine died: bring it back, carry on quietly."""
        if p is not self.p:
            return
        print("media engine ended", p.wait(), flush=True)
        live = self.active
        at = self.pos()
        self.fails += 1
        if self.fails < 4:
            self.start()
            if live:
                self.play(self.item, at if self.kind != "radio" else 0, self.on_end, **self.extra)
            return
        self.state = "idle"
        self.on_end = None
        if live:
            self.app.say("The player stopped. Please try again in a minute")
        self.app.after(30, lambda: self.p is p and self.start())
        self.changed()

    def send(self, **k):
        with self.lock:
            try:
                self.p.stdin.write(json.dumps(k) + "\n")
                self.p.stdin.flush()
            except (OSError, ValueError):
                pass

    def got(self, m):
        """An answer of the engine, in the main thread."""
        if m.get("id") != self.n or "state" not in m:
            return
        was = self.state
        self.state = m["state"]
        self.at = m.get("pos", 0)
        self.t = mono()
        self.why = m.get("why", "")
        self.stats = m
        self.fails = 0 if m.get("pos", 0) - self.at0 > 5 else self.fails
        if "nopicture" in m:
            self.app.no_picture()
        if was != self.state:
            if self.state in ("ended", "error") and self.on_end:
                self.on_end(self.state)
            self.changed()

    def changed(self):
        """Tell the page and the overlays: those with a media() function draw again."""
        a = self.app
        a.inval((0, 0, 800, 28))
        f = getattr(a.view, "media", None)
        if f:
            f()
        for o in a.over:
            if hasattr(o, "media"):
                o.media()

    def play(self, item, at=0, on_end=None, paused=False, **extra):
        """Play a track. on_end(state) is called with "ended" or "error"."""
        self.app.hurry()
        self.left = 0
        self.ender = None
        self.n += 1
        self.item = item
        self.kind = item.kind
        self.state = "buffering"
        self.at = self.at0 = at
        self.t = mono()
        self.on_end = on_end
        self.extra = extra
        self.app.mix.loud = item.kind == "film"
        self.app.mix.apply()
        self.send(
            op="play",
            id=self.n,
            kind=item.kind,
            audio=extra.get("audio") or item.src,
            video=extra.get("video"),
            loud=extra.get("loud", False),
            at=at,
            dur=item.dur,
            paused=paused,
        )
        self.changed()

    @property
    def active(self):
        return self.state in ("playing", "paused", "buffering")

    def pos(self):
        """The position now, worked out from the last answer."""
        return self.at + (mono() - self.t if self.state == "playing" else 0)

    def seek(self, at):
        """Jump to a position in seconds: simply starts again from there."""
        if self.item and self.kind != "radio":
            d = self.item.dur
            at = max(0, min(at, d - 1 if d else at))
            self.play(self.item, at, self.on_end, **self.extra)

    def toggle(self):
        if self.kind == "radio" and self.active:
            self.stop()
            return
        if self.state == "playing" or self.state == "buffering":
            self.at = self.pos()
            self.state = "paused"
            self.send(op="pause", on=True)
        elif self.state == "paused":
            self.state = "buffering"
            self.send(op="pause", on=False)
        elif self.item:
            self.play(self.item, self.left, self.ender, **self.extra)
        self.changed()

    def rest(self):
        """Paused for a long time: lets the helpers sleep, remembers the place."""
        at, f = self.pos(), self.on_end
        self.stop()
        self.left = at
        self.ender = f

    ender = None

    def stop(self):
        self.left = 0
        self.n += 1
        self.state = "idle"
        self.on_end = None
        self.send(op="stop", id=self.n)
        self.changed()

    def tick(self):
        self.send(op="fx", name="tick")

    def chime(self):
        self.send(op="fx", name="chime")
