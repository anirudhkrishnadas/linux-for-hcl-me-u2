"""Opens songs, films and photos from the SD card, and nothing else.

Whoever asks, a name can never lead to a device, a private file or the system image.
"""

import os
import stat


def card(f):
    """Open the media file f for reading, or raise ValueError. Links are followed first, then checked."""
    p = os.path.realpath(f)
    q = p.lower()
    if not q.startswith("/sd/") or q.startswith("/sd/hcllinux"):
        raise ValueError("not a media file on the card")
    if not stat.S_ISREG(os.stat(p).st_mode):
        raise ValueError("not a file")
    d = os.open(p, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOFOLLOW)
    if not stat.S_ISREG(os.fstat(d).st_mode):
        os.close(d)
        raise ValueError("not a file")
    return os.fdopen(d, "rb")
