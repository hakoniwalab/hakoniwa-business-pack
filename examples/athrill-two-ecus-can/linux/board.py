#!/usr/bin/env python3
"""board.py <athrill-target-armv8a> <file>: the Raspberry Pi 4 of raspi4-can.dts for Athrill, as a Devicetree blob."""
from pathlib import Path
import sys

target, output = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(target / "tools"))
import generate_test_dtb as dt  # noqa: E402

board = dt.raspi4_board()
board["gpio@fe200000"]["interrupts"] = [cell for irq in range(113, 117) for cell in (dt.SPI, irq, dt.LEVEL_HIGH)]
spi = board["spi@fe204000"]
spi["cs-gpios"] += [dt.GPIO, 7, 1]
clock = 1 + max(node["phandle"][0] for node in board.values() if isinstance(node, dict) and "phandle" in node)
board["can-clock"] = {"compatible": ("fixed-clock",), "phandle": [clock], "#clock-cells": [0], "clock-frequency": [16000000]}
spi["can@1"] = {
    "compatible": ("microchip,mcp2515",),
    "reg": [1],
    "clocks": [clock],
    "spi-max-frequency": [10000000],
    "int-gpios": [dt.GPIO, 24, 1],
    "athrill,bus": ("can0",),
}
# The firmware, which gives Linux its screen
board["mailbox@fe00b880"] = {
    "compatible": ("brcm,bcm2835-mbox",),
    "reg": [0, 0xFE00B880, 0, 0x40],
    "interrupts": [dt.SPI, 33, dt.LEVEL_HIGH],
    "athrill,board-revision": [0x00A03111],  # 4 B, revision 1.1, 1 GB
    "athrill,arm-memory": [0, 0x3C000000],
    "athrill,framebuffer-memory": [0x3C000000, 0x01000000],
    "athrill,framebuffer-size": [1280, 720],
}
board["disk@fd581000"] = {
    "compatible": ("athrill,virtio-block", "virtio,mmio"),
    "reg": [0, 0xFD581000, 0, 0x200],
    "interrupts": [dt.SPI, 158, dt.LEVEL_HIGH],
    "athrill,disk": ("root",),
    "read-only": [],
}
output.write_bytes(dt.blob(board))
