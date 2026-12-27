"""A small QR code maker.

make(text) returns rows of True/False. It knows only what is needed here: bytes, error level L, versions 1
to 5 (up to 106 letters) and always mask pattern 0.

E and G are the powers and logarithms of the number field that the error correction works in.
"""

DATA = (0, 19, 34, 55, 80, 108)
ECC = (0, 7, 10, 15, 20, 26)
E = [1] * 512
G = [0] * 256
for i in range(1, 255):
    E[i] = E[i - 1] * 2 ^ (0x11D if E[i - 1] > 127 else 0)
for i in range(255):
    G[E[i]] = i
    E[i + 255] = E[i]


def ecc(d, n):
    """n error correction bytes (Reed-Solomon) for the data d."""
    g = [1]
    for i in range(n):
        h = g + [0]
        for j, x in enumerate(g):
            h[j + 1] ^= E[G[x] + i] if x else 0
        g = h
    r = list(d) + [0] * n
    for i in range(len(d)):
        if r[i]:
            k = G[r[i]]
            for j, x in enumerate(g):
                r[i + j] ^= E[G[x] + k] if x else 0
    return r[-n:]


def make(text):
    """text -> list of rows, True is black. Without the white border."""
    b = text.encode()
    v = next(v for v in range(1, 6) if len(b) + 2 <= DATA[v])
    n = 17 + 4 * v
    bits = "0100" + format(len(b), "08b") + "".join(format(x, "08b") for x in b)
    cap = DATA[v] * 8
    bits += "0" * min(4, cap - len(bits))
    bits += "0" * (-len(bits) % 8)
    d = [int(bits[i : i + 8], 2) for i in range(0, len(bits), 8)]
    k = 0
    while len(d) < DATA[v]:
        d.append((236, 17)[k % 2])
        k += 1
    d += ecc(d, ECC[v])
    q = [[None] * n for _ in range(n)]
    # the three big squares
    for y0, x0 in ((0, 0), (0, n - 7), (n - 7, 0)):
        for y in range(-1, 8):
            for x in range(-1, 8):
                if 0 <= y0 + y < n and 0 <= x0 + x < n:
                    q[y0 + y][x0 + x] = (
                        0 <= y < 7 and 0 <= x < 7 and (y in (0, 6) or x in (0, 6) or 1 < y < 5 and 1 < x < 5)
                    )
    # the small square and the two dotted lines
    if v > 1:
        m = n - 7
        for y in range(-2, 3):
            for x in range(-2, 3):
                q[m + y][m + x] = max(abs(x), abs(y)) != 1
    for i in range(8, n - 8):
        q[6][i] = q[i][6] = i % 2 == 0
    f = "111011111000100"  # says: error level L, mask 0; already with its own error correction
    q[n - 8][8] = True
    for i, (y, x) in enumerate(
        [
            (8, 0),
            (8, 1),
            (8, 2),
            (8, 3),
            (8, 4),
            (8, 5),
            (8, 7),
            (8, 8),
            (7, 8),
            (5, 8),
            (4, 8),
            (3, 8),
            (2, 8),
            (1, 8),
            (0, 8),
        ]
    ):
        q[y][x] = f[i] == "1"
    for i in range(15):
        y, x = (n - 1 - i, 8) if i < 7 else (8, n - 15 + i)
        q[y][x] = f[i] == "1"
    # the data runs in columns of two, up and down, from the right edge
    s = "".join(format(x, "08b") for x in d)
    i = 0
    up = True
    x = n - 1
    while x > 0:
        if x == 6:
            x -= 1
        for y in (range(n - 1, -1, -1) if up else range(n)):
            for c in (x, x - 1):
                if q[y][c] is None:
                    q[y][c] = (i < len(s) and s[i] == "1") != ((y + c) % 2 == 0)
                    i += 1
        up = not up
        x -= 2
    return q
