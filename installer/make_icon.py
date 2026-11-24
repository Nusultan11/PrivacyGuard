"""Developer tool: draw installer/privacyguard.ico (the app's shield mark) without image libraries."""

import struct
import zlib
from pathlib import Path


def _inside_shield(x: float, y: float) -> bool:
    # The favicon path on a 32-unit grid: M16 2 4 7v8c0 7.5 5 13.2 12 15 7-1.8 12-7.5 12-15V7z
    if y < 2 or y > 30 or x < 4 or x > 28:
        return False
    if y < 7:
        return abs(x - 16) <= (y - 2) * 12 / 5
    if y <= 15:
        return True
    t = (y - 15) / 15  # The lower curve narrows to the tip at y = 30.
    half = 12 * (1 - t ** 1.6)
    return abs(x - 16) <= half


def _pixel(x: float, y: float) -> tuple[int, int, int, int]:
    if 9 <= x <= 23 and 12 <= y <= 16:
        return 255, 227, 90, 255
    if 9 <= x <= 18 and 18 <= y <= 21:
        return 233, 238, 252, 255
    if _inside_shield(x, y):
        return 35, 70, 196, 255
    return 0, 0, 0, 0


def _png(size: int) -> bytes:
    rows = []
    samples = 4
    for py in range(size):
        row = bytearray([0])
        for px in range(size):
            acc = [0, 0, 0, 0]
            for sy in range(samples):
                for sx in range(samples):
                    x = (px + (sx + 0.5) / samples) * 32 / size
                    y = (py + (sy + 0.5) / samples) * 32 / size
                    pixel = _pixel(x, y)
                    for index in range(4):
                        acc[index] += pixel[index] * (pixel[3] if index < 3 else 255) // 255
            alpha = acc[3] // (samples * samples)
            if alpha:
                row += bytes(min(255, channel * 255 // acc[3]) for channel in acc[:3]) + bytes([alpha])
            else:
                row += b"\0\0\0\0"
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) \
        + chunk(b"IEND", b"")


def main() -> None:
    sizes = (16, 32, 48, 256)
    images = [_png(size) for size in sizes]
    offset = 6 + 16 * len(images)
    entries = b""
    for size, image in zip(sizes, images):
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(image), offset)
        offset += len(image)
    Path(__file__).with_name("privacyguard.ico").write_bytes(
        struct.pack("<HHH", 0, 1, len(images)) + entries + b"".join(images))


if __name__ == "__main__":
    main()
