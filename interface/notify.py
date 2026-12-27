"""Family messages and the shared list, through the free service ntfy.sh.

There is no account. The address (the "topic") is a long random name that is made on the tablet itself when
"Pair a phone" is opened for the first time, and kept in /etc/hcl-topic. Everyone who knows it can read and
send, so treat it like a password: never put it into the code or into a public place.

From a phone:  "+ milk, eggs" adds to the list, "- milk" or "done milk" ticks off, "clear" removes what is
ticked, "ring" rings the tablet, and anything else is a message.
"""

import json
import re
import secrets
import threading
import time
import os
import urllib.request
import hw

TOPIC = os.environ.get("HCL_TOPIC", "/etc/hcl-topic")
SAVE = os.environ.get("HCL_MSGS", "/etc/hcl-family.json")


def topic():
    return hw.rd(TOPIC).strip()


class Notify:
    """Messages and list. Its thread holds one connection open; on_new and on_list are called from it."""

    title = "Home tablet"
    r = None
    held = False
    late = 300

    def hold(self, on):
        """Deep sleep: no standing connection."""
        self.held = on
        r = self.r
        if on:
            self.online = False
            try:
                if r:
                    r.fp.raw._sock.shutdown(2)
            except Exception:
                pass
        else:
            self.late = 300
            self.kick.set()

    def check(self, late):
        """One question instead of a standing connection; True when it was answered."""
        self.late = late
        # no address yet, so nothing to ask
        if not topic():
            return True
        try:
            t = topic()
            with urllib.request.urlopen(
                "https://ntfy.sh/%s/json?poll=1&since=%s" % (t, self.last or "12h"),
                timeout=15,
                context=hw.tls(),
            ) as r:
                for line in iter(lambda: r.readline(65536), b""):
                    self.line(line, t)
            return True
        except Exception as e:
            print("notify check", type(e).__name__, flush=True)
            return False

    def line(self, line, t):
        """One line from the service. `last` remembers the newest one, so nothing comes twice."""
        m = json.loads(line)
        if topic() != t or m.get("event") != "message":
            return
        with self.lock:
            if m["id"] == self.last:
                return
            self.last = m["id"]
            self.handle(m)
            self.save()

    def join(self, t):
        """Use another address; the phones must use the same one."""
        t = t.strip().rsplit("/", 1)[-1]
        if not re.fullmatch("[-_A-Za-z0-9]{16,64}", t):
            return False
        if t == topic():
            return True
        with open(TOPIC + ".new", "w") as f:
            f.write(t + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(TOPIC + ".new", 0o600)
        os.replace(TOPIC + ".new", TOPIC)
        # not the old messages of that group
        with self.lock:
            self.last = str(int(time.time()))
            self.save()
        self.online = False
        r = self.r
        try:
            if r:
                r.fp.raw._sock.shutdown(2)
        except Exception:  # it notices by itself within two minutes
            pass
        self.kick.set()
        return True

    def fresh(self):
        """Make a new random address."""
        return self.join("home-" + secrets.token_hex(9))

    def __init__(self, on_new, on_list):
        self.on_new = on_new
        self.on_list = on_list
        self.online = False
        self.lock = threading.RLock()
        self.unread = 0
        self.items = []
        self.list = []
        self.last = ""
        try:
            d = json.load(open(SAVE, encoding="utf-8"))
            self.items, self.list, self.last = d["items"], d["list"], d["last"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        self.kick = threading.Event()
        threading.Thread(target=self.run, daemon=True).start()

    def save(self):
        with self.lock:
            hw.save_later(SAVE, {"items": self.items, "list": self.list, "last": self.last})

    def clear(self):
        self.items = []
        self.unread = 0
        self.save()

    # --- list
    def add(self, text):
        with self.lock:
            for p in text.split(","):
                if p.strip() and len(self.list) < 200:
                    self.list.append({"t": p.strip()[:80], "d": False})
            self.save()

    def tick(self, i):
        with self.lock:
            if i < len(self.list):
                self.list[i]["d"] = not self.list[i]["d"]
                self.save()

    def tidy(self):
        """Remove what is ticked."""
        with self.lock:
            self.list = [i for i in self.list if not i["d"]]
            self.save()

    def find(self, n):
        """The open entry with this name, or one that begins with it."""
        n = n.strip().lower()
        left = [i for i in self.list if not i["d"]]
        return (
            n
            and next((i for i in left if i["t"].lower() == n), None)
            or n
            and next((i for i in left if i["t"].lower().startswith(n)), None)
        )

    def handle(self, m):
        """Sort a message: list command, ring or text. Messages with the tag "u2-tablet" are our own."""
        t = m.get("message", "").strip()[:300]
        low = t.lower()
        if not t or "u2-tablet" in m.get("tags", []):
            return
        if t[0] == "+":
            self.add(t[1:])
            self.on_list()
        elif t[0] == "-" or low.startswith("done "):
            for p in t[1 if t[0] == "-" else 5 :].split(","):
                i = self.find(p)
                if i:
                    i["d"] = True
            self.on_list()
        elif low == "clear":
            self.tidy()
            self.on_list()
        else:
            it = {
                "time": m["time"],
                "title": m.get("title", "")[:30] or "Phone",
                "text": t,
                "mine": False,
                "ring": (low in ("ring", "ring tablet") or m.get("priority", 3) >= 5)
                and abs(time.time() - m["time"]) < self.late,
            }
            self.items.insert(0, it)
            del self.items[40:]
            self.unread += 1
            self.on_new(it)

    def send(self, text, urgent=False):
        """To everyone's phones; raises if it did not go."""
        body = json.dumps(
            {
                "topic": topic(),
                "message": text,
                "title": self.title,
                "priority": 5 if urgent else 4,
                "tags": ["house", "u2-tablet"],
            }
        ).encode()
        urllib.request.urlopen(
            urllib.request.Request("https://ntfy.sh/", body), timeout=20, context=hw.tls()
        ).read()
        with self.lock:
            self.items.insert(
                0, {"time": int(time.time()), "title": "Sent from here", "text": text, "mine": True}
            )
            del self.items[40:]
            self.save()

    def run(self):
        """Thread: keeps the connection open and waits longer after each failure, up to 5 minutes."""
        w = 10
        while True:
            # asleep, or no address yet
            while self.held or not topic():
                self.online = False
                self.kick.wait(60)
                self.kick.clear()
            try:
                with urllib.request.urlopen(
                    "https://ntfy.sh/%s/json?since=%s" % ((t := topic()), self.last or "12h"),
                    timeout=100,
                    context=hw.tls(),
                ) as r:
                    self.r = r
                    w = 10
                    self.online = True
                    for line in iter(lambda: r.readline(65536), b""):
                        if self.held or topic() != t:
                            break
                        self.line(line, t)
            except Exception as e:
                print("notify", type(e).__name__, flush=True)
            # waits longer each time; the WiFi coming back wakes it
            self.online = False
            self.kick.clear()
            w = 10 if self.kick.wait(w) else min(300, w * 2)
