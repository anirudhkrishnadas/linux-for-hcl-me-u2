"""Picture on a TV through the HDMI port: 720p with our 800x480 picture in the middle.
The position numbers are the ones the tablet's own firmware uses.

Not tested with a TV yet. So it goes back to the tablet's screen by itself unless "Keep" is tapped.
"""

import hw

D = "/sys/class/display/"
on = False


def found():
    """True when a TV is plugged in."""
    return hw.rd("/sys/class/switch/hdmi/state", "0") not in ("0", "") or "720p" in hw.rd(
        "/sys/class/amhdmitx/amhdmitx0/disp_cap"
    )


def show(tv):
    """Picture to the TV, or back to the tablet."""
    global on
    hw.wr(D + "mode", "720p" if tv else "panel")
    hw.wr(D + "axis", "240 120 800 480 240 120 18 18" if tv else "0 0 800 480 0 0 18 18")
    on = tv


def shift(r):
    """Where rectangle r of the film layer lies on the TV."""
    return (r[0] + 240, r[1] + 120, r[2] + 240, r[3] + 120) if on else r
