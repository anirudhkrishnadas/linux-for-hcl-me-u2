"""Proper joined letters for Malayalam, Hindi and Tamil.

libraqm arranges the letters, FreeType draws them; both are called directly through ctypes. Only
gfx.py uses this file, and it does without when a library is missing. The Structures below copy the first
fields of the C structures of FreeType (FT_FaceRec, FT_GlyphSlotRec, FT_Bitmap) and raqm_glyph_t, so their
order must not change.
"""

from ctypes import *
from collections import OrderedDict
from PIL import Image

P = c_void_p
L = c_long


class Glyph(Structure):
    _fields_ = [
        ("index", c_uint),
        ("xa", c_int),
        ("ya", c_int),
        ("xo", c_int),
        ("yo", c_int),
        ("cluster", c_uint32),
        ("face", P),
    ]


class Bitmap(Structure):
    _fields_ = [
        ("rows", c_uint),
        ("width", c_uint),
        ("pitch", c_int),
        ("buf", P),
        ("grays", c_ushort),
        ("mode", c_ubyte),
        ("pm", c_ubyte),
        ("pal", P),
    ]


class Slot(Structure):
    _fields_ = [
        ("lib", P),
        ("face", P),
        ("next", P),
        ("gi", c_uint),
        ("gen", P * 2),
        ("metrics", L * 8),
        ("lh", L),
        ("lv", L),
        ("adv", L * 2),
        ("format", c_int),
        ("bm", Bitmap),
        ("left", c_int),
        ("top", c_int),
    ]


class Face(Structure):
    _fields_ = [
        ("n", L * 5),
        ("names", P * 2),
        ("nfs", c_int),
        ("sizes", P),
        ("ncm", c_int),
        ("cms", P),
        ("gen", P * 2),
        ("bbox", L * 4),
        ("m", c_short * 8),
        ("glyph", POINTER(Slot)),
    ]


ft = CDLL("libfreetype.so.6")
rq = CDLL("libraqm.so.0")
ft.FT_New_Face.argtypes = [P, c_char_p, L, POINTER(P)]
ft.FT_Set_Pixel_Sizes.argtypes = [P, c_uint, c_uint]
ft.FT_Load_Glyph.argtypes = [P, c_uint, c_int32]
rq.raqm_create.restype = P
rq.raqm_destroy.argtypes = [P]
rq.raqm_set_text_utf8.argtypes = [P, c_char_p, c_size_t]
rq.raqm_set_freetype_face.argtypes = [P, P]
rq.raqm_set_par_direction.argtypes = [P, c_int]
rq.raqm_layout.argtypes = [P]
rq.raqm_get_glyphs.argtypes = [P, POINTER(c_size_t)]
rq.raqm_get_glyphs.restype = POINTER(Glyph)
lib = P()
assert ft.FT_Init_FreeType(byref(lib)) == 0
_faces = {}
_done = OrderedDict()


def face(path, size):
    """The opened font, kept for next time."""
    if (path, size) not in _faces:
        f = P()
        assert ft.FT_New_Face(lib, path.encode(), 0, byref(f)) == 0
        ft.FT_Set_Pixel_Sizes(f, 0, size)
        _faces[path, size] = f
    return _faces[path, size]


def layout(path, size, text):
    """([(glyph number, x, y)], total width). The last 400 texts are kept. Positions come in 1/64 pixel."""
    k = (path, size, text)
    if k in _done:
        _done.move_to_end(k)
        return _done[k]
    q = rq.raqm_create()
    b = text.encode()
    try:
        assert (
            rq.raqm_set_text_utf8(q, b, len(b))
            and rq.raqm_set_freetype_face(q, face(path, size))
            and rq.raqm_set_par_direction(q, 2)
            and rq.raqm_layout(q)
        )
        n = c_size_t()
        g = rq.raqm_get_glyphs(q, byref(n))
        x = 0
        out = []
        for i in range(n.value):
            out.append((g[i].index, (x + g[i].xo) / 64, g[i].yo / 64))
            x += g[i].xa
    finally:
        rq.raqm_destroy(q)
    _done[k] = (out, x / 64)
    if len(_done) > 400:
        _done.popitem(last=False)
    return _done[k]


def width(path, size, text):
    return layout(path, size, text)[1]


def draw(d, x, base, path, size, text, fill):
    """Draw text on the PIL drawing d, with the baseline at height base."""
    f = face(path, size)
    for i, gx, gy in layout(path, size, text)[0]:
        if ft.FT_Load_Glyph(f, i, 4):
            continue
        s = cast(f, POINTER(Face)).contents.glyph.contents
        b = s.bm
        if b.rows and b.width:
            d.bitmap(
                (round(x + gx) + s.left, round(base - gy) - s.top),
                Image.frombytes(
                    "L", (b.width, b.rows), string_at(b.buf, b.pitch * b.rows), "raw", "L", b.pitch
                ),
                fill=fill,
            )
