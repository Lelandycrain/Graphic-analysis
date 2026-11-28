# -*- coding: utf-8 -*-
"""生成 PWA 图标（纯标准库，无 Pillow）：深色底 + 蓝色上涨箭头。"""
import struct
import zlib

BG = (15, 17, 21, 255)        # #0f1115
ACC = (61, 126, 255, 255)     # #3d7eff
W = (255, 255, 255, 255)


def png(w: int, h: int, pixels) -> bytes:
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw.extend(pixels[y * w + x])

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def draw(size: int, maskable: bool = False) -> bytes:
    px = [BG] * (size * size)
    c = size / 2.0
    pad = size * (0.20 if maskable else 0.10)
    # 圆角方块底
    r = size * 0.22
    for y in range(size):
        for x in range(size):
            dx = max(abs(x - c) - (c - pad - r), 0)
            dy = max(abs(y - c) - (c - pad - r), 0)
            if (dx * dx + dy * dy) ** 0.5 <= r:
                px[y * size + x] = (23, 26, 33, 255)
    # 上涨折线（3 段，带箭头）
    pts = [(0.26, 0.66), (0.42, 0.50), (0.54, 0.58), (0.74, 0.34)]
    pts = [(int(x * size), int(y * size)) for x, y in pts]
    lw = max(2, int(size * 0.055))
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for s in range(steps + 1):
            x = int(x0 + (x1 - x0) * s / steps)
            y = int(y0 + (y1 - y0) * s / steps)
            for oy in range(-lw, lw + 1):
                for ox in range(-lw, lw + 1):
                    if ox * ox + oy * oy <= lw * lw:
                        xx, yy = x + ox, y + oy
                        if 0 <= xx < size and 0 <= yy < size:
                            px[yy * size + xx] = ACC
    # 箭头（右上三角）
    ax, ay = pts[-1]
    k = int(size * 0.075)
    for dy in range(-k, k + 1):
        for dx in range(0, k + 1):
            if dx <= (k - abs(dy)) * 1.2:
                xx, yy = ax + dx, ay + dy
                if 0 <= xx < size and 0 <= yy < size:
                    px[yy * size + xx] = W
    return png(size, size, px)


for s, name in ((192, "web/icon-192.png"), (512, "web/icon-512.png"),
                (512, "web/icon-512-maskable.png")):
    data = draw(s, maskable=name.endswith("maskable.png"))
    open(name, "wb").write(data)
    print(name, len(data), "bytes")
