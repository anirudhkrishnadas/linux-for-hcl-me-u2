"""Python side of the drawing library (gfx.c).

Surface is a picture in memory with calls for boxes, text, icons and pictures. Text and icons are drawn
once by Pillow as masks (how much of each pixel is covered) and kept; the C code then paints a mask in any
colour. Only this file loads libgfx.so.
"""

import ctypes
import os
import math
import glob
from collections import OrderedDict
from functools import lru_cache, wraps
import threading
from PIL import Image, ImageDraw, ImageFont

Image.MAX_IMAGE_PIXELS = None  # load() has its own limit
import theme as T

HERE = os.path.dirname(os.path.abspath(__file__))
g = ctypes.CDLL(HERE + "/libgfx.so")
F = ctypes.c_float
I = ctypes.c_int
U = ctypes.c_uint32
P = ctypes.c_void_p
B = ctypes.c_char_p
g.g_set.argtypes = g.g_fill.argtypes = [P, I, I, I, I, I, I, U]
g.g_vgrad.argtypes = [P, I, I, I, I, I, I, U, U]
g.g_rrect.argtypes = [P, I, I, I, I, I, I, F, U]
g.g_ring.argtypes = [P, I, I, I, I, I, I, F, F, U]
g.g_mask.argtypes = [P, I, I, I, I, B, I, I, U]
g.g_blit.argtypes = [P, I, I, I, I, P, I, I, I, I, F]
g.g_copy.argtypes = [P, I, I, I, I, P, I, I, I]
g.g_scale.argtypes = [P, I, I, P, I, I]
g.g_present.argtypes = [P, P, I, I, I, I, I, I]
g.g_clip.argtypes = [I] * 4

# --- fonts
INTER = "/usr/share/fonts/inter/Inter.ttc"
NOTO = "/usr/share/fonts/noto/"
WT = {"l": "Light", "r": "Regular", "m": "Medium", "s": "SemiBold"}
_idx = {}
_font = {}


def _index():
    """Find which number in the font collection each weight has."""
    for i in range(64):
        try:
            f = ImageFont.truetype(INTER, 10, index=i)
        except OSError:
            break
        _idx[f.getname()] = i


def font(size, wt="r"):
    """The font in this size. wt: 'l' light, 'r' regular, 'm' medium, 's' semi-bold."""
    k = (size, wt)
    if k not in _font:
        if not _idx:
            _index()
        fam = "Inter Display" if size >= 28 and ("Inter Display", WT[wt]) in _idx else "Inter"
        _font[k] = ImageFont.truetype(INTER, size, index=_idx[fam, WT[wt]])
    return _font[k]


# first and last letter of the scripts that need their own font and joined letters
SCRIPTS = [
    ("\u0d00", "\u0d7f", "Malayalam"),
    ("\u0900", "\u097f", "Devanagari"),
    ("\u0b80", "\u0bff", "Tamil"),
]
try:
    import shape
except Exception as e:
    shape = None
    print("no letter joining", e, flush=True)


def has_fonts(n):
    """All four weights of the font for script n are installed."""
    if n not in _noto:
        _noto[n] = all(os.path.exists(NOTO + "NotoSans%s-%s.ttf" % (n, w)) for w in WT.values())
    return _noto[n]


_noto = {}


def script(t):
    """The Indian script used in t, or None."""
    if t.isascii():
        return None
    for a, b, n in SCRIPTS:
        if any(a <= c <= b for c in t):
            return n if has_fonts(n) else None


def runs(t, n):
    """A mixed line, cut into [text, is it in script n]; the Indian fonts have no English letters."""
    a, b = next((a, b) for a, b, k in SCRIPTS if k == n)
    out = []
    for c in t:
        k = a <= c <= b or c in "\u200c\u200d"
        if out and (out[-1][1] == k or c == " "):
            out[-1][0] += c
        else:
            out.append([c, k])
    return out


def clean(t):
    """Drop emoji and symbols the fonts cannot show."""
    return t if t.isascii() else " ".join("".join(c for c in t if ord(c) < 0x2190 or c in "…•").split())


_lock = threading.RLock()


def alone(f):
    """Fonts are shared, so only one thread uses them at a time."""

    @wraps(f)
    def g(*a, **k):
        with _lock:
            return f(*a, **k)

    return g


class Mask:
    """A drawn text or icon: w x h bytes in d, 0 to 255. base: the row of the baseline."""

    __slots__ = ("w", "h", "d", "base", "size")


_masks = OrderedDict()
_bytes = 0


def _keep(k, m):
    """Remember a mask; the oldest ones go when they take more than 6 MB."""
    global _bytes
    _masks[k] = m
    _bytes += len(m.d)
    while _bytes > 6 << 20:
        _, o = _masks.popitem(last=False)
        _bytes -= len(o.d)
    return m


@lru_cache(3000)
@alone
def width(t, size, wt="r"):
    """Width of a text in pixels."""
    t = clean(t)
    n = script(t)
    if n and shape:
        return sum(
            (
                shape.width(NOTO + "NotoSans%s-%s.ttf" % (n, WT[wt]), size, r)
                if k
                else font(size, wt).getlength(r)
            )
            for r, k in runs(t, n)
        )
    return font(size, wt).getlength(t)


def text(t, size, wt="r", tab=False):
    """The mask of a text. tab: all digits equally wide, so a clock does not jump."""
    return _masks.get((t, size, wt, tab)) or _text(t, size, wt, tab)


@alone
def _text(t, size, wt, tab):
    k = (t, size, wt, tab)
    s = clean(t)
    n = script(s)
    f = font(size, wt)
    up = int(size * 1.15) + 1
    dn = int(size * 0.42) + 1
    m = Mask()
    m.size = size
    if n and shape:
        p = NOTO + "NotoSans%s-%s.ttf" % (n, WT[wt])
        w = int(width(t, size, wt)) + 4
        im = Image.new("L", (w, up + dn))
        d = ImageDraw.Draw(im)
        x = 1
        for r, k in runs(s, n):
            if k:
                shape.draw(d, x, up, p, size, r, 255)
                x += shape.width(p, size, r)
            else:
                d.text((x, up), r, font=f, fill=255, anchor="ls")
                x += f.getlength(r)
    elif tab:
        cell = max(f.getlength(c) for c in "0123456789")
        xs = []
        x = 1
        for c in s:
            a = cell if c.isdigit() else f.getlength(c)
            xs.append((x + (a - f.getlength(c)) / 2, c))
            x += a
        w = int(x) + 3
        im = Image.new("L", (w, up + dn))
        d = ImageDraw.Draw(im)
        [d.text((x, up), c, font=f, fill=255, anchor="ls") for x, c in xs]
    else:
        w = int(f.getlength(s)) + 4
        im = Image.new("L", (w, up + dn))
        ImageDraw.Draw(im).text((1, up), s, font=f, fill=255, anchor="ls")
    m.w, m.h, m.d, m.base = w, up + dn, im.tobytes(), up
    return _keep(k, m)


@lru_cache(1500)
def fit(t, size, wt, w):
    """Cut a text to w pixels, with … at the end."""
    t = clean(t)
    if width(t, size, wt) <= w:
        return t
    a, b = 0, len(t)
    while a < b:
        c = (a + b + 1) // 2
        if width(t[:c].rstrip() + "…", size, wt) <= w:
            a = c
        else:
            b = c - 1
    return t[:a].rstrip() + "…"


@lru_cache(600)
def wrap(t, size, wt, w, lines=99):
    """Break a text into lines of at most w pixels."""
    out = []
    for para in clean(t).split("\n") if "\n" not in t else [clean(p) for p in t.split("\n")]:
        cur = ""
        for word in para.split(" "):
            n = (cur + " " + word).strip()
            if width(n, size, wt) <= w or not cur:
                cur = n
            else:
                out.append(cur)
                cur = word
        out.append(cur)
    if len(out) > lines:
        out = out[:lines]
        out[-1] = fit(out[-1] + " …", size, wt, w)
    return [fit(o, size, wt, w) for o in out]


def icon(name, size, stroke=1.7):
    """The mask of an icon from theme.ICONS, drawn four times as big and then made smaller."""
    k = (name, size, stroke, "icon")
    m = _masks.get(k)
    if m:
        _masks.move_to_end(k)
        return m
    q = 4
    z = size * q / 24
    im = Image.new("L", (size * q, size * q))
    d = ImageDraw.Draw(im)
    w = max(1, round(stroke * z))
    r = w / 2

    def line(p, closed=False):
        p = [(x * z, y * z) for x, y in p]
        p = p + p[:1] if closed else p
        d.line(p, fill=255, width=w)
        [d.ellipse((x - r, y - r, x + r, y + r), fill=255) for x, y in p]

    for o in T.ICONS[name]:
        c = o[0]  # the letters are explained in theme.py
        if c in "LZ":
            line(o[1], c == "Z")
        elif c == "F":
            d.polygon([(x * z, y * z) for x, y in o[1]], fill=255)
            line(o[1], True)
        elif c == "C":
            x, y, a = [v * z for v in o[1:]]
            d.ellipse((x - a - r, y - a - r, x + a + r, y + a + r), outline=255, width=w)
        elif c == "D":
            x, y, a = [v * z for v in o[1:]]
            d.ellipse((x - a, y - a, x + a, y + a), fill=255)
        elif c == "A":
            n = max(6, int(abs(o[5] - o[4]) / 6))
            line(
                [
                    (
                        o[1] + o[3] * math.cos(math.radians(o[4] + (o[5] - o[4]) * i / n)),
                        o[2] + o[3] * math.sin(math.radians(o[4] + (o[5] - o[4]) * i / n)),
                    )
                    for i in range(n + 1)
                ]
            )
        elif c == "R":
            d.rounded_rectangle(
                [v * z for v in (o[1] - stroke / 2, o[2] - stroke / 2, o[3] + stroke / 2, o[4] + stroke / 2)],
                o[5] * z + r,
                outline=255,
                width=w,
            )
        elif c == "X":
            d.rounded_rectangle([v * z for v in o[1:5]], o[5] * z, fill=255)
    im = im.resize((size, size), Image.BOX)
    m = Mask()
    m.w = m.h = size
    m.d = im.tobytes()
    m.base = 0
    m.size = size
    return _keep(k, m)


class Surface:
    """A picture of w x h pixels. Colours are 0xAARRGGBB; in memory they are premultiplied BGRA.

    The clip box lives in the C library and is shared by all surfaces, so only the main thread may draw.
    """

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.buf = (U * (w * h))()
        self.p = ctypes.addressof(self.buf)
        self.a = (self.p, w, h)

    def shape(self, w, h):
        """Use the same memory for another width and height (the tablet was turned)."""
        self.w, self.h = w, h
        self.a = (self.p, w, h)
        self.clip()

    def clip(self, r=None):
        """Draw only inside r from now on; None = everywhere."""
        x0, y0, x1, y1 = r or (0, 0, self.w, self.h)
        self.r = (max(0, int(x0)), max(0, int(y0)), min(self.w, int(x1)), min(self.h, int(y1)))
        g.g_clip(*self.r)

    def clear(self, r, c):
        """Set the pixels, also to transparent."""
        g.g_set(*self.a, int(r[0]), int(r[1]), int(r[2] - r[0]), int(r[3] - r[1]), c)

    def fill(self, r, c):
        """Paint over with a colour that may be see-through."""
        g.g_fill(*self.a, int(r[0]), int(r[1]), int(r[2] - r[0]), int(r[3] - r[1]), c)

    def grad(self, r, a, b):
        """From colour a at the top to b at the bottom."""
        g.g_vgrad(*self.a, int(r[0]), int(r[1]), int(r[2] - r[0]), int(r[3] - r[1]), a, b)

    def box(self, r, rad, c):
        """A box with round corners."""
        if not (r[3] <= self.r[1] or r[1] >= self.r[3]):
            g.g_rrect(*self.a, int(r[0]), int(r[1]), int(r[2] - r[0]), int(r[3] - r[1]), rad, c)

    def ring(self, r, rad, c, t=1):
        """The outline of a box; t pixels thick."""
        if not (r[3] <= self.r[1] or r[1] >= self.r[3]):
            g.g_ring(*self.a, int(r[0]), int(r[1]), int(r[2] - r[0]), int(r[3] - r[1]), rad, t, c)

    def dot(self, x, y, rad, c):
        self.box((x - rad, y - rad, x + rad, y + rad), rad, c)

    def text(self, x, y, t, size=16, wt="r", c=T.TEXT, ax="l", w=None, tab=False):
        """Write a text and return its width. y is the middle of the capital letters.

        ax: x is the left end 'l', the middle 'm' or the right end 'r'. w: cut it to this width.
        """
        if not t:
            return 0
        if w:
            t = fit(t, size, wt, w)
        m = text(t, size, wt, tab)
        x -= {"l": 1, "m": m.w / 2, "r": m.w - 2}[ax]
        g.g_mask(*self.a, round(x), round(y + size * 0.364) - m.base, m.d, m.w, m.h, c)
        return m.w

    def icon(self, x, y, name, size=24, c=T.TEXT, stroke=1.7):
        """Draw an icon; x,y is its centre."""
        if y + size < self.r[1] or y - size > self.r[3]:
            return
        m = icon(name, size, stroke)
        g.g_mask(*self.a, int(x - size / 2), int(y - size / 2), m.d, size, size, c)

    def blit(self, src, x, y, rad=0, al=255, part=None):
        """Lay another surface over this one. rad: round corners, al: 0..255, part: (x, y, w, h) of src."""
        px, py, pw, ph = part or (0, 0, src.w, src.h)
        g.g_blit(*self.a, int(x), int(y), src.p + (py * src.w + px) * 4, src.w, pw, ph, int(al), rad)

    def copy(self, src, x=0, y=0):
        """Copy another surface as it is."""
        g.g_copy(*self.a, int(x), int(y), src.p, src.w, src.w, src.h)

    def image(self):
        """As a PIL picture that uses the same memory."""
        return Image.frombuffer("RGBA", (self.w, self.h), self.buf, "raw", "BGRA", 0, 1)


class Shifted:
    """The same surface, everything dy lower: lets a page be reused further down."""

    def __init__(self, o, dy):
        self.o = o
        self.dy = dy
        self.w, self.h = o.w, o.h

    r = property(lambda self: (self.o.r[0], self.o.r[1] - self.dy, self.o.r[2], self.o.r[3] - self.dy))

    def m(self, r):
        return (r[0], r[1] + self.dy, r[2], r[3] + self.dy)

    def clip(self, r=None):
        self.o.clip(self.m(r) if r else None)

    def clear(self, r, c):
        self.o.clear(self.m(r), c)

    def fill(self, r, c):
        self.o.fill(self.m(r), c)

    def grad(self, r, a, b):
        self.o.grad(self.m(r), a, b)

    def box(self, r, rad, c):
        self.o.box(self.m(r), rad, c)

    def ring(self, r, rad, c, t=1):
        self.o.ring(self.m(r), rad, c, t)

    def dot(self, x, y, rad, c):
        self.o.dot(x, y + self.dy, rad, c)

    def text(self, x, y, *a, **k):
        return self.o.text(x, y + self.dy, *a, **k)

    def icon(self, x, y, *a, **k):
        self.o.icon(x, y + self.dy, *a, **k)

    def blit(self, src, x, y, *a, **k):
        self.o.blit(src, x, y + self.dy, *a, **k)


def load(f, w, h, web=False):
    """Opens a photo safely: known kinds only, and nothing that would fill the memory."""
    i = Image.open(f, formats=("JPEG",) if web else ("JPEG", "PNG", "WEBP"))
    i.draft("RGB", (w, h))
    if i.width * i.height > (24e6 if i.format == "JPEG" else 12e6):
        raise ValueError("picture too large")
    return i


def picture(im):
    """PIL picture -> Surface.

    "BGRa" with a small a means premultiplied. It is only needed when something is see-through.
    """
    im = im.convert("RGBA")
    s = Surface(*im.size)
    d = im.tobytes("raw", "BGRa" if im.getextrema()[3][0] < 255 else "BGRA")
    ctypes.memmove(s.p, d, len(d))
    return s


def cover(im, w, h):
    """Fill w x h, cropping what does not fit."""
    k = max(w / im.width, h / im.height)
    a, b = w / k, h / k
    x, y = (im.width - a) / 2, (im.height - b) / 2
    return im.convert("RGB").resize(
        (w, h), Image.BILINEAR if k > 0.7 else Image.BOX, box=(x, y, x + a, y + b), reducing_gap=2
    )
