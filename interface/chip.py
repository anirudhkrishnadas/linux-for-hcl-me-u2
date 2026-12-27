"""The small 2D chip (GE2D) of the Amlogic processor.

It moves a part of the picture inside the screen's own memory: about 2 ms for everything and no work for
the processor. core.App.slide() uses it for lists.

Only mode 0 is used: the driver then takes the addresses from the screen itself, so nothing outside the
screen's memory can be touched. CONFIG and COPY are the two ioctl numbers of its kernel driver. A tablet
without this chip still works, because Chip.fd is then None and lists are drawn the usual way.
"""

import os
import fcntl
import struct

CONFIG, COPY = 0x46F9, 0x46FF


class Chip:
    def __init__(self):
        self.fd = None
        try:
            self.fd = os.open("/dev/ge2d", os.O_RDWR | os.O_CLOEXEC)
            fcntl.ioctl(self.fd, CONFIG, struct.pack("<32I", 0, 0xFFFFFFFF, *[0] * 30))
        except OSError as e:
            self.off(e)

    def off(self, e):
        """Without the chip everything is drawn the usual way."""
        print("2D chip not used:", e, flush=True)
        f, self.fd = self.fd, None
        if f is not None:
            os.close(f)

    def copy(self, x, y, w, h, X, Y):
        """Copy w x h pixels from x,y to X,Y."""
        # mode, then three rectangles: from, second source (unused), to
        fcntl.ioctl(self.fd, COPY, struct.pack("<I12iI", 0, x, y, w, h, 0, 0, 0, 0, X, Y, w, h, 0))

    def move(self, r, dx, dy):
        """Move what is inside r by dx,dy. False when it did not work."""
        x0, y0, x1, y1 = r
        a, b = max(x0, x0 - dx), max(y0, y0 - dy)
        w, h = x1 - x0 - abs(dx), y1 - y0 - abs(dy)
        if self.fd is None or w <= 0 or h <= 0 or x0 < 0 or y0 < 0 or x1 > 800 or y1 > 480:
            return False
        try:
            # over itself it only works towards the start, so go by the hidden second page
            if dx > 0 or dy > 0:
                self.copy(a, b, w, h, a, b + 480)
                self.copy(a, b + 480, w, h, a + dx, b + dy)
            else:
                self.copy(a, b, w, h, a + dx, b + dy)
            return True
        except OSError as e:
            self.off(e)
            return False
