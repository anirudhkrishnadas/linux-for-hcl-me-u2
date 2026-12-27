"""The spare system and the repair of the main one.

The start-up file on the card (rescue.sh) starts the spare system root.prev.img when the main one does not
work, and leaves /run/spare to say so.
"""

import os
import subprocess
import threading
import hw
import power

D = "/sd/HCLLINUX/"
MAIN = D + "root.img"
STARTS = D + "starts"
M = "/mnt/new"
LOOP = "/dev/block/loop1"


def active():
    """True when this is the spare system."""
    return os.path.exists("/run/spare")


def started():
    """The interface runs well: the start-up file may stop counting."""
    if not active():
        forget()


def forget():
    try:
        os.unlink(STARTS)
    except FileNotFoundError:
        pass
    except OSError as e:
        print("starts", e, flush=True)


def sh(*a, t=900):
    """Run a command and return its result."""
    return subprocess.run(
        a,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=t,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root"},
    )


def repair(image=MAIN):
    """Returns '' when the image works again, or a sentence saying why not."""
    if not os.path.exists(image):
        return "The main system file is missing. Copy it back from the backup."
    r = sh("e2fsck", "-fy", image)
    print("repair", r.returncode, r.stdout[-300:], flush=True)
    if r.returncode not in (0, 1, 2, 3):
        return "It could not be repaired. Copy root.img back from the backup."
    os.makedirs(M, exist_ok=True)
    ok = False
    if sh("losetup", LOOP, image).returncode == 0:
        try:
            if sh("mount", "-t", "ext3", "-o", "noatime", LOOP, M).returncode == 0:
                sh("mount", "-o", "bind", "/dev", M + "/dev")
                ok = (
                    os.path.exists(M + "/opt/hcl/start.sh")
                    and sh(
                        "chroot", M, "python3", "-c", "import json,ctypes,ssl;from PIL import Image", t=120
                    ).returncode
                    == 0
                )
                sh("umount", M + "/dev")
                sh("umount", M)
        finally:
            sh("losetup", "-d", LOOP)
    return "" if ok else "Some of its files are lost. Copy root.img back from the backup."


def offer(app):
    """Ask whether to repair the main system."""
    from home import Ask

    def go():
        app.say("Repairing. This takes a few minutes.", 240)

        def f():
            try:
                m = repair()
            except Exception as e:
                print("repair", repr(e)[:200], flush=True)
                m = "The repair stopped. Try again after a restart."

            def end():
                if m:
                    app.sheet(Ask("Not repaired", m, "OK", lambda: None))
                else:
                    forget()
                    power.leave(app, "restart")

            app.post(end)

        threading.Thread(target=f, daemon=True).start()

    app.sheet(
        Ask(
            "Spare system running",
            "The main system did not start, so this is the older spare one. "
            "Recent notes and messages may be missing, and a changed message address must be entered again "
            "in Settings. Repair the main system and restart? " + power.HOW_BACK,
            "Repair",
            go,
        )
    )
