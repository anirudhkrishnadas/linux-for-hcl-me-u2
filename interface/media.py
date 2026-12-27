#!/usr/bin/python3
"""The media engine: a separate process, so nothing on the screen can disturb sound or picture.

player.py starts it and sends one JSON line for each request; it answers in JSON lines.
Requests: play, pause, stop, fx (a short sound).

Sound:    ffmpeg decodes (inside the jail), this feeds the sound chip in steady blocks of 2048 samples.
          Small blocks crackle.
Picture:  H.264 goes undecoded to the tablet's hardware decoder, which shows it on a layer beneath the
          interface. The sound is the master clock.

Classes: Chip is the ALSA output, Picture the hardware decoder, Job one thing being played.
"""

import sys
import os
import json
import time
import threading
import subprocess
import ctypes
import fcntl
import struct
import collections
import math
import array
from card import card
from ctypes import c_void_p as P, c_int as I, c_long as L, c_ulong as UL, c_uint as U, byref

HERE = os.path.dirname(os.path.abspath(__file__))
lib = ctypes.CDLL(HERE + "/libgfx.so")
a = ctypes.CDLL("libasound.so.2")
MUSIC = "acompressor=threshold=0.1:ratio=4:attack=10:release=200:makeup=3,alimiter=limit=0.95:level=false"
# already loud; the small speaker rattles on deep bass
FILM = "aresample=48000,highpass=f=180,highpass=f=180,alimiter=limit=0.7:attack=5:release=100:level=false"
RATE = 48000
BLOCK = 2048
BUF = 16384
out = sys.stdout
olock = threading.Lock()


def say(**k):
    """One answer line to the interface."""
    with olock:
        out.write(json.dumps(k) + "\n")
        out.flush()


def wr(p, v):
    try:
        with open(p, "w") as f:
            f.write(str(v))
            return True
    except OSError:
        return False


def rd(p):
    try:
        with open(p) as f:
            return f.read().strip()
    except OSError:
        return ""


a.snd_pcm_open.argtypes = [P, ctypes.c_char_p, I, I]
a.snd_pcm_writei.argtypes = [P, ctypes.c_char_p, UL]
a.snd_pcm_writei.restype = L
a.snd_pcm_delay.argtypes = [P, P]
for n in (
    "close",
    "prepare",
    "drop",
    "drain",
    "hw_params_malloc",
    "sw_params_malloc",
    "hw_params_free",
    "sw_params_free",
    "start",
    "state",
):
    getattr(a, "snd_pcm_" + n).argtypes = [P]
for n in ("hw_params_any", "hw_params", "sw_params_current", "sw_params"):
    getattr(a, "snd_pcm_" + n).argtypes = [P, P]
for n in ("access", "format", "channels"):
    getattr(a, "snd_pcm_hw_params_set_" + n).argtypes = [P, P, U]
for n in ("rate", "period_size", "buffer_size"):
    getattr(a, "snd_pcm_hw_params_set_%s_near" % n).argtypes = [P, P, P, P][: 3 if n == "buffer_size" else 4]
a.snd_pcm_sw_params_set_start_threshold.argtypes = [P, P, UL]
a.snd_pcm_nonblock.argtypes = [P, I]


class Chip:
    """The sound chip: 48000 Hz, stereo, 16 bit, opened anew for every track.

    The bare numbers are ALSA constants: access 3 = interleaved, format 2 = signed 16 bit little endian.
    """

    def __init__(self):
        self.h = P()
        e = -1
        for _ in range(40):  # someone else may just be letting go of it
            e = a.snd_pcm_open(byref(self.h), b"plughw:0,0", 0, 1)
            if e == 0:
                break
            time.sleep(0.05)
        if e:
            raise OSError("sound chip busy")
        a.snd_pcm_nonblock(self.h, 0)
        h = P()
        a.snd_pcm_hw_params_malloc(byref(h))
        a.snd_pcm_hw_params_any(self.h, h)
        a.snd_pcm_hw_params_set_access(self.h, h, 3)
        a.snd_pcm_hw_params_set_format(self.h, h, 2)
        a.snd_pcm_hw_params_set_channels(self.h, h, 2)
        r = U(RATE)
        a.snd_pcm_hw_params_set_rate_near(self.h, h, byref(r), None)
        p = UL(BLOCK)
        a.snd_pcm_hw_params_set_period_size_near(self.h, h, byref(p), None)
        b = UL(BUF)
        a.snd_pcm_hw_params_set_buffer_size_near(self.h, h, byref(b))
        if a.snd_pcm_hw_params(self.h, h) < 0:
            a.snd_pcm_close(self.h)
            raise OSError("sound settings refused")
        a.snd_pcm_hw_params_free(h)
        w = P()
        a.snd_pcm_sw_params_malloc(byref(w))
        a.snd_pcm_sw_params_current(self.h, w)
        a.snd_pcm_sw_params_set_start_threshold(self.h, w, BLOCK * 6)
        a.snd_pcm_sw_params(self.h, w)
        a.snd_pcm_sw_params_free(w)

    def write(self, b):
        """Hand over one block; waits while the buffer is full."""
        return a.snd_pcm_writei(self.h, b, len(b) // 4)

    def delay(self):
        """How many samples are still waiting to be heard."""
        d = L()
        return max(0, d.value) if a.snd_pcm_delay(self.h, byref(d)) == 0 else 0

    def reset(self):
        """Start again after the sound ran dry."""
        a.snd_pcm_prepare(self.h)

    def go(self):
        a.snd_pcm_start(self.h)

    def finish(self):
        """Wait until everything was heard."""
        a.snd_pcm_drain(self.h)

    def close(self):
        a.snd_pcm_drop(self.h)
        a.snd_pcm_close(self.h)


# --- hardware picture
TS = "/sys/class/tsync/"
VD = "/sys/class/video/"
W4 = lambda n: 0x40045300 | n


class Picture:
    """Feeds H.264 to the tablet's decoder and keeps it in step with the sound.

    ffmpeg only packs it as a transport stream, it does not decode. Hardware specific: /dev/amstream_mpts and
    the tsync and video folders under /sys/class belong to the Amlogic video driver.
    """

    def __init__(self, cmd, w, h, fps, inp):
        wr(TS + "enable", 1)
        wr(VD + "blackout_policy", 1)
        wr(VD + "disable_video", 0)
        self.f = None
        for _ in range(40):
            try:
                self.f = os.open("/dev/amstream_mpts", os.O_RDWR | os.O_NONBLOCK)
                break
            except OSError:
                time.sleep(0.05)
        if self.f is None:
            raise OSError("decoder busy")
        try:
            self.setup(cmd, w, h, fps, inp)
        except Exception:
            os.close(self.f)
            wr(TS + "enable", 0)
            raise

    def setup(self, cmd, w, h, fps, inp):
        """Tell the decoder what comes (H.264, stream number 0x100, size and speed), then start feeding.

        W4(n) makes the ioctl number that sets a 4-byte value of the amstream driver.
        """
        fcntl.ioctl(self.f, W4(4), 2)  # video format: H.264
        fcntl.ioctl(self.f, W4(6), 0x100)  # number of the video stream in the transport stream
        # width, height and length of one picture in 1/96000 second
        fcntl.ioctl(
            self.f, W4(10), bytearray(struct.pack("<7IxxxxQ", 4, w, h, int(96000 / (fps or 25)), 0, 0, 0, 0))
        )
        fcntl.ioctl(self.f, 0x5311, 0)  # everything is set: open the port
        self.p = subprocess.Popen(cmd, stdin=inp, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if inp is not subprocess.DEVNULL:
            inp.close()
        self.dead = False
        self.done = False
        self.t = threading.Thread(target=self.feed, daemon=True)
        self.t.start()
        self.held = False

    def feed(self):
        """Thread: from ffmpeg to the decoder. Not blocking, so that close() always works."""
        b = b""
        while not self.dead:
            if not b:
                b = self.p.stdout.read1(65536)
                if not b:
                    self.done = True
                    return
            try:
                n = os.write(self.f, b)
                b = b[n:]
            except BlockingIOError:
                time.sleep(0.04)
            except OSError:
                return

    def ready(self):
        """True once the first picture was decoded."""
        return int(rd(TS + "pts_video") or "0", 16) not in (0, 0xFFFFFFFF)

    def pause(self, on):
        self.held = on
        wr(TS + "event", "VIDEO_PAUSE:0x%x" % on)

    def sync(self, sec):
        """Tell the decoder's clock which moment is being heard; corrects it when it is off by 50 ms or
        more.
        """
        want = int(sec * 90000) & 0xFFFFFFFF  # video clocks count 90000 a second
        now = int(rd(TS + "pts_pcrscr") or "0", 16)
        off = (now - want) / 90
        if abs(off) > 50:
            wr(TS + "pts_pcrscr", "0x%x" % want)
        return off

    def close(self):
        self.dead = True
        self.p.kill()
        self.p.wait()
        self.t.join(2)
        os.close(self.f)
        wr(TS + "enable", 0)


class Job:
    """One thing being played. read() fills `blocks` in one thread, run() empties it in another.

    The lock protects blocks, paused, eof and dead.
    """

    def __init__(self, q):
        self.q = q
        self.id = q["id"]
        self.lock = threading.Condition()
        self.blocks = collections.deque()
        self.eof = False
        self.dead = False
        self.paused = q.get("paused", False)
        self.state = ""
        self.at = float(q.get("at", 0))
        self.heard = self.at
        self.p = self.pic = None
        self.off = 0
        self.gaps = 0
        threading.Thread(target=self.run, daemon=True).start()

    @staticmethod
    def source(u):
        """(name for ffmpeg, its stdin).

        Files on the card are opened here and handed over open, because the jail cannot see the card.
        """
        if u.startswith("http"):
            return u, subprocess.DEVNULL
        return "fd:", card(u)

    def net(self, u):
        """More ffmpeg options for an internet stream: allowed protocols, reconnecting, checked
        certificates.
        """
        if u.startswith("http"):
            return (
                [
                    "-protocol_whitelist",
                    "http,https,tls,tcp,crypto,data",
                    "-user_agent",
                    "u2-linux/1.0",
                    "-rw_timeout",
                    "15000000",
                ]
                + [
                    "-reconnect",
                    "1",
                    "-reconnect_streamed",
                    "1",
                    "-reconnect_on_network_error",
                    "1",
                    "-reconnect_delay_max",
                    "4",
                ]
                + (
                    ["-tls_verify", "1", "-ca_file", "/etc/ssl/certs/ca-certificates.crt"]
                    if u.startswith("https")
                    else []
                )
            )
        return []

    def set(self, st, **k):
        """Remember and report a new state."""
        if st != self.state or k:
            self.state = st
            say(id=self.id, state=st, pos=self.heard, **k)

    def read(self):
        """Thread: takes decoded sound from ffmpeg, at most 70 blocks ahead."""
        while not self.dead:
            b = self.p.stdout.read(BLOCK * 4)
            with self.lock:
                if not b:
                    self.eof = True
                    self.lock.notify_all()
                    return
                self.lock.wait_for(lambda: len(self.blocks) < 70 or self.dead)
                self.blocks.append(b)
                self.lock.notify_all()

    def run(self):
        """Thread: plays from start to end.

        `wrote` counts the samples given to the chip and chip.delay() those not heard yet, so `heard` is
        exact. On pause the chip is closed at once, and what was not heard yet goes back to the front of the
        queue.
        """
        q = self.q
        chip = None
        try:
            self.set("buffering")
            seek = ["-ss", "%.2f" % self.at] if self.at else []
            jail = [HERE + "/jail"]
            ff = ["nice", "-n", "-2", *jail, "ffmpeg", "-nostdin", "-v", "error"]
            name, inp = self.source(q["audio"])
            self.p = subprocess.Popen(
                ff
                + self.net(q["audio"])
                + seek
                + [
                    "-i",
                    name,
                    "-map",
                    "0:a:0",
                    "-af",
                    FILM if q.get("loud") else MUSIC,
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    "-f",
                    "s16le",
                    "pipe:1",
                ],
                stdin=inp,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            if inp is not subprocess.DEVNULL:
                inp.close()
            threading.Thread(target=self.read, daemon=True).start()
            if q.get("video"):
                v = q["video"]
                try:
                    name, inp = self.source(v["url"])
                    self.pic = Picture(
                        [*jail, "ffmpeg", "-nostdin", "-v", "error"]
                        + self.net(v["url"])
                        + ["-copyts"]
                        + seek
                        + [
                            "-i",
                            name,
                            "-map",
                            "0:v:0",
                            "-c:v",
                            "copy",
                            "-bsf:v",
                            "h264_mp4toannexb",
                            "-f",
                            "mpegts",
                            "-mpegts_start_pid",
                            "0x100",
                            "-muxdelay",
                            "0",
                            "-muxpreload",
                            "0",
                            "-mpegts_copyts",
                            "1",
                            "pipe:1",
                        ],
                        v["w"],
                        v["h"],
                        v.get("fps"),
                        inp,
                    )
                except OSError as e:
                    say(id=self.id, state="buffering", pos=self.at, nopicture=str(e))
            chip = Chip()
            self.chip = chip
            old = collections.deque()
            wrote = 0
            base = self.at
            fill = True
            t = 0
            seen = False
            while not self.dead:
                if self.paused:  # stop at once, but remember what was not heard yet
                    d = chip.delay()
                    self.heard = base + (wrote - d) / RATE
                    chip.close()
                    chip = None
                    if self.pic:
                        self.pic.pause(1)
                    keep = []
                    n = 0
                    while old and n < d:
                        b = old.pop()
                        keep.insert(0, b)
                        n += len(b) // 4
                    if keep and n > d:
                        keep[0] = keep[0][(n - d) * 4 :]
                    with self.lock:
                        self.blocks.extendleft(reversed(keep))
                    wrote -= d
                    old.clear()
                    self.set("paused")
                    with self.lock:
                        self.lock.wait_for(lambda: self.dead or not self.paused)
                    if self.dead:
                        break
                    chip = Chip()
                    if self.pic:
                        self.pic.pause(0)
                    fill = True
                if fill:  # collect a little before starting
                    if not self.eof and len(self.blocks) < 8:
                        self.set("buffering")
                    with self.lock:
                        self.lock.wait_for(
                            lambda: len(self.blocks) >= 8 or self.eof or self.dead or self.paused
                        )
                    if self.pic and not seen:
                        e = time.time() + 8
                        while not self.pic.ready() and time.time() < e and not self.dead:
                            time.sleep(0.03)
                        seen = True
                    if self.dead or self.paused:
                        continue
                    fill = False
                with self.lock:
                    b = self.blocks.popleft() if self.blocks else None
                    self.lock.notify_all()
                if b is None:
                    if self.eof:
                        if wrote - 0 < BLOCK * 6:
                            chip.go()
                        if wrote:
                            chip.finish()
                        break
                    if chip.delay() < BLOCK * 2:
                        fill = True
                        self.gaps += 1
                        if self.pic:
                            self.pic.pause(1)
                        self.set("buffering")
                        chip.reset()
                    else:
                        time.sleep(0.02)
                    if fill and self.pic:
                        with self.lock:
                            self.lock.wait_for(lambda: len(self.blocks) >= 24 or self.eof or self.dead)
                        self.pic.pause(0)
                    continue
                # a short sound is waiting: mix a block of it into the music
                global fx
                if fx:
                    m = ctypes.create_string_buffer(b, len(b))
                    n = min(len(b), len(fx))
                    lib.g_mix16(m, fx[:n], n // 2)
                    b = m.raw
                    fx = fx[n:]
                r = chip.write(b)
                if r < 0:
                    self.gaps += 1
                    chip.reset()
                    r = chip.write(b)
                wrote += len(b) // 4
                old.append(b)
                if len(old) > 12:
                    old.popleft()
                self.heard = base + (wrote - chip.delay()) / RATE
                if self.state != "playing" and wrote >= BLOCK * 6:
                    self.set("playing")
                if self.pic and self.state == "playing" and time.time() - t > 0.4:
                    t = time.time()
                    self.off = self.pic.sync(self.heard)
            if not self.dead:
                # stopped well before the end: the connection broke
                d = q.get("dur") or 0
                short = d and self.heard < d - max(8, d * 0.04)
                good = (wrote > RATE // 2 or self.at > 0) and not short and q["kind"] != "radio"
                self.set("ended" if good else "error", why="" if good else "cut" if wrote else "silent")
        except Exception as e:
            print("media", repr(e), file=sys.stderr, flush=True)
            if not self.dead:
                self.set("error", why=str(e))
        finally:
            for x in (self.p,):
                if x:
                    if x.poll() is None:
                        x.kill()
                    x.wait()
            if self.pic:
                self.pic.close()
            if chip:
                chip.close()
            self.finished = True

    finished = False

    def pause(self, on):
        with self.lock:
            self.paused = on
            self.lock.notify_all()

    def kill(self):
        with self.lock:
            self.dead = True
            self.lock.notify_all()
        if self.p:
            self.p.kill()
        t = time.time()
        while not self.finished and time.time() - t < 4:
            time.sleep(0.01)


def tone(notes, n, vol, decay):
    """A few notes in a row as raw stereo sound; each one fades away."""
    return array.array(
        "h",
        [
            int(vol * math.exp(-decay * i / n) * math.sin(2 * math.pi * f * i / RATE) * min(1, i / 200))
            for f in notes
            for i in range(n)
            for _ in (0, 1)
        ],
    ).tobytes()


fx = b""  # rest of a short sound that is being mixed into the music
job = None
SOUND = {}


def effect(name):
    """Play a short sound: mixed into the music, or alone when nothing plays."""
    global fx
    if name not in SOUND:
        if name == "chime":
            SOUND[name] = tone((784, 1047), 15000, 15000, 4)
        elif name == "alarm":
            SOUND[name] = tone((988, 784, 988, 784), 8000, 22000, 1.2)
        else:
            SOUND[name] = tone((660,), 3000, 9000, 5)
    if job and not job.finished and job.state == "playing":
        fx = SOUND[name]
    elif not job or job.finished or job.state == "paused":
        c = Chip()
        d = SOUND[name] + bytes(BLOCK * 4 * 6)
        for i in range(0, len(d), BLOCK * 4):
            c.write(d[i : i + BLOCK * 4])
        c.finish()
        c.close()


want = []
bell = threading.Event()


def ringer():
    """Little sounds have their own thread, and repeats are dropped."""
    while True:
        bell.wait()
        bell.clear()
        while want:
            n = want[0]
            try:
                effect(n)
            except Exception as e:
                print("fx", repr(e), file=sys.stderr, flush=True)
            want.pop(0)


live = threading.Event()


def beat():
    """Thread: reports the position once a second while something plays."""
    while True:
        time.sleep(1)
        j = job
        # nothing plays: sleep until something does
        if not j or j.finished:
            live.clear()
            live.wait()
        if j and j.state == "playing" and not j.finished:
            say(id=j.id, state="playing", pos=j.heard, off=round(j.off), gaps=j.gaps, ready=len(j.blocks))


if __name__ == "__main__":
    threading.Thread(target=beat, daemon=True).start()
    threading.Thread(target=ringer, daemon=True).start()
    wr(TS + "enable", 0)
    for line in sys.stdin:
        q = json.loads(line)
        op = q["op"]
        try:
            if op == "play":
                if job:
                    job.kill()
                job = Job(q)
                live.set()
            elif op == "stop":
                if job:
                    job.kill()
                job = None
                say(id=q.get("id", 0), state="idle", pos=0)
            elif op == "pause":
                if job:
                    job.pause(q["on"])
            elif op == "fx":
                if q["name"] not in want:
                    want.append(q["name"])
                bell.set()
        except Exception as e:
            print("engine", repr(e), file=sys.stderr, flush=True)
    if job:
        job.kill()
