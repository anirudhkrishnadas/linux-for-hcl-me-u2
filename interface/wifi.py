#!/usr/bin/python3
"""WiFi: talks to wpa_supplicant directly over its control socket.

The password itself is never stored, only the key made from it. `python3 wifi.py up` is run once by
start.sh. The functions may wait for seconds, so call them from a helper thread.
"""

import os
import socket
import subprocess
import time
import hashlib
import threading
import sys

RUN = "/run/wpa_supplicant"
CONF = "/etc/wpa_supplicant/hcl.conf"
IF = "wlan0"
PID = "/run/wpa.pid"
DPID = "/run/udhcpc.pid"
_lock = threading.Lock()
_n = 0


def sh(*a, t=20):
    """Run a command and return its exit code, -1 when it did not run or took too long."""
    try:
        return subprocess.run(
            a, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=t
        ).returncode
    except (OSError, subprocess.TimeoutExpired):
        return -1


def ctrl(cmd, t=3.0):
    """One question to wpa_supplicant; returns the answer, or "" without one."""
    global _n
    with _lock:
        _n += 1
        me = "/tmp/wpac_%d_%d" % (os.getpid(), _n)
        s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        try:
            s.bind(me)
            s.settimeout(t)
            s.connect(RUN + "/" + IF)
            s.send(cmd if isinstance(cmd, bytes) else cmd.encode())
            return s.recv(65536).decode("utf-8", "replace")
        except OSError:
            return ""
        finally:
            s.close()
            try:
                os.unlink(me)
            except OSError:
                pass


def running():
    return ctrl("PING", 1).startswith("PONG")


_radio = threading.RLock()  # only one thread at a time switches WiFi on or off
DRIVER = "/opt/hcl/8192cu.ko"


def there():
    return os.path.isdir("/sys/class/net/" + IF)


def load():
    """The driver is taken out for deep sleep."""
    with _radio:
        for _ in range(2):
            if there():
                return True
            sh("insmod", DRIVER)
            for _ in range(50):
                if there():
                    return True
                time.sleep(0.1)
            sh("rmmod", "8192cu")
        return False


def off():
    """For deep sleep: everything down and the driver out. True when it is really out."""
    with _radio:
        kill_dhcp()
        ctrl("TERMINATE", 1)
        for _ in range(20):
            if not running():
                break
            time.sleep(0.1)
        sh("ip", "link", "set", IF, "down")
        sh("rmmod", "8192cu")
        return not there()


def on(stay=False):
    """After deep sleep. stay: also True when joining takes longer; the address is then asked for in
    the background.
    """
    with _radio:
        return (
            load()
            and start()
            and "network={" in open(CONF).read()
            and (wait_joined(20) == "ok" or stay)
            and dhcp()
        )


def quit():
    """Leave the network but keep the driver."""
    with _radio:
        ctrl("DISCONNECT")
        kill_dhcp()
        sh("ip", "addr", "flush", "dev", IF)


def start():
    """Load the driver and start wpa_supplicant if it is not running."""
    with _radio:
        return _start()


def _start():
    if running():
        return True
    try:
        with open("/tmp/firewall.log") as f:
            safe = "firewall on" in f.read()
    except OSError:
        safe = False
    if not safe:
        print("no firewall, so no WiFi", flush=True)
        return False
    if not load():
        return False
    os.makedirs(RUN, exist_ok=True)
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    if not os.path.exists(CONF):
        with os.fdopen(os.open(CONF, os.O_WRONLY | os.O_CREAT, 0o600), "w") as f:
            f.write("ctrl_interface=%s\nupdate_config=1\n" % RUN)
    sh("ip", "link", "set", IF, "up")
    sh("wpa_supplicant", "-B", "-s", "-Dwext", "-i" + IF, "-c" + CONF, "-P" + PID)
    for _ in range(20):
        if running():
            return True
        time.sleep(0.2)
    return False


def unescape(s):
    """wpa_supplicant writes special letters of a network name as \\xNN and so on; back to bytes."""
    out = bytearray()
    i = 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s):
            c = s[i + 1]
            if c == "x":
                out.append(int(s[i + 2 : i + 4], 16))
                i += 4
                continue
            out += {"n": b"\n", "r": b"\r", "t": b"\t", "e": b"\x1b"}.get(c, c.encode())
            i += 2
            continue
        out += s[i].encode()
        i += 1
    return bytes(out)


def parse(text):
    """The scan table -> [(name, strength in dBm, "psk", "open" or "other")], the strongest first."""
    best = {}
    for l in text.splitlines()[1:]:
        p = l.split("\t")
        if len(p) < 5 or not p[4]:
            continue
        ssid = unescape(p[4])
        if not ssid.strip(b"\0"):
            continue
        if "PSK" in p[3]:
            kind = "psk"
        else:
            kind = "open" if not any(k in p[3] for k in ("WPA", "WEP", "RSN", "SAE", "EAP")) else "other"
        r = int(p[2])
        r = r - 256 if r > 0 and r > 100 else r
        if ssid not in best or r > best[ssid][1]:
            best[ssid] = (ssid, r, kind)
    return sorted(best.values(), key=lambda x: -x[1])


def scan():
    """Networks nearby, or None when WiFi did not start. Takes 4 to 7 seconds."""
    if not start():
        return None
    ctrl("SCAN")
    time.sleep(4)
    r = parse(ctrl("SCAN_RESULTS"))
    if not r:
        time.sleep(3)
        r = parse(ctrl("SCAN_RESULTS"))
    return r


def status():
    """(state, name of the network as bytes, own address)."""
    d = dict(l.split("=", 1) for l in ctrl("STATUS", 1).splitlines() if "=" in l)
    return d.get("wpa_state", ""), unescape(d["ssid"]) if "ssid" in d else b"", d.get("ip_address", "")


def kill_dhcp():
    """Stop our DHCP client, after checking that the number still belongs to it."""
    try:
        p = int(open(DPID).read())
        if p > 1 and open("/proc/%d/comm" % p).read().strip() in ("udhcpc", "busybox"):
            os.kill(p, 15)
            time.sleep(0.3)
    except (OSError, ValueError):
        pass


def dhcp():
    """Ask the router for an address."""
    with _radio:
        return _dhcp()


def _dhcp():
    kill_dhcp()
    sh("udhcpc", "-i", IF, "-p", DPID, "-t", "5", "-T", "3", "-b", "-S", t=30)
    for _ in range(20):
        if status()[2]:
            return True
        time.sleep(0.5)
    return False


def set_clock(most=0):
    """Set the clock from the internet, then keep it in the tablet's own clock chip.

    most: a bigger step than this many seconds is not believed, because nobody signs these answers.
    """
    t, m = time.time(), time.monotonic()
    ok = sh("ntpd", "-n", "-q", "-p", "pool.ntp.org", t=30) == 0
    BORN = 1798156800  # 25 December 2026: an earlier date can only be wrong
    if ok and time.time() < BORN:
        time.clock_settime(time.CLOCK_REALTIME, max(BORN, t + time.monotonic() - m))
        return
    if ok and most and abs(time.time() - t - (time.monotonic() - m)) > most:
        time.clock_settime(time.CLOCK_REALTIME, t + time.monotonic() - m)
        return
    for _ in range(4 if ok else 0):  # the clock chip does not always take it
        sh("hwclock", "-u", "-w")
        for _ in range(12):
            try:
                a = int(open("/sys/class/rtc/rtc0/since_epoch").read())
            except (OSError, ValueError):
                a = 0
            if a and abs(a - time.time()) < 2.5:
                return
            time.sleep(0.01)


def wait_joined(sec):
    """'ok', 'password' (it was refused) or 'timeout'."""
    end = time.monotonic() + sec
    while time.monotonic() < end:
        st = status()[0]
        if st == "COMPLETED":
            return "ok"
        if "TEMP-DISABLED" in ctrl("LIST_NETWORKS"):
            return "password"
        time.sleep(0.5)
    return "timeout"


def connect(ssid, password=None):
    """Join a network and save it. Returns '' or a message for the user."""
    if not start():
        return "WiFi did not start"
    ctrl("REMOVE_NETWORK all")
    n = ctrl("ADD_NETWORK").strip()
    if not n.isdigit():
        return "WiFi did not start"
    # the key is made here from password and network name, as the WPA2 rules say
    S = lambda k, v: ctrl("SET_NETWORK %s %s %s" % (n, k, v)).startswith("OK")
    ok = S("ssid", ssid.hex()) and S("scan_ssid", "1")
    if password is None:
        ok = ok and S("key_mgmt", "NONE")
    else:
        ok = (
            ok
            and S("key_mgmt", "WPA-PSK")
            and S("psk", hashlib.pbkdf2_hmac("sha1", password.encode(), ssid, 4096, 32).hex())
        )
    if not ok:
        ctrl("RECONFIGURE")
        return "These settings were not accepted"
    ctrl("ENABLE_NETWORK " + n)
    ctrl("SELECT_NETWORK " + n)
    r = wait_joined(25)
    if r != "ok":
        ctrl("RECONFIGURE")  # go back to the last saved network
        if r == "password":
            return "Wrong password? Please try again"
        return "Could not connect. Please try again"
    ctrl("SAVE_CONFIG")
    os.chmod(CONF, 0o600)
    os.sync()
    if not dhcp():
        return "Connected, but got no address from the router"
    threading.Thread(target=set_clock, daemon=True).start()
    return ""


def up():
    """At start: join the saved network and set the clock."""
    if start() and "network={" in open(CONF).read() and wait_joined(40) == "ok" and dhcp():
        set_clock()


if __name__ == "__main__" and sys.argv[1:] == ["up"]:
    up()
