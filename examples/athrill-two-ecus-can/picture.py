#!/usr/bin/env python3
"""picture.py <console record of Linux> <file.png>: waits until rqt_graph has drawn the topic, then saves the screen (VNC port 5987)."""
from pathlib import Path
import socket
import struct
import sys
import time
import zlib

DRAWN = b"/can0/ecu1/count -> /raspi4/count_display"


class Screen:
    """The least of RFB 3.8: no password, one whole picture, not compressed."""

    def __init__(self, port):
        self.connection = socket.create_connection(("127.0.0.1", port), 30)

    def read(self, size):
        data = bytearray()
        while len(data) < size:
            part = self.connection.recv(size - len(data))
            if not part:
                sys.exit("the screen was closed")
            data += part
        return bytes(data)

    def numbers(self, layout):
        return struct.unpack(">" + layout, self.read(struct.calcsize(">" + layout)))

    def picture(self):
        send = self.connection.sendall
        self.read(12)
        send(b"RFB 003.008\n")
        self.read(self.numbers("B")[0])
        send(b"\1")
        if self.numbers("I")[0]:
            sys.exit("the screen refused")
        send(b"\1")
        width, height = self.numbers("HH")
        self.read(16)
        self.read(self.numbers("I")[0])
        send(struct.pack(">B3xBBBBHHHBBB3x", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))
        send(struct.pack(">BxHi", 2, 1, 0))
        send(struct.pack(">BBHHHH", 3, 0, 0, 0, width, height))
        pixels, missing = bytearray(width * height * 4), width * height
        while missing > 0:
            if self.numbers("Bx")[0]:
                sys.exit("not a picture")
            for _ in range(self.numbers("H")[0]):
                x, y, w, h, _ = self.numbers("HHHHi")
                for row in range(y, y + h):
                    start = (row * width + x) * 4
                    pixels[start:start + w * 4] = self.read(w * 4)
                missing -= w * h
        return width, height, pixels


def png(width, height, pixels):
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = pixels[2::4], pixels[1::4], pixels[0::4]
    rows = b"".join(b"\0" + rgb[y * width * 3:(y + 1) * width * 3] for y in range(height))

    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


if len(sys.argv) != 3:
    sys.exit(__doc__)
record, output = Path(sys.argv[1]), Path(sys.argv[2])
until = time.monotonic() + 600
while not (record.exists() and DRAWN in record.read_bytes()):
    if time.monotonic() > until:
        sys.exit("rqt_graph did not draw the topic within 10 minutes")
    time.sleep(0.5)
time.sleep(2)  # the picture follows the text
output.write_bytes(png(*Screen(5987).picture()))
print(f"{output}: rqt_graph")
