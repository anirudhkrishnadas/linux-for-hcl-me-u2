"""Deep sleep: a locked tablet on battery stops everything except the memory and the clock chip.

The Lock button wakes it, and so does the clock chip: just before the next alarm, or to look for family
messages.

Measured facts this is built on:
  * About 3 in 10 readings of the clock chip come back as 0, and setting its alarm then fails without an
    error. So readings are repeated and the alarm is read back before sleeping.
  * The WiFi driver only comes back with the screen, so it is taken out before sleeping.

Main functions: rtc() reads the clock chip, arm() sets its alarm, Nap.run() is the thread that decides.
"""

import ctypes
import fcntl
import os
import re
import struct
import threading
import time
import hw
import notify
import wifi
from time import monotonic as mono

RTC = "/sys/class/rtc/rtc0/since_epoch"
LOCK = "hcl_linux"
BORN = 1798156800  # 25 December 2026: an earlier date can only be wrong
# for testing: also sleeps with the cable in, and looks for messages after so many seconds
TEST = int(os.environ.get("HCL_NAP", "0"))
libc = ctypes.CDLL(None)


def rtc():
    """Seconds since 1970, or 0 when the clock chip does not answer; two readings must agree."""
    was = 0
    for _ in range(50):
        try:
            a = int(hw.rd(RTC, "0"))
        except ValueError:
            a = 0
        if BORN < a < BORN + 10**9:  # sometimes it answers with all ones, the year 2106
            if 0 <= a - was <= 1:
                return a
            was = a
        time.sleep(0.003)
    return 0


def offset():
    """How far the system clock is ahead of the chip, measured when the chip's second changes."""
    a = rtc()
    for _ in range(200):
        b = rtc()
        t = time.time()
        if a and b == a + 1:
            return t - b
        a = b
        time.sleep(0.004)


def armed():
    """Seconds until the clock chip wakes the tablet, read back from the chip; 0 if that is not certain.

    The driver prints its registers to the kernel log when rtc_reg_log is read, so the number is taken from
    there (klogctl 3 = read the log).
    """
    for _ in range(12):
        hw.rd("/sys/class/aml_rtc/rtc_reg_log")
        b = ctypes.create_string_buffer(1 << 18)
        n = libc.klogctl(3, b, len(b) - 1)
        r = re.findall(rb"RTC_GPO_COUNTER : 0x([0-9a-f]+)", b.raw[max(0, n - 4000) : n])
        v = int(r[-1], 16) if r else 0
        if v:
            # bit 21: the alarm is on; the lower 20 bits are the seconds left
            return v & 0xFFFFF if v & 0x200000 else 0
    return 0


def arm(sec):
    """Set the alarm of the clock chip. True only when the chip itself says that it will wake in time.

    0x4028700F is RTC_WKALM_SET, with the structure rtc_wkalrm packed by hand.
    """
    sec = max(8, min(int(sec), 86400))
    for _ in range(12):
        n = rtc()
        if not n:
            return False
        g = time.gmtime(n + sec)
        try:
            f = os.open("/dev/rtc0", os.O_RDONLY)
            try:
                fcntl.ioctl(
                    f,
                    0x4028700F,
                    struct.pack(
                        "<BBxx9i",
                        1,
                        0,
                        g.tm_sec,
                        g.tm_min,
                        g.tm_hour,
                        g.tm_mday,
                        g.tm_mon - 1,
                        g.tm_year - 1900,
                        0,
                        0,
                        0,
                    ),
                )
            finally:
                os.close(f)
        except OSError:
            time.sleep(0.05)
            continue
        if max(1, sec - 10) <= armed() <= sec + 5:
            return True
    return False


class Nap:
    """The thread that puts the tablet to sleep. `why` says what keeps it awake."""

    GRACE = 30  # seconds after locking, so that a quick look again is instant

    def __init__(self, app):
        self.app = app
        self.dark = threading.Event()
        self.lit = threading.Event()
        self.lit.set()
        self.stir = threading.Event()
        self.fails = 0
        self.bad = 0
        self.looked = mono()
        self.synced = mono()
        self.total = 0
        self.naps = 0
        self.why = ""
        self.off = False
        self.ahead = None
        self.short = 0
        self.stop = False
        hw.wr("/sys/power/wake_lock", LOCK)
        threading.Thread(target=self.run, daemon=True).start()

    def screen(self, on):
        """From the screen's thread."""
        if on:
            self.dark.clear()
            self.lit.set()
        else:
            self.bad = 0
            self.lit.clear()
            self.dark.set()

    def gap(self):
        """Seconds between two looks for messages; 0 = never."""
        m = 0 if self.app.wifi_off or not notify.topic() else self.app.cfg["check"]
        if not m:
            return 0
        if TEST:
            return TEST
        return min(m * 60 * 2 ** min(self.fails, 2), max(3600, m * 60))  # no WiFi around: looks less often

    def busy(self):
        """Why it must stay awake now; '' when it may sleep."""
        a = self.app
        p = a.player
        if not a.cfg["deep"]:
            return "switched off"
        if hw.battery()[1] and not TEST:
            return "charging"
        if a.power != "off" or a.over:
            return "in use"
        if p.state in ("playing", "buffering", "paused"):
            return "sound"
        if a.working() or a.updater.busy or a.wifi_job or hw.later:
            return "working"
        if hw.rd("/sys/class/display/mode", "panel") not in ("panel", ""):
            return "tv"
        if self.bad >= 3:
            return "trouble"
        # it may be repairing the main one
        if os.path.exists("/run/spare"):
            return "spare system"
        w = self.until()
        return "soon" if w is not None and w < 75 else ""

    def until(self):
        """Seconds until the next alarm, timer or snooze; None without any."""
        L = a = self.app.alarms
        t = []
        n = a.next()
        if n:
            t.append(n[0] * 60 - time.time() % 60)
        if a.end:
            t.append(a.end - mono())
        t += [z[0] - time.time() for z in list(a.naps)]
        return min(t) if t else None

    def run(self):
        """Thread: waits for the dark screen, then sleeps again and again until somebody wakes the tablet."""
        # the start-up may still be bringing WiFi up
        self.lit.wait(1)
        time.sleep(20)
        first = True
        while True:
            try:
                if first:
                    first = False
                    self.recover()
                self.dark.wait()
                if self.lit.wait(self.GRACE):
                    continue
                self.why = self.busy()
                while not self.why and not self.lit.is_set():
                    self.once()
                    self.why = self.why or self.busy()
            except Exception as e:
                self.bad += 1
                print("nap", type(e).__name__, str(e)[:120], flush=True)
            hw.wr("/sys/power/wake_lock", LOCK)
            try:
                self.back(True)
            except Exception as e:  # tried again on the next round
                self.off = True
                print("nap wifi", type(e).__name__, flush=True)
            if self.app.notify.held:
                self.app.notify.hold(False)
            # another try later, not only after the next lock
            if self.why == "trouble":
                self.lit.wait(900)
                self.bad = 0
            elif self.off:
                time.sleep(5)
                if self.off:
                    self.again()
            else:
                self.lit.wait(20)

    def again(self):
        try:
            self.back(True)
        except Exception as e:
            print("nap wifi", type(e).__name__, flush=True)

    def recover(self):
        """The interface was restarted while WiFi was out."""
        if not wifi.there() or not wifi.running() and not self.app.wifi_off:
            self.off = True
            self.back(True)

    def back(self, stay=False):
        """WiFi on again, unless the user switched it off. stay: keeps trying to join in the background."""
        if not self.off:
            return True
        a = self.app
        self.off = False
        if a.wifi_off:
            wifi.load()
            return False
        ok = wifi.on(stay)
        # switched off meanwhile
        if a.wifi_off:
            wifi.quit()
            ok = False
        a.post(a.poll_net)
        return ok

    def once(self):
        """One sleep, and what is due after it."""
        a = self.app
        if not a.notify.held:
            a.notify.hold(True)
            self.looked = mono()
        if not self.off:
            self.off = True
            if not wifi.off():
                self.bad += 1
                self.why = "wifi"
                return
        slept = self.sleep()
        # somebody pressed the button; run() brings WiFi back
        if self.lit.is_set():
            return
        if slept > 0:
            self.bad = self.short = 0
        elif slept < 0 and self.short < 20:  # woken at once by something small
            self.short += 1
            return
        else:
            self.bad += 1
            self.lit.wait(5)
            return
        g = self.gap()
        if g and mono() - self.looked >= g - 5 and not self.busy():
            self.look()

    def look(self):
        """New family messages?"""
        a = self.app
        self.looked = mono()
        ok = self.back() and a.notify.check(self.gap() + 300)
        if ok and mono() - self.synced > 43200:
            self.synced = mono()
            wifi.set_clock(600)
            self.ahead = None
        self.fails = 0 if ok else self.fails + 1
        self.lit.wait(1.5)  # a message lights the screen

    def rr(self, n):
        """Give this thread real-time priority n; 0 gives it back.

        musl has no working sched_setscheduler, so the kernel is asked directly: system call 156 on ARM, where
        policy 2 is SCHED_RR and 0 is the normal one.
        """
        return libc.syscall(156, 0, 2 if n else 0, ctypes.byref(ctypes.c_int(n)))

    def sleep(self):
        """One deep sleep. Returns the seconds slept; 0 if it did not come to it, -1 if it was over at once.

        Letting go of the wake lock allows the kernel to sleep. mono() stands still meanwhile and the clock
        chip goes on, so the difference between the two is the time slept.
        """
        a = self.app
        hw.flush()
        os.sync()
        # the first time, or the clock was set by the internet
        if self.ahead is None or abs(time.time() - rtc() - self.ahead - 0.5) > 1.6:
            self.ahead = offset()
        if self.ahead is None:
            return 0
        g = self.gap()
        w = self.until()
        sec = min(
            [3600]
            + ([w - 20] if w is not None else [])
            + ([max(TEST or 60, self.looked + g - mono())] if g else [])
        )
        if self.lit.is_set() or self.busy() or self.stop:
            return -1
        if not arm(sec):
            return 0
        r0, m0 = rtc(), mono()
        n0 = next(a.count)
        brief = False
        if not r0:
            return 0
        # the kernel gives half a second after waking before it sleeps again, and then without an alarm
        self.rr(5)
        try:
            self.stir.clear()
            if self.lit.is_set() or self.stop:
                return -1
            hw.wr("/sys/power/wake_unlock", LOCK)  # from here on the kernel may sleep at any moment
            while mono() - m0 < 45:
                t = mono()
                self.stir.wait(0.06)
                r = rtc()
                if self.lit.is_set() or r and r - r0 - (mono() - m0) > 2.5:
                    break
                # it was asleep for a moment
                if self.stir.is_set() or mono() - t > 0.4:
                    brief = True
                    break
        finally:
            hw.wr("/sys/power/wake_lock", LOCK)
            self.rr(0)
        r = rtc()
        slept = r - r0 - (mono() - m0) if r else 0
        # much longer than asked: possible, but only believed when it says the same again
        if slept > sec + 60:
            time.sleep(0.3)
            q = rtc()
            if not 0 <= q - r <= 2:
                return 0
        if slept < 1.5:
            return -1 if brief else 0
        # the kernel often misses this itself
        if abs(time.time() - r - self.ahead - 0.5) > 1.2:
            time.clock_settime(time.CLOCK_REALTIME, r + self.ahead + 0.5)
        self.looked -= slept
        self.synced -= slept
        self.total += slept
        self.naps += 1
        a.post(lambda: a.slept(slept, n0))
        return slept
