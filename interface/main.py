#!/usr/bin/python3
"""Starts the interface and holds the services that the pages share.

start.sh runs this file and starts it again if it ends. Tablet is the App of core.py plus sound, WiFi,
weather, messages, alarms, updates and deep sleep. launch() is the list of apps: a new page is added there.

Signals, for testing: USR1 writes measurements to /tmp/stats, HUP turns the picture to the number in
/tmp/turn, TERM ends the interface cleanly.
"""

import sys
import os

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import time
import threading
import json
import subprocess
import signal
import gc
from collections import OrderedDict
from core import *
import battery
import clock
import pages
import tv
import home
import music
import video
import settings
import small
import updates
import wifi
import nap
from player import Player
from notify import Notify
from recents import Tasks

HERE = os.path.dirname(os.path.abspath(__file__))


class Pics:
    """Finished pictures, the oldest dropped when they take more than 24 MB."""

    def __init__(self):
        self.d = OrderedDict()
        self.n = 0

    def clear(self):
        self.d.clear()
        self.n = 0

    def get(self, k):
        if k in self.d:
            self.d.move_to_end(k)
            return self.d[k]

    def put(self, k, v):
        self.d[k] = v
        self.n += v.w * v.h * 4
        while self.n > 24 << 20:
            _, o = self.d.popitem(last=False)
            self.n -= o.w * o.h * 4


SKY = {
    0: ("sun", "Clear"),
    1: ("sun", "Mostly clear"),
    2: ("partly", "Partly cloudy"),
    3: ("cloud", "Cloudy"),
}


def sky(c, day):
    """Weather code of the internet service (WMO) -> (icon, text)."""
    a = SKY.get(c) or (
        ("cloud", "Foggy") if c < 50 else ("rain", "Rain") if c < 95 else ("storm", "Thunderstorm")
    )
    return ("moon", "Clear night") if a[0] == "sun" and not day else a


class Tablet(Tasks, App):
    """The App with all services. There is one object of it, usually called `a` or `app`."""

    ringing = False

    def __init__(self):
        self.stir = threading.Event()
        self.resky = threading.Event()
        self.sky_at = 0
        super().__init__()
        self.pics = Pics()
        self.wifi_off = False
        self.wifi_job = False
        self.player = Player(self)
        self.music = music.Music(self)
        self.videos = video.Videos(self)
        self.updater = updates.Updater(self)
        self.route_now = None
        self.mix.set(self.cfg["volume"])
        self.set_route()
        self.notify = Notify(lambda m: self.post(lambda: self.arrived(m)), lambda: self.post(self.inval))
        self.tilt = hw.Tilt(lambda v: self.post(lambda: self.turned(v)))
        if self.cfg["rotate"]:
            self.tilt.on.set()
        self.alarms = clock.Alarms(self)
        self.power_log = battery.Log(self)
        H24[0] = self.cfg["h24"]
        if self.cfg["placetime"]:
            zone(self.cfg["tzoff"])
        # 19800 seconds is Indian time, the normal setting
        self.z = self.cfg["tzoff"] if self.cfg["placetime"] else 19800
        self.notify.title = self.cfg["tabname"]
        self.make_shade = home.Shade
        self.make_ambient = home.Ambient
        self.stack = [home.Home(self)]
        self.hurry()
        if hw.rd(tv.D + "mode", "panel") not in ("panel", ""):
            tv.show(False)
        threading.Thread(target=self.watch, daemon=True).start()
        threading.Thread(target=self.sky, daemon=True).start()
        self.nap = nap.Nap(self)

    def slept(self, sec, n):
        """Deep sleep lasted sec seconds: the monotonic clock stood still, so other times move up too."""
        super().slept(sec, n)
        A = self.alarms
        if A.end:
            A.end = A.end - sec
        if A.sw0:
            A.sw0 = A.sw0 - sec
        self.sky_at -= sec
        self.rings = [t - sec for t in getattr(self, "rings", [])]
        self.wakes = [t - sec for t in getattr(self, "wakes", [])]
        self.power_log.slept(sec)
        self.poll_net()

    # --- pages
    def launch(self, k, arg=None):
        """Open an app by its key, as in theme.APPS. An app that is still open comes back as it was.

        arg: the section, for Settings.
        """
        if arg is None and self.resume(k):
            return
        v = {
            "video": lambda: video.Browse(self),
            "music": lambda: music.Player(self),
            "radio": lambda: music.Radio(self),
            "photos": lambda: small.Photos(self),
            "notes": lambda: small.Notes(self),
            "list": lambda: small.List(self),
            "messages": lambda: small.Messages(self),
            "clock": lambda: clock.Clock(self),
            "settings": lambda: settings.Settings(self, arg or "wifi"),
        }[k]()
        v.key = k
        self.close_over()
        self.open(v, root=True)

    def now_playing(self):
        """Open the page of what is playing."""
        it = self.player.item
        if not it:
            return
        if it.kind == "film":
            if not isinstance(self.view, video.Watch):
                self.close_over()
                w = video.Watch(self, it.v, fresh=False)
                w.hold = 1
                self.open(w)
        else:
            self.launch("radio" if it.kind == "radio" else "music")

    def dock(self, c):
        home.dock(self, c)

    def place_video(self):
        self.videos.place()

    def live_picture(self):
        """True when the small player bar shows the running film."""
        return (
            self.turn == 0
            and self.player.kind == "film"
            and self.videos.live
            and self.player.state in ("playing", "paused")
        )

    def no_picture(self):
        """The hardware decoder did not work: go on with sound only."""
        self.videos.live = False
        self.say("No picture this time, sound only")
        self.inval()

    def artwork(self, it, size):
        """The small picture for track `it` in the given size, or None while there is none yet."""
        if it.kind == "film":
            return self.videos.picture(it.v, size)
        if it.kind == "radio":
            return None
        k = (it.src, size)
        p = self.pics.get(k)
        # looked for first: with many songs on the page the big covers do not all fit in memory
        if p:
            return p
        im = self.music.lib.cover(it)
        if im is None:
            return None
        if p is None:
            p = gfx.picture(gfx.cover(im, *size))
            self.pics.put(k, p)
        return p

    def playpause(self):
        if self.player.kind == "radio" and self.player.active:
            self.player.stop()
        else:
            self.player.toggle()

    def next(self):
        if self.player.kind == "radio":
            music.Radio.skip(self, 1)
        elif self.player.kind == "film":
            self.player.seek(self.player.pos() + 30)
        else:
            self.music.step(1)

    def prev(self):
        if self.player.kind == "radio":
            music.Radio.skip(self, -1)
        elif self.player.kind == "film":
            self.player.seek(self.player.pos() - 15)
        else:
            self.music.step(-1)

    def each_minute(self):
        for f in (self.alarms.minute, self.power_log.minute, self.undim, self.long_pause, self.short_log):
            try:
                f()
            except Exception as e:
                print("minute", repr(e)[:200], flush=True)

    def long_pause(self):
        """Paused for half an hour: the sound and video helpers may sleep."""
        if self.player.state != "paused":
            self.paused = 0
            return
        self.paused = getattr(self, "paused", 0) + 1
        # sooner when locked on battery, because a paused song keeps the tablet from deep sleep
        if self.paused > (30 if self.power == "on" or self.bat[1] else 3):
            film = self.player.kind == "film"
            self.player.rest()
            self.paused = 0
            if film and isinstance(self.view, video.Watch):
                self.view.fail("Paused for a long time", "Tap play to go on.")

    def short_log(self):
        """The log is kept in memory."""
        try:
            if os.path.getsize("/tmp/home.log") > 1 << 20:
                os.truncate("/tmp/home.log", 0)
        except OSError:
            pass

    def idle(self):
        if self.cfg["ambient"] and (self.bat[1] or not self.cfg["dimcharge"]):
            self.ambient()
        else:
            self.off()

    def working(self):
        """Video and updates need the full speed."""
        return (
            self.player.kind == "film"
            and self.player.state in ("playing", "buffering")
            or bool(self.updater.busy)
        )

    def undim(self):
        """The charger was pulled out: the dim clock does not stay on for hours."""
        if (
            self.power == "dim"
            and self.cfg["dimcharge"]
            and not self.bat[1]
            and time.monotonic() - self.dim_at > 240
        ):
            self.off()

    def wake(self):
        super().wake()
        self.stir.set()
        if time.monotonic() - self.sky_at > 1800:
            self.resky.set()

    def quiet(self):
        """True at night when "Quiet at night" is on."""
        h = time.localtime().tm_hour
        return self.cfg["quiet"] and (h >= 22 or h < 7)

    # --- switches
    def reset(self):
        self.cfg.reset()
        H24[0] = False
        self.bl.set(self.cfg["bright"])
        self.mix.set(self.cfg["volume"])
        self.set_route()
        self.sensor()
        self.placetime()
        self.resky.set()
        self.want = 0
        self.layout()
        self.say("Settings are back to normal")
        self.inval()

    def flipset(self, k, v=None):
        """Switch a setting on or off, or give it the value v."""
        self.cfg[k] = (not self.cfg[k]) if v is None else v
        self.inval()

    def set_bright(self, v, end):
        self.cfg["bright"] = round(5 + 95 * v)
        self.bl.set(self.cfg["bright"])
        if not self.over:
            self.inval()
        else:
            self.inval_over()

    def set_volume(self, v, end):
        self.mix.set(v * 100)
        self.cfg["volume"] = self.mix.pct
        if not self.over:
            self.inval()
        else:
            self.inval_over()
        if end and not self.player.active:
            self.player.tick()

    def toggle_rotate(self):
        self.flipset("rotate")
        (self.tilt.on.set if self.cfg["rotate"] else self.tilt.on.clear)()
        if not self.cfg["rotate"]:
            self.say("Locked this way up", 2)

    def turned(self, up):
        if not self.cfg["rotate"] or up == self.want:
            return
        self.want = up
        self.layout()

    def route(self):
        return self.route_now or "speaker"

    def set_route(self):
        """Send the sound to headphones or speaker, whichever fits the setting and the plug."""
        o = self.cfg["output"]
        r = "phones" if self.phones and o != "speaker" else "speaker"
        self.route_now = r
        if not self.ringing:
            self.mix.output(r == "phones")

    def set_output(self, k):
        if k == "phones" and not self.phones:
            self.say("Plug in headphones first")
            return
        self.cfg["output"] = "speaker" if k == "speaker" and self.phones else "auto"
        self.set_route()
        self.inval()

    def toggle_wifi(self):
        if self.wifi_job:
            return
        self.wifi_job = True
        self.wifi_off = not self.wifi_off
        off = self.wifi_off
        self.inval()
        self.inval_over()

        def f():
            with wifi._radio:  # after a possible return from deep sleep
                if off:
                    wifi.quit()
                else:
                    wifi.start()
                    wifi.ctrl("RECONNECT")
                    if wifi.wait_joined(25) == "ok":
                        wifi.dhcp()

        def ok(r):
            self.wifi_job = False
            self.poll_net()

        self.bg(f, ok, lambda e: ok(0), net=True)

    # --- things that change by themselves
    def poll_net(self):
        """Look at WiFi, battery and headphones in a helper thread and draw what changed."""

        def ok(r):
            n, sig, bat, ph = r
            if (n, sig, bat) != (self.net, self.sig, self.bat):
                full = n[2] != self.net[2]
                if full and n[2]:
                    self.notify.kick.set()
                    self.resky.set()
                self.net, self.sig, self.bat = n, sig, bat
                self.inval(None if full or isinstance(self.view, settings.Settings) else (0, 0, W, T.STATUS))
                if self.over:
                    self.inval_over()
            if ph != self.phones:
                self.phones = ph
                if self.cfg["output"] == "speaker":
                    self.cfg["output"] = "auto"
                self.set_route()
                if self.power == "on":
                    self.say("Headphones connected" if ph else "Playing through the speaker", 2)
                self.inval()

        self.bg(lambda: (wifi.status(), hw.signal(), hw.battery(), hw.phones()), ok)

    def watch(self):
        """Thread: looks at the hardware every few seconds, less often when nobody uses the tablet."""
        n = 0
        while True:
            if n % 3 == 0 or hw.phones() != self.phones:
                self.post(self.poll_net)
            # cable pulled out
            if tv.on and not tv.found():
                self.post(lambda: pages.to_tv(self, False))
            n += 1
            self.stir.clear()
            if self.stir.wait(
                2
                if self.power == "on" or tv.on
                else 3 if self.player.state in ("playing", "buffering") else 10 if self.power == "dim" else 30
            ):
                n = 0

    def sky(self):
        """Thread: fetches the weather every half hour while it can be seen."""
        gap = 60
        while True:
            self.resky.clear()
            # nobody is looking; waking up asks again
            if self.power == "off" and self.sky_at and not self.cfg["placetime"]:
                self.resky.wait()
                continue
            p = self.cfg["place"]
            F = self.cfg["fahrenheit"]
            try:
                r = json.loads(
                    video.get(
                        "https://api.open-meteo.com/v1/forecast?latitude=%.3f&longitude=%.3f"
                        "&current=temperature_2m,weather_code,is_day&timezone=auto%s"
                        % (p[1], p[2], "&temperature_unit=fahrenheit" if F else "")
                    )
                )
                j = r["current"]
                self.post(lambda o=int(r.get("utc_offset_seconds", 19800)): self.placetime(o))
                i, t = sky(j["weather_code"], j["is_day"])
                w = ("%d°" % round(j["temperature_2m"]), i, t)
                self.post(lambda w=w: (setattr(self, "weather", w), self.inval()))
                self.sky_at = time.monotonic()
                gap = 60
                self.resky.wait(1800)
            except Exception:
                self.resky.wait(gap)
                gap = min(900, gap * 2)

    def placetime(self, off=None):
        """The clock follows the weather place only when asked to."""
        if off is not None:
            self.cfg["tzoff"] = off
        z = self.cfg["tzoff"] if self.cfg["placetime"] else 19800
        if z != getattr(self, "z", 19800):
            self.z = z
            zone(z)
            self.minute = ""
            self.inval()

    def ago(self, t):
        """How long ago t was: 'just now', '5 min ago', a time or a date."""
        d = time.time() - t
        if d < 90:
            return "just now"
        if d < 3600:
            return "%d min ago" % (d // 60)
        if time.strftime("%j", time.localtime(t)) == time.strftime("%j"):
            return time.strftime("%I:%M %p", time.localtime(t)).lstrip("0")
        return time.strftime("%d %b", time.localtime(t)).lstrip("0")

    def arrived(self, m):
        """A new family message: light the screen and show a banner, unless it is night or a flood."""
        self.unread = 0 if isinstance(self.view, small.Messages) and self.power == "on" else self.unread + 1
        now = time.monotonic()
        self.rings = [t for t in getattr(self, "rings", []) if now - t < 3600]
        if m.get("ring") and self.cfg["ringok"] and len(self.rings) < 3:
            self.rings.append(now)
            self.alarms.ring(m["text"][:40], "Message from " + m["title"], False)
            self.inval()
            return
        if self.quiet():
            self.inval()
            return
        if any(isinstance(o, clock.Ringing) for o in self.over):
            self.inval()
            return
        self.wakes = [t for t in getattr(self, "wakes", []) if now - t < 3600]
        # a flood of messages does not keep the screen lit
        if self.power != "on" and (
            len([t for t in self.wakes if now - t < 600]) >= 5 or not self.bat[1] and len(self.wakes) >= 8
        ):
            self.inval()
            return
        if self.power != "on":
            self.wakes.append(now)
        was = "off" if self.dozing else self.power
        self.wake()
        self.doze(25, was)
        self.banner = home.Banner(self, m)
        self.after(12, lambda b=self.banner: self.banner is b and self.unbanner())
        n = time.monotonic()
        if n - getattr(self, "rang", -99) > 10:
            self.rang = n
            self.player.chime()
        self.inval()

    def unbanner(self):
        self.banner = None
        self.inval()

    def goodbye(self, t):
        """The last picture before a restart."""
        self.close_over()
        self.say(t, 60)
        f = self.surf
        f.clip()
        f.clear(FULL, T.CANVAS)
        f.text(W / 2, H / 2, t, 22, "m", T.TEXT, "m")
        g.g_present(self.fb, f.p, 0, 0, W, H, self.turn, 255)
        self.power = "off"

    def leaving(self):
        """Save everything and stop the media engine."""
        self.nap.stop = True
        hw.wr("/sys/power/wake_lock", "hcl_linux")
        self.pace.set(True)
        self.cfg.save()
        self.power_log.save()
        hw.flush()
        self.player.stop()
        p = self.player.p
        try:
            p.stdin.close()
            p.wait(2)
        except Exception:
            p.kill()


if __name__ == "__main__":
    os.umask(0o077)
    import glob

    [os.chmod(p, 0o600) for p in glob.glob("/etc/hcl*") if os.path.isfile(p)]
    subprocess.run(["killall", "-q", "-9", "ffmpeg", "aplay"])
    a = Tablet()
    signal.signal(signal.SIGTERM, lambda *_: (a.leaving(), os._exit(0)))

    def report(*_):
        """For `kill -USR1`: writes the measurements to /tmp/stats."""
        f = lambda l: (
            {
                "n": len(l),
                "median_ms": round(sorted(l)[len(l) // 2] * 1000, 1),
                "worst_ms": round(max(l) * 1000, 1),
            }
            if l
            else None
        )
        open("/tmp/stats", "w").write(
            json.dumps(
                {
                    "touch": f(a.lat),
                    "draw": f(a.frames),
                    "ram": hw.memory(),
                    "player": [a.player.kind, a.player.state, a.player.stats],
                    "view": type(a.view).__name__,
                    "power": a.power,
                    "nap": [a.nap.naps, round(a.nap.total), a.nap.why, a.nap.bad, a.nap.fails],
                    "untouched": round(time.monotonic() - a.touched),
                    "dozing": a.dozing,
                }
            )
        )

    signal.signal(signal.SIGUSR1, report)
    # testing: turn without the sensor
    signal.signal(
        signal.SIGHUP,
        lambda *_: a.post(lambda: (setattr(a, "want", int(hw.rd("/tmp/turn", "0"))), a.layout())),
    )
    if os.path.exists("/tmp/profile-on"):  # for tuning: profiles until USR2 arrives
        import cProfile
        import pstats

        pr = cProfile.Profile()

        def prof(*_):
            pr.disable()
            f = open("/tmp/profile", "w")
            pstats.Stats(pr, stream=f).sort_stats("tottime").print_stats(22)
            f.close()
            pr.clear()
            pr.enable()

        signal.signal(signal.SIGUSR2, prof)

    def alive():
        """For the start script: this version works."""
        open("/tmp/ui.ok", "w").write("1")
        import spare

        spare.started()
        if not spare.active():
            if updates.proven():
                setattr(a.updater, "ready", False)

    import spare

    if spare.active():
        a.after(4, lambda: spare.offer(a))
    a.after(40, alive)
    if os.path.exists("/tmp/profile-on"):
        pr.enable()
    # what exists now lives for ever, so the garbage collector need not look at it again
    gc.collect()
    gc.freeze()
    a.run()
