"""Videos: films from the SD card and the full-screen player.

The picture itself is drawn by the hardware beneath this page. Where it should be seen, the page leaves a
"hole": pixels with alpha 0, through which the video layer shows.

Videos plays films and places the picture, Browse is the list of films, Watch the full-screen player.
"""

import os
import json
import glob
import io
import urllib.request
import theme as T
import gfx
import hw
import tv
from core import *
from home import play_icon
from player import Track

VD = "/sys/class/video/"


def get(u, t=15, most=4 << 20):
    """Fetch an address, at most `most` bytes."""
    with urllib.request.urlopen(
        urllib.request.Request(u, headers={"User-Agent": "u2-linux/1.0"}), timeout=t, context=hw.tls()
    ) as r:
        return r.read(most)


class Videos:
    """The film service. live: the hardware shows a picture. sound: the user wants sound only."""

    def __init__(self, app):
        self.app = app
        self.want = None
        self.res = None
        self.axis = None
        self.live = False
        self.sound = False
        self.ratio = 16 / 9
        self.loading = set()

    def rest(self):
        self.want = None

    def picture(self, v, size):
        """Small picture for a film, made off the main thread."""
        k = (v["id"], size)
        im = self.app.pics.get(k)
        if im is None and k not in self.loading:
            self.loading.add(k)

            def go():
                d = hw.probe(
                    "ffmpeg",
                    v["file"],
                    "-ss",
                    "%d" % min(20, v["dur"] / 5),
                    "-i",
                    "fd:",
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=320:-2",
                    "-c:v",
                    "mjpeg",
                    "-f",
                    "image2pipe",
                    "pipe:1",
                    t=40,
                )
                return gfx.picture(gfx.cover(gfx.load(io.BytesIO(d), *size, web=True), *size))

            self.app.bg(
                go,
                lambda r: (self.app.pics.put(k, r), self.loading.discard(k), self.app.inval()),
                lambda e: self.app.after(20, lambda: self.loading.discard(k)),
            )
        return im

    # --- playing
    def open(self, v, at=0):
        if self.app.player.active:
            self.app.player.stop()
        self.begin(v, v["info"], at)

    def begin(self, v, i, at):
        """Play film v from position at; i holds width, height and pictures per second."""
        self.want = v
        self.res = i
        it = Track("film", v["file"], v["name"], v.get("by", ""), v["dur"], v["id"])
        it.v = v
        x = {"loud": True, "audio": v["file"]}
        if not self.sound:
            x["video"] = dict(url=v["file"], w=i["w"], h=i["h"], fps=i["fps"])
        self.live = not self.sound
        self.ratio = i["w"] / i["h"]
        self.app.player.play(it, at, on_end=self.over, **x)
        self.place()

    def over(self, st):
        self.live = False
        w = self.app.view
        if st == "error" and isinstance(w, Watch):
            w.fail("This film stopped", "The file may be damaged. Tap play to try again.")
        self.app.inval()

    def again(self, at=0):
        p = self.app.player
        if p.item and p.kind == "film" and self.res:
            self.begin(p.item.v, self.res, at)

    def set_sound(self, on):
        """Sound only, or with picture again; goes on at the same place."""
        at = self.app.player.pos()
        self.sound = on
        self.again(at)

    def place(self):
        """Where the hardware shows the picture."""
        a = self.app
        p = a.player
        if not (p.kind == "film" and self.live):
            return
        if a.turn and not isinstance(a.view, Watch):
            return
        if isinstance(a.view, Watch):
            r = (0, 0, 799, 479)
            z = 100
        elif a.docked():
            y = H - T.NAV - 60
            r = (20, y + 6, 103, y + 47)
            z = 100
        else:
            return
        if isinstance(a.view, Watch) and a.cfg["fill"]:
            k = self.ratio / (W / H)
            z = round(100 * max(k, 1 / k))
        r = tv.shift(r)
        if (r, z) != self.axis:
            self.axis = (r, z)
            hw.wr(VD + "axis", "%d %d %d %d" % r)
            hw.wr(VD + "zoom", min(300, z))

    def films(self, done):
        """Look for films in a helper thread. "heavy" are those the hardware cannot decode."""

        def go():
            out = []
            for f in sorted(
                x
                for d in ("/sd/Movies", "/sd/Videos", "/sd/DCIM")
                for e in ("mp4", "mkv", "mov", "m4v", "avi", "webm")
                for y in (e, e.upper())
                for x in glob.glob(d + "/**/*." + y, recursive=True)
                if "/." not in x
            ):
                try:
                    j = json.loads(
                        hw.probe(
                            "ffprobe",
                            f,
                            "-show_entries",
                            "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate",
                            "-of",
                            "json",
                            "-i",
                            "fd:",
                        )
                    )
                    q = next(
                        x
                        for x in j["streams"]
                        if x["codec_type"] == "video" and x["codec_name"] not in ("mjpeg", "png")
                    )
                    n, d = map(int, q["avg_frame_rate"].split("/"))
                    ok = (
                        q["codec_name"] == "h264"
                        and q["width"] * q["height"] <= 1920 * 1088
                        and any(x["codec_type"] == "audio" for x in j["streams"])
                    )
                    out.append(
                        {
                            "id": f,
                            "name": os.path.splitext(os.path.basename(f))[0].replace("_", " "),
                            "dur": float(j["format"]["duration"]),
                            "by": "On this tablet",
                            "file": f,
                            "heavy": not ok,
                            "info": {"w": q["width"], "h": q["height"], "fps": n / d if d else 25},
                        }
                    )
                except Exception as e:
                    print("film", type(e).__name__, flush=True)
            return out

        self.app.bg(go, done, lambda e: done([]))


class Browse(View):
    """The list of films."""

    name = "video"

    def __init__(self, app):
        super().__init__(app)
        self.items = None
        self.sc = Scroll()
        self.job = 0

    def show(self):
        if self.items is None:
            self.load()

    def media(self):
        self.app.inval()

    def load(self):
        self.job += 1
        j = self.job
        self.items = None
        self.sc.y = 0
        self.app.inval()

        def got(r):
            if j == self.job:
                self.items = r
                self.app.inval()

        self.app.videos.films(got)

    def draw(self, c):
        a = self.app
        V = a.videos
        b = a.bottom
        c.text(20, 56, "Videos", 22, "s")
        c.chip(W - 20 - int(gfx.width("Look again", 14, "m")) - 28, 40, "Look again", "vr", self.load)
        v0 = 84
        v = (0, v0, W, b)
        if self.items is None:
            c.empty("video", "Looking…", "This takes a few seconds.", y=270)
            return
        if not self.items:
            c.empty(
                "card", "No videos on the card", "Copy films into the Movies folder on the SD card.", y=270
            )
            return
        rh = 116
        N = 1 if PORT else 2
        cw = (W - 40 - 8 * (N - 1)) / N
        n = (len(self.items) + N - 1) // N
        c.within(v)
        c.scroll(v, self.sc, n * rh + 10)
        for i in range(
            max(0, int(self.sc.y // rh)) * N, min(len(self.items), (int((self.sc.y + b - v0) // rh) + 1) * N)
        ):
            it = self.items[i]
            x0 = 20 + i % N * (cw + 8)
            y0 = v0 + 4 + i // N * rh - self.sc.y
            heavy = it.get("heavy")
            c.press((x0, y0, x0 + cw, y0 + 108), "v%d" % i, lambda it=it: self.play(it), T.LOW, 18, pad=0)
            im = V.picture(it, (168, 94))
            r = (x0 + 7, y0 + 7, x0 + 175, y0 + 101)
            if im:
                c.blit(im, int(r[0]), int(r[1]), 13, al=110 if heavy else 255)
            else:
                c.box(r, 13, T.HIGH)
                c.icon(x0 + 91, y0 + 54, "video", 32, T.LINE)
            d = hms(it["dur"])
            w = int(gfx.width(d, 12, "m")) + 14
            c.box((r[2] - w - 5, r[3] - 25, r[2] - 5, r[3] - 5), 7, T.alpha(T.LOWEST, 215))
            c.text(r[2] - 5 - w / 2, r[3] - 15, d, 12, "m", T.TEXT, "m")
            L = gfx.wrap(it["name"], 14, "m", 246 if PORT else 182, 3)
            for k, l in enumerate(L):
                c.text(x0 + 187, y0 + 20 + k * 19, l, 14, "m")
            c.text(
                x0 + 187,
                y0 + 88,
                "Too heavy for this tablet" if heavy else it.get("by", ""),
                12,
                "r",
                T.WARN if heavy else T.TEXT2,
                w=160,
            )
        c.end()

    def play(self, it):
        if it.get("heavy"):
            self.app.say("This film is in a format the tablet cannot play")
            return
        self.app.open(Watch(self.app, it))


class Watch(View):
    """The full-screen player. ctl: the controls are shown."""

    name = "watch"
    turnable = False
    status = False
    nav = False
    dock = False
    refresh = 1

    def __init__(self, app, v, fresh=True):
        super().__init__(app)
        self.v = v
        self.fresh = fresh
        self.err = None
        self.ctl = True
        self.drag = None
        self.tm = None
        self.hold = 0

    def show(self):
        self.app.videos.axis = None
        if self.fresh:
            self.fresh = False
            self.app.videos.open(self.v)
        self.poke()

    def mine(self):
        p = self.app.player
        return p.kind == "film" and p.item is not None and p.item.key == self.v["id"]

    @property
    def seen(self):
        """True when the hardware picture shows through."""
        return (
            self.mine()
            and self.app.videos.live
            and self.app.player.state in ("playing", "paused")
            or (self.mine() and self.app.videos.live and self.hold)
        )

    @property
    def hole(self):
        return FULL if self.seen else None

    def awake(self):
        return self.mine() and self.app.player.state == "playing" and self.app.videos.live

    def media(self):
        if self.mine() and self.app.player.state == "playing":
            self.hold = 1
            self.err = None
        if self.app.player.state != "playing":
            self.ctl = True
        else:
            self.poke()
        self.app.inval()

    def fail(self, a, b):
        self.err = (a, b)
        self.ctl = True
        self.hold = 0
        self.app.inval()

    def poke(self):
        """Show the controls for three seconds."""
        self.app.cancel(self.tm)
        was, self.ctl = self.ctl, True
        self.tm = self.app.after(3.2, self.fade)
        if not was:
            self.app.inval()

    def fade(self):
        """Hide the controls, unless a finger is busy with them."""
        if self.drag is None and self.awake() and not self.app.pressed:
            self.ctl = False
            self.app.inval()
        elif self.app.view is self and self.awake():  # media() starts it again when it plays
            self.tm = self.app.after(2, self.fade)

    def hide(self):
        self.app.cancel(self.tm)

    def tap(self):
        if self.ctl and self.awake():
            self.app.cancel(self.tm)
            self.ctl = False
            self.app.inval()
        else:
            self.poke()

    def tick(self):
        if self.app.over:
            return
        if not self.seen:
            self.app.inval()
        elif self.ctl and self.drag is None:
            self.app.inval((0, 376, W, H))

    def do(f):
        """Decorator: using a control keeps the controls on the screen."""

        def g(s, *a):
            s.poke()
            return f(s, *a)

        return g

    @do
    def jump(self, k):
        p = self.app.player
        if self.mine() and p.active:
            self.start(p.pos() + k)

    def start(self, at):
        self.hold = 0
        self.app.videos.again(max(0, min(at, (self.v["dur"] or 1e9) - 2)))
        self.app.inval()

    @do
    def toggle(self):
        p = self.app.player
        if self.mine() and p.active:
            p.toggle()
        elif self.err or not self.mine():
            at = p.left if self.mine() else 0
            self.err = None
            self.app.videos.open(self.v, at)
            self.app.inval()
        else:
            self.start(0)

    @do
    def audio(self):
        self.hold = 0
        self.app.videos.set_sound(not self.app.videos.sound)
        self.app.inval()

    @do
    def fill(self):
        self.app.flipset("fill")
        self.app.videos.place()

    def seek(self, v, end):
        d = self.v["dur"]
        if not (d and self.mine()):
            return
        self.poke()
        self.drag = None if end else v
        if end:
            self.start(v * d)
        self.app.inval()

    def swipe(self, dx, dy, x, y):
        if dy > 40 and y < 200 and abs(dy) > abs(dx):
            return False

    def draw(self, c):
        a = self.app
        p = a.player
        V = a.videos
        mine = self.mine()
        st = p.state if mine else ""
        if not self.seen:
            c.clear(FULL, T.LOWEST)
            if self.err:
                c.empty("warn", *self.err)
            elif mine and V.sound and p.active:
                im = V.picture(self.v, (168, 94))
                c.box((290, 120, 510, 244), 20, T.CARD)
                if im:
                    c.blit(im, 316, 135, 13)
                c.text(400, 268, "Sound only", 14, "m", T.TEAL, "m")
            elif st == "ended":
                c.empty("video", "Finished", "Tap play to watch it again.")
            else:
                c.empty("video", "Opening…", "")
        c.area(FULL, "wt", self.tap, pad=0)
        if not self.ctl:
            return
        if self.seen:
            c.grad((0, 0, W, 110), 0xC0090C10, 0x40090C10)
            c.fill((0, 110, W, 330), 0x40090C10)
            c.grad((0, 330, W, H), 0x40090C10, 0xE0090C10)
        c.round(40, 40, 24, "wb", "back", a.back, size=26)
        lab = "Sound only" if not V.sound else "Show picture"
        w = int(gfx.width(lab, 14, "m")) + 60
        c.text(76, 32, self.v["name"], 17, "s", w=W - 76 - w - 40)
        c.text(76, 54, self.v.get("by", ""), 13, "r", T.TEXT2, w=440)
        c.press(
            (W - 20 - w, 22, W - 20, 58), "wa", self.audio, T.TEAL_BOX if V.sound else T.alpha(T.TEXT, 26), 18
        )
        c.icon(W - 20 - w + 22, 40, "phones" if not V.sound else "video", 20, T.TEAL if V.sound else T.TEXT)
        c.text(W - 20 - w + 40, 40, lab, 14, "m", T.TEAL if V.sound else T.TEXT)
        y = 226 if self.seen else 352
        if mine and p.active or st == "ended" or self.err:
            c.round(
                400,
                y,
                36,
                "wp",
                play_icon(p) if mine and not self.err else "play",
                self.toggle,
                bg=T.ACCENT,
                fg=T.ON_ACCENT,
                size=36,
            )
            if not self.err and st != "ended":
                for x, k, L in ((250, -15, "-15 s"), (550, 15, "+15 s")):
                    c.press(
                        (x - 46, y - 24, x + 46, y + 24),
                        "wj%d" % k,
                        lambda k=k: self.jump(k),
                        T.alpha(T.TEXT, 30),
                        24,
                    )
                    c.text(x, y, L, 15, "m", T.TEXT, "m")
        d = self.v["dur"]
        pos = p.pos() if mine and p.active else 0
        if self.drag is not None:
            v = self.drag
        else:
            v = min(1, pos / d) if d else 0
        if mine and d and not self.err:
            c.seek((40, 392, W - 40, 424), "ws", v, self.seek, hold=self.drag is not None)
            c.text(40, 446, hms(v * d), 14, "m", tab=True)
            c.text(
                40 + gfx.width(hms(v * d), 14, "m") + 10,
                446,
                "-" + hms(d - v * d),
                14,
                "r",
                T.TEXT2,
                tab=True,
            )
        x = W - 40
        lab = "Headphones" if a.phones else "Speaker"
        c.round(
            x - 4,
            446,
            22,
            "wv",
            "mute" if a.mix.mute else "vol",
            lambda: (self.poke(), a.show_hud()),
            size=22,
        )
        x -= 46
        if V.live:
            L = "Fill" if a.cfg["fill"] else "Fit"
            c.press((x - 66, 430, x, 462), "wf", self.fill, T.alpha(T.TEXT, 26), 16)
            c.icon(x - 48, 446, "fit", 18)
            c.text(x - 34, 446, L, 13, "m")
            x -= 82
        c.text(x, 446, lab, 13, "r", T.TEXT2, "r")
