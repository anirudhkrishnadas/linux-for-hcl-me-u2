// Small drawing library for the HCL ME U2 (Cortex-A9, 800x480, BGRA). gfx.py is its only user for drawing;
// media.py uses g_mix16.
//
// For example:  gcc -std=gnu99 -O2 -shared -fPIC -o libgfx.so gfx.c -lm
//
// A picture is an array of 32-bit pixels, 0xAARRGGBB, row by row, without gaps between the rows. On a little
// endian processor the bytes in memory are then B, G, R, A, which is what the screen wants.
// Pixels in pictures are premultiplied: R, G and B are already multiplied by A. That makes laying one over
// the other cheap: new = source + old * (255 - A) / 255. Colours given as a parameter are NOT premultiplied;
// each function does that itself with pre().
//
// Every drawing function respects the clip box, so only the changed part of the screen costs time.
//
// Parameters that many functions share:
//   d, dw, dh    the picture to draw on, its width and height
//   x, y, w, h   the rectangle to draw; it may reach outside the picture
//   c            the colour, 0xAARRGGBB
#include <stdint.h>
#include <string.h>
#include <math.h>
typedef uint32_t u32;
typedef uint8_t u8;

// The clip box: left, top, right, bottom. There is one for all pictures, so only one thread may draw.
static int X0 = 0, Y0 = 0, X1 = 800, Y1 = 480;

// Set the clip box to a,b (top left) and c,d (just outside the bottom right).
void g_clip(int a, int b, int c, int d) {
    X0 = a < 0 ? 0 : a;
    Y0 = b < 0 ? 0 : b;
    X1 = c;
    Y1 = d;
}

// Cut the rectangle x,y,w,h to the clip box and to the picture. Makes x0,y0,x1,y1, or leaves the function
// when nothing is left. Used as the first line of nearly every function.
#define LIM                                                                                                  \
    int x0 = x > X0 ? x : X0;                                                                                \
    int y0 = y > Y0 ? y : Y0;                                                                                \
    int x1 = x + w < X1 ? x + w : X1;                                                                        \
    int y1 = y + h < Y1 ? y + h : Y1;                                                                        \
    if (x1 > dw)                                                                                             \
        x1 = dw;                                                                                             \
    if (y1 > dh)                                                                                             \
        y1 = dh;                                                                                             \
    if (x0 >= x1 || y0 >= y1)                                                                                \
        return;

// c * a / 255 for all four channels, rounded. Two channels are done at once in one 32-bit number: 0xff00ff
// keeps every second byte, which leaves room for the result, and t + (t >> 8) >> 8 is the usual fast way to
// divide by 255.
static inline u32 mul(u32 c, u32 a) {
    u32 rb = (c & 0xff00ff) * a + 0x800080;
    rb = ((rb + ((rb >> 8) & 0xff00ff)) >> 8) & 0xff00ff;
    u32 ag = ((c >> 8) & 0xff00ff) * a + 0x800080;
    ag = (ag + ((ag >> 8) & 0xff00ff)) & 0xff00ff00;
    return rb | ag;
}

// Colour -> premultiplied pixel.
static inline u32 pre(u32 c) {
    u32 a = c >> 24;
    return a == 255 ? c : (mul(c | 0xff000000, a));
}

// Premultiplied pixel s laid over pixel d.
static inline u32 over(u32 s, u32 d) {
    u32 a = s >> 24;
    return a == 255 ? s : a == 0 ? d + s : s + mul(d, 255 - a);
}

// Set all pixels of the rectangle to the colour, without mixing. Also used to make them transparent.
void g_set(u32 *d, int dw, int dh, int x, int y, int w, int h, u32 c) {
    LIM
    c = pre(c);
    for (int j = y0; j < y1; j++) {
        u32 *p = d + j * dw;
        for (int i = x0; i < x1; i++) {
            p[i] = c;
        }
    }
}

// Paint a rectangle; a see-through colour is mixed with what is there.
void g_fill(u32 *d, int dw, int dh, int x, int y, int w, int h, u32 c) {
    if (c >> 24 == 255) {
        g_set(d, dw, dh, x, y, w, h, c);
        return;
    }
    if (!(c >> 24)) {
        return;
    }
    LIM
    c = pre(c);
    u32 q = 255 - (c >> 24);
    for (int j = y0; j < y1; j++) {
        u32 *p = d + j * dw;
        for (int i = x0; i < x1; i++) {
            p[i] = c + mul(p[i], q);
        }
    }
}

// Paint a rectangle whose colour goes from a at the top to b at the bottom.
void g_vgrad(u32 *d, int dw, int dh, int x, int y, int w, int h, u32 a, u32 b) {
    LIM
    for (int j = y0; j < y1; j++) {
        int t = h > 1 ? (j - y) * 256 / (h - 1) : 0;
        u32 c = 0;
        for (int k = 0; k < 32; k += 8) {
            int p = (a >> k) & 255;
            int q = (b >> k) & 255;
            c |= (u32)((p * (256 - t) + q * t) >> 8) << k;
        }
        c = pre(c);
        u32 q = 255 - (c >> 24);
        u32 *p = d + j * dw;
        if (q == 0) {
            for (int i = x0; i < x1; i++) {
                p[i] = c;
            }
        } else {
            for (int i = x0; i < x1; i++) {
                p[i] = c + mul(p[i], q);
            }
        }
    }
}

// How much of pixel (i,j) a box of w x h with round corners covers, 0..255. Only the corners are calculated:
// the distance from the middle of the pixel to the middle of the corner circle, one pixel wide from full to
// empty.
static inline int cov(int i, int j, int w, int h, float r) {
    float x = i + .5f;
    float y = j + .5f;
    float cx = x < r ? r - x : x > w - r ? x - (w - r) : 0;
    float cy = y < r ? r - y : y > h - r ? y - (h - r) : 0;
    if (cx <= 0 || cy <= 0) {
        return 255;
    }
    float e = r - sqrtf(cx * cx + cy * cy) + .5f;
    return e <= 0 ? 0 : e >= 1 ? 255 : (int)(e * 255);
}

// Paint a box with round corners of radius r. The slow corner pixels are done one by one, the rest as in
// g_fill.
void g_rrect(u32 *d, int dw, int dh, int x, int y, int w, int h, float r, u32 c) {
    if (r * 2 > w) {
        r = w / 2.f;
    }
    if (r * 2 > h) {
        r = h / 2.f;
    }
    if (r < 1) {
        g_fill(d, dw, dh, x, y, w, h, c);
        return;
    }
    LIM
    c = pre(c);
    u32 q = 255 - (c >> 24);
    int R = (int)ceilf(r);
    for (int j = y0; j < y1; j++) {
        u32 *p = d + j * dw;
        int jy = j - y;
        int edge = jy < R || jy >= h - R; // a row with corners
        int a = x0;                       // the straight part of this row goes from a to b
        int b = x1;
        if (edge) {
            int l = x + R < x1 ? x + R : x1;
            for (; a < l; a++) { // left corner
                int k = cov(a - x, jy, w, h, r);
                if (k) {
                    u32 s = k == 255 ? c : mul(c, k);
                    p[a] = over(s, p[a]);
                }
            }
            int m = x + w - R > a ? x + w - R : a;
            for (int i = m; i < x1; i++) { // right corner
                int k = cov(i - x, jy, w, h, r);
                if (k) {
                    u32 s = k == 255 ? c : mul(c, k);
                    p[i] = over(s, p[i]);
                }
            }
            b = m < x1 ? m : x1;
        }
        if (q == 0) {
            for (int i = a; i < b; i++) {
                p[i] = c;
            }
        } else {
            for (int i = a; i < b; i++) {
                p[i] = c + mul(p[i], q);
            }
        }
    }
}

// Paint only the outline of a box with round corners: r is the radius, t the thickness of the line.
void g_ring(u32 *d, int dw, int dh, int x, int y, int w, int h, float r, float t, u32 c) {
    if (r * 2 > w) {
        r = w / 2.f;
    }
    if (r * 2 > h) {
        r = h / 2.f;
    }
    LIM
    c = pre(c);
    int R = (int)ceilf(r) + 1;
    int T = (int)ceilf(t);
    for (int j = y0; j < y1; j++) {
        u32 *p = d + j * dw;
        int jy = j - y;
        int band = jy < R || jy >= h - R;
        for (int i = x0; i < x1; i++) {
            int ix = i - x;
            // jump over the empty middle
            if (!band && ix >= T && ix < w - T) {
                i = x + w - T - 1;
                continue;
            }
            if (band && jy >= T && jy < h - T && ix >= R && ix < w - R) {
                i = x + w - R - 1;
                continue;
            }
            int k = cov(ix, jy, w, h, r);
            // the outline is the outer box minus the inner one
            if (ix >= T && ix < w - T && jy >= T && jy < h - T) {
                int in = cov(ix - T, jy - T, w - 2 * T, h - 2 * T, r - T > 0 ? r - T : 0);
                k -= in;
            }
            if (k > 0) {
                p[i] = over(mul(c, k), p[i]);
            }
        }
    }
}

// Paint the colour c through a mask: m has w x h bytes that say how much of each pixel is covered. Used for
// text and icons.
void g_mask(u32 *d, int dw, int dh, int x, int y, const u8 *m, int w, int h, u32 c) {
    LIM
    c = pre(c);
    for (int j = y0; j < y1; j++) {
        u32 *p = d + j * dw;
        const u8 *s = m + (j - y) * w - x;
        for (int i = x0; i < x1; i++) {
            u32 k = s[i];
            if (k) {
                p[i] = over(k == 255 ? c : mul(c, k), p[i]);
            }
        }
    }
}

// Lay a picture over d. s points at the first pixel to use and sw is the full width of the source, so a part
// of it can be shown. al 0..255 makes it see-through; r rounds the corners.
void g_blit(u32 *d, int dw, int dh, int x, int y, const u32 *s, int sw, int w, int h, int al,
            float r) {
    LIM
    int R = (int)ceilf(r);
    for (int j = y0; j < y1; j++) {
        u32 *p = d + j * dw;
        const u32 *q = s + (j - y) * sw - x;
        int jy = j - y;
        int edge = r > 0 && (jy < R || jy >= h - R);
        if (edge) {
            for (int i = x0; i < x1; i++) {
                int ix = i - x;
                u32 k = (ix < R || ix >= w - R) ? cov(ix, jy, w, h, r) : 255;
                if (al != 255) {
                    k = k * al / 255;
                }
                if (k) {
                    p[i] = over(k == 255 ? q[i] : mul(q[i], k), p[i]);
                }
            }
        } else if (al == 255) {
            for (int i = x0; i < x1; i++) {
                u32 v = q[i];
                u32 a = v >> 24;
                p[i] = a == 255 ? v : v + mul(p[i], 255 - a);
            }
        } else {
            for (int i = x0; i < x1; i++) {
                u32 v = mul(q[i], al);
                p[i] = v + mul(p[i], 255 - (v >> 24));
            }
        }
    }
}

// Copy a picture as it is, without mixing. sw is the full width of the source.
void g_copy(u32 *d, int dw, int dh, int x, int y, const u32 *s, int sw, int w, int h) {
    LIM
    for (int j = y0; j < y1; j++) {
        memcpy(d + j * dw + x0, s + (j - y) * sw + (x0 - x), (x1 - x0) * 4);
    }
}

// Enlarge or shrink the whole picture s (sw x sh) to d (dw x dh), smoothly: each new pixel is mixed from the
// four nearest old ones. Positions are counted in 1/65536 pixel. Does not use the clip box.
void g_scale(u32 *d, int dw, int dh, const u32 *s, int sw, int sh) {
    u32 fx = ((u32)sw << 16) / dw;
    u32 fy = ((u32)sh << 16) / dh;
    for (int j = 0; j < dh; j++) {
        u32 v = j * fy;
        int y = v >> 16;
        int yb = y + 1 < sh ? y + 1 : y; // the row below, or the last one
        u32 b = (v >> 8) & 255;
        const u32 *p = s + y * sw;
        const u32 *q = s + yb * sw;
        u32 u = 0;
        for (int i = 0; i < dw; i++, u += fx) {
            int x = u >> 16;
            int xb = x + 1 < sw ? x + 1 : x;
            u32 a = (u >> 8) & 255;
            d[j * dw + i] =
                mul(mul(p[x], 255 - a) + mul(p[xb], a), 255 - b) + mul(mul(q[x], 255 - a) + mul(q[xb], a), b);
        }
    }
}

// Put the rectangle x0,y0,x1,y1 of the finished picture s on the glass.
//   fb    the memory of the screen, always 800x480
//   turn  0 as it is, 2 upside down (s is 800 wide); 1 and 3 upright (s is 480 wide, 800 high)
//   dim   software dimmer, 255 = none. It leaves alpha alone, because alpha 0 is where the video layer
//         beneath the interface shows through.
// Does not use the clip box. The sizes are written into the code: change them for another screen.
void g_present(u32 *fb, const u32 *s, int x0, int y0, int x1, int y1, int turn, int dim) {
    int w = turn & 1 ? 480 : 800;
    int h = turn & 1 ? 800 : 480;
    if (x0 < 0) {
        x0 = 0;
    }
    if (y0 < 0) {
        y0 = 0;
    }
    if (x1 > w) {
        x1 = w;
    }
    if (y1 > h) {
        y1 = h;
    }
    if (x0 >= x1 || y0 >= y1) {
        return;
    }
#define PIX(v) (dim < 255 ? (mul(v, dim) & 0xffffff) | ((v) & 0xff000000) : (v))
    if (turn == 1) {
        for (int r = 480 - x1; r < 480 - x0; r++) {
            const u32 *p = s + 479 - r;
            u32 *q = fb + r * 800;
            for (int y = y0; y < y1; y++) {
                u32 v = p[y * 480];
                q[y] = PIX(v);
            }
        }
    } else if (turn == 3) {
        for (int r = x0; r < x1; r++) {
            const u32 *p = s + r;
            u32 *q = fb + r * 800 + 799;
            for (int y = y1 - 1; y >= y0; y--) {
                u32 v = p[y * 480];
                q[-y] = PIX(v);
            }
        }
    } else {
        for (int j = y0; j < y1; j++) {
            const u32 *p = s + j * 800;
            if (turn == 2) {
                u32 *q = fb + (479 - j) * 800 + 799;
                for (int i = x1 - 1; i >= x0; i--) {
                    u32 v = p[i];
                    q[-i] = PIX(v);
                }
            } else if (dim < 255) {
                u32 *q = fb + j * 800;
                for (int i = x0; i < x1; i++) {
                    u32 v = p[i];
                    q[i] = PIX(v);
                }
            } else {
                memcpy(fb + j * 800 + x0, p + x0, (x1 - x0) * 4);
            }
        }
    }
}

// Mix n 16-bit sound samples s into d: a short chime over music that is made half as loud. Too loud values
// are cut.
void g_mix16(int16_t *d, const int16_t *s, int n) {
    for (int i = 0; i < n; i++) {
        int v = d[i] * 5 / 10 + s[i];
        d[i] = v > 32767 ? 32767 : v < -32768 ? -32768 : v;
    }
}
