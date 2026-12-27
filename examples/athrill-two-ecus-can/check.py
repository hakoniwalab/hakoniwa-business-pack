#!/usr/bin/env python3
"""check.py <records of a run> [<records of another run> ...]: what ECU 1 sent, ECU 2 and ROS 2 have; all runs are the same."""
from pathlib import Path
import re
import sys


def numbers(directory, name, pattern):
    text = (directory / name).read_text(errors="replace")
    return [int(value) for value in re.findall(pattern + r"(\d+)\r?$", text, re.MULTILINE)]


runs = [Path(argument) for argument in sys.argv[1:]]
if not runs:
    sys.exit(__doc__)
first = runs[0]
sent = numbers(first, "ecu1.txt", r"\[SW-C1\] !! : ")
ecu2 = numbers(first, "ecu2.txt", r"\[SW-C2\] !! : ")[1:]  # its first line comes before anything arrived
can = numbers(first, "linux.txt", r"^CAN 0x002 from ECU 1: ")
topic = numbers(first, "linux.txt", r"^/can0/ecu1/count: ")
late = len(sent) - len(can)
print(f"ECU 1 sent {len(sent)} counts. ECU 2 read {len(ecu2)}, ROS 2 {len(topic)} from {topic[0] if topic else '-'} on.")

failures = []
if len(sent) < 2 or sent != list(range(sent[0], sent[0] + len(sent))):
    failures.append(f"ECU 1 did not count: {sent}")
if len(ecu2) < len(sent) - 1 or ecu2 != sent[:len(ecu2)]:
    failures.append(f"ECU 2 read {ecu2}, not {sent}")
if not can or can not in (sent[late:], sent[late - 1:-1]):
    failures.append(f"the Raspberry Pi received {can}, not the end of {sent}")
if topic not in (can, can[:-1]):
    failures.append(f"the topic had {topic}, not {can}")
for run in runs[1:]:
    for name in ("ecu1.txt", "ecu2.txt", "linux.txt"):
        if (run / name).read_bytes() != (first / name).read_bytes():
            failures.append(f"{run / name} is not the same as in {first}")
if failures:
    sys.exit("FAILED: " + "\nFAILED: ".join(failures))
print(f"PASS: {len(runs)} runs" + (", all the same" if len(runs) > 1 else ""))
