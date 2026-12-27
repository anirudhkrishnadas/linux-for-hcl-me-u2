"""Updates from the Alpine team.

They are installed on a copy of the system (root.new.img), the copy is tested, and only then does it take
over at the next restart. The running system is never touched, and the previous one stays on the card as
root.prev.img. If the new one cannot run the interface, start.sh puts the old one back.
"""

import subprocess
import threading
import os
import time
import re
import shutil
import fcntl
import urllib.request
import theme as T
import hw
import power

D = "/sd/HCLLINUX/"
NOW = D + "root.img"
NEW = D + "root.new.img"
OLD = D + "root.prev.img"
TRIAL = D + "trial"
M = "/mnt/new"
LOOP = "/dev/block/loop1"
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root"}
# pause and resume writing to the system while it is copied
FI = 0xC0045877
TH = 0xC0045878
# run in the new system before it may take over: everything the interface needs must load
TEST = (
    "import ssl,sqlite3,ctypes,json;from PIL import Image,ImageFont;"
    "[ctypes.CDLL(x) for x in ('libasound.so.2','libraqm.so.0','libfreetype.so.6','/opt/hcl3/libgfx.so')];"
    "print('fine')"
)


def run(*a, t=900, ok=True):
    r = subprocess.run(
        a,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=t,
        env=ENV,
        umask=0o022,
    )
    if ok and r.returncode:
        raise RuntimeError("%s: %s" % (a[0], r.stdout[-200:]))
    return r.stdout


def boot():
    """A number that is new at every start."""
    return hw.rd("/proc/sys/kernel/random/boot_id")


def pending():
    """True when an update was installed since the last start."""
    return os.path.exists(TRIAL) and hw.rd(TRIAL) == boot()


def proven():
    """Called once the interface has run well: the new system is good.

    It counts only after it was really started.
    """
    if os.path.exists(TRIAL) and not pending():
        os.unlink(TRIAL)
        return True


def carry(to):
    """Take notes, list, messages, settings, WiFi and our programs along to the new system."""
    for f in os.listdir("/etc"):
        if f.startswith("hcl") and os.path.isfile("/etc/" + f):
            shutil.copy2("/etc/" + f, to + "/etc/" + f)
    subprocess.run(["cp", "-a", "/etc/wpa_supplicant/.", to + "/etc/wpa_supplicant/"], check=True)
    subprocess.run(["cp", "-a", "/opt/hcl3/.", to + "/opt/hcl3/"], check=True)
    shutil.copy2("/opt/hcl/start.sh", to + "/opt/hcl/start.sh")


def certificates(to=""):
    """Put the list of trusted certificates together.

    Alpine's own step writes only the first certificate on this old kernel.
    """
    d = to + "/usr/share/ca-certificates/mozilla/"
    L = [open(d + f).read().strip() + "\n" for f in sorted(os.listdir(d)) if f.endswith(".crt")]
    p = to + "/etc/ssl/certs/ca-certificates.crt"
    if len(L) < 50:
        raise RuntimeError("certificates missing")
    with open(p + ".new", "w") as f:
        f.write("".join(L))
        f.flush()
        os.fsync(f.fileno())
    os.chmod(p + ".new", 0o644)
    os.replace(p + ".new", p)
    return len(L)


def last_minute():
    """Just before restarting into the new system: carry over what changed since it was made."""
    if pending():
        os.makedirs(M, exist_ok=True)
        run("losetup", LOOP, NOW)
        try:
            run("mount", "-t", "ext3", "-o", "noatime", LOOP, M)
            carry(M)
        finally:
            run("umount", M, ok=False)
            run("losetup", "-d", LOOP, ok=False)


class Updater:
    """What the Updates page shows and starts. count: fixes waiting; newer: a newer Alpine version."""

    F = "/etc/hcl3-updates.json"

    def __init__(self, app):
        self.app = app
        self.busy = ""
        self.part = 0
        self.msg = ""
        self.bad = False
        v = hw.load_json(self.F, {})
        self.checked = v.get("checked", 0)
        self.count = v.get("count", 0)
        self.newer = v.get("newer", "")
        self.ready = pending()

    def state(self):
        """(icon, colour, title, text) for the page."""
        if self.busy:
            return "restart", T.ACCENT, self.busy, "Keep the tablet plugged in and switched on."
        if self.ready:
            return "tick", T.OK, "Update ready", "Restart from the System page. " + power.HOW_BACK
        if self.bad:
            return "warn", T.WARN, "Update stopped", self.msg
        if self.count:
            return (
                "restart",
                T.WARN,
                "%d update%s available" % (self.count, "" if self.count == 1 else "s"),
                "These include security fixes. " + self.msg,
            )
        if self.checked:
            return ("tick", T.OK, "Up to date", self.msg or "No fixes are waiting.")
        return ("info", T.TEXT2, "Not checked yet", "Tap Check for updates.")

    def set(self, b, p=None):
        self.app.post(
            lambda: (self.__dict__.update(busy=b, part=self.part if p is None else p), self.app.inval())
        )

    def start(self, f):
        """Run f in a thread, only one at a time, and turn errors into a sentence."""
        if self.busy:
            return
        if os.path.exists("/run/spare"):
            self.bad = True
            self.msg = "Repair the main system first."
            self.app.inval()
            return
        self.busy = "Starting…"
        self.bad = False
        self.msg = ""
        self.part = 0.02
        self.app.inval()

        def go():
            try:
                f()
            except Exception as e:
                print("update", repr(e)[:300], flush=True)
                self.bad = True
                self.msg = "Nothing was changed. " + (
                    "Check the WiFi and try again."
                    if isinstance(e, (OSError, subprocess.TimeoutExpired)) or "apk" in str(e)
                    else str(e)[:90]
                )
            self.set("")

        threading.Thread(target=go, daemon=True).start()

    def check(self):
        self.start(self._check)

    def _check(self):
        self.set("Asking the Alpine team…", 0.2)
        run("apk", "update", t=180)
        self.set("Comparing versions…", 0.6)
        self.count = len([l for l in run("apk", "version", "-l", "<").splitlines()[1:] if "<" in l])
        me = hw.rd("/etc/alpine-release")
        try:
            y = (
                urllib.request.urlopen(
                    "https://dl-cdn.alpinelinux.org/alpine/latest-stable/releases/armv7/latest-releases.yaml",
                    timeout=30,
                )
                .read(200000)
                .decode()
            )
            v = re.search(r'version: "?(\d+\.\d+\.\d+)', y).group(1)
            f = lambda x: [int(n) for n in re.findall(r"\d+", x)[:2]]
            self.newer = v if f(v) > f(me) else ""
        except Exception:
            self.newer = ""
        self.checked = int(time.time())
        hw.save_later(self.F, {"checked": self.checked, "count": self.count, "newer": self.newer})

    def install(self):
        self.start(lambda: self._build(None))

    def upgrade(self):
        self.start(lambda: self._build(self.newer))

    def _copy(self):
        """Copy the running system while writing to it is paused.

        FI and TH are the ioctls FIFREEZE and FITHAW.
        """
        size = os.path.getsize(NOW)
        if os.path.exists(NEW):
            os.unlink(NEW)
        if shutil.disk_usage("/sd").free < size + 40e6:
            raise RuntimeError("Not enough free space on the SD card.")
        self.app.cfg.save()
        hw.flush()
        os.sync()
        d = os.open("/", os.O_RDONLY)
        held = False
        try:
            try:
                fcntl.ioctl(d, FI, 0)
                held = True
            except OSError:
                pass
            with open(NOW, "rb") as a, open(NEW, "wb") as b:
                n = 0
                while True:
                    x = a.read(1 << 20)
                    if not x:
                        break
                    b.write(x)
                    n += len(x)
                    if (n >> 20) % 8 == 0:
                        self.set("Making a safety copy…", 0.05 + 0.4 * n / size)
                b.flush()
                os.fsync(b.fileno())
        finally:
            if held:
                fcntl.ioctl(d, TH, 0)
            os.close(d)

    def _build(self, version):
        """Make the new system. If that fails, the unfinished copy goes: it holds private data too."""
        try:
            self._make(version)
        except Exception:
            if os.path.exists(NEW):
                os.unlink(NEW)
            raise

    def _make(self, version):
        """Copy, install, test, then swap the names. version: also move to this Alpine version."""
        p, ch = hw.battery()
        if not ch and p < 40:
            raise RuntimeError("Plug in the charger first.")
        self._copy()
        os.makedirs(M, exist_ok=True)
        run("losetup", LOOP, NEW)
        mounted = False
        try:
            run("mount", "-t", "ext3", "-o", "noatime", LOOP, M)
            mounted = True
            run("mount", "-o", "bind", "/dev", M + "/dev")
            run("mount", "-t", "proc", "proc", M + "/proc")
            if version:
                p = M + "/etc/apk/repositories"
                r = open(p).read()
                open(p, "w").write(re.sub(r"/v\d+\.\d+/", "/v%s/" % ".".join(version.split(".")[:2]), r))
            self.set("Downloading and installing…", 0.5)
            run("apk", "--root", M, "update", t=300)
            run(
                *(["apk", "--root", M, "upgrade", "--no-cache"] + (["--available"] if version else [])),
                t=2400,
            )
            certificates(M)
            self.set("Testing the new system…", 0.85)
            for c in (["python3", "-c", TEST], ["ffmpeg", "-version"], ["apk", "info"]):
                run("chroot", M, *c, t=300)
            carry(M)
        finally:
            for x in ("/proc", "/dev", ""):
                if x or mounted:
                    run("umount", M + x, ok=False)
            run("losetup", "-d", LOOP, ok=False)
        self.set("Finishing…", 0.96)
        if os.path.exists(OLD):
            os.unlink(OLD)
        open(TRIAL, "w").write(boot())
        os.rename(NOW, OLD)
        os.rename(NEW, NOW)
        os.sync()
        self.ready = True
        self.count = 0
        self.newer = "" if version else self.newer
        hw.save_later(self.F, {"checked": self.checked, "count": 0, "newer": self.newer})
