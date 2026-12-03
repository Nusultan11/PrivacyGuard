"""Developer tool: draw installer/privacyguard.ico (the app's label mark) without image libraries."""

import struct
import zlib
from pathlib import Path

# The favicon on a 32-unit grid: a rounded tile, white label brackets and the hidden-value bar.
_TILE, _BRACKET, _BAR = (28, 106, 80, 255), (255, 255, 255, 255), (255, 211, 77, 255)


def _in_tile(x: float, y: float) -> bool:
    if not (2 <= x <= 30 and 2 <= y <= 30):
        return False
    radius = 6
    cx = min(max(x, 2 + radius), 30 - radius)
    cy = min(max(y, 2 + radius), 30 - radius)
    return (x - cx) ** 2 + (y - cy) ** 2 <= radius ** 2


def _in_brackets(x: float, y: float) -> bool:
    half = 1.3  # stroke-width 2.6
    for stem, end in ((8.5, 12.5), (23.5, 19.5)):
        outer = stem - half if end > stem else stem + half
        if abs(x - stem) <= half and 8.5 - half <= y <= 23.5 + half:
            return True
        if min(outer, end) <= x <= max(outer, end) and (abs(y - 8.5) <= half or abs(y - 23.5) <= half):
            return True
    return False


def _pixel(x: float, y: float) -> tuple[int, int, int, int]:
    if not _in_tile(x, y):
        return 0, 0, 0, 0
    if 12 <= x <= 20 and 13.5 <= y <= 18.5:
        return _BAR
    if _in_brackets(x, y):
        return _BRACKET
    return _TILE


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
