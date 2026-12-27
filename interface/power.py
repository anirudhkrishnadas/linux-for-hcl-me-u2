"""Leaving safely: everything is written and the card is closed before the tablet restarts or turns off."""

import ctypes
import os
import subprocess
import time
import threading

# Make this file only on a tablet that starts from the card by itself. All others need the two buttons.
CAN_RETURN = os.path.exists("/etc/hcl3-can-return")
HOW_BACK = (
    "It comes back here by itself."
    if CAN_RETURN
    else 'Hold Power and Volume Down until "upgrading" appears, or the old Android starts.'
)
libc = ctypes.CDLL(None, use_errno=True)


def close_card():
    """Write everything and make both file systems read-only."""
    for c in (["sync"], ["mount", "-o", "remount,ro", "/"], ["mount", "-o", "remount,ro", "/sd"], ["sync"]):
        subprocess.run(
            c, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30
        )


def go(off=False):
    """Restart or turn off at once. System call 88 is reboot() on ARM; the long numbers are its magic words.

    Always a plain restart: the "recovery" kind opens the old Android menu from internal storage, not the
    card.
    """
    if off:
        libc.syscall(
            88, ctypes.c_ulong(0xFEE1DEAD), ctypes.c_ulong(672274793), ctypes.c_ulong(0x4321FEDC), None
        )
    else:
        libc.syscall(
            88, ctypes.c_ulong(0xFEE1DEAD), ctypes.c_ulong(672274793), ctypes.c_ulong(0x01234567), None
        )


def leave(app, how):
    """Say goodbye, save, close the card and go. how: "restart" or "off"."""
    app.goodbye("Restarting…" if how == "restart" else "Turning off…")
    app.leaving()

    def f():
        time.sleep(0.6)
        try:
            # turned off on purpose, so not a failed start
            import updates
            import spare

            spare.started()
            updates.last_minute()
        except Exception as e:
            print("carry", repr(e)[:200], flush=True)
        try:
            close_card()
        except Exception as e:
            print("close", e, flush=True)
        go(how == "off")

    threading.Thread(target=f).start()
