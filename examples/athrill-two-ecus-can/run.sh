#!/bin/sh
# Two ECUs and a Raspberry Pi 4 with ROS 2 on one CAN bus, in one process:
#   run.sh <directory of the parts> <directory for the records> [<simulated seconds>]
#   SCREEN=1     also rqt_graph on the screen of the Raspberry Pi (needs root.img), on VNC port 5987
#   REAL_TIME=1  as fast as the clock on the wall, to look at the screen. Without it as fast as it can, and always the same
set -e
[ $# = 2 ] || [ $# = 3 ] || { echo "usage: $0 <directory of the parts> <directory for the records> [<simulated seconds>]" >&2; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)/athrill; PARTS=$(cd "$1" && pwd); mkdir -p "$2"; OUT=$(cd "$2" && pwd); S=${3:-15}
for f in athrill3 athrill-cpu-armv8a.so athrill_device_bus.so ecu1.elf ecu2.elf linux.elf board.dtb ${SCREEN:+root.img}; do
	[ -e "$PARTS/$f" ] || { echo "missing: $PARTS/$f" >&2; exit 1; }
done
if [ -n "$SCREEN" ]; then
	MHZ=1000 DISK=$PARTS/root.img	# rqt_graph has much to do
else
	MHZ=100 DISK=$OUT/no-disk.img
	dd if=/dev/zero of="$DISK" bs=1024 count=1024 2> /dev/null	# the board has a disk; this one is empty
fi
{ cat "$HERE/linux.txt"
  echo "DEVICE_CPU_FREQ $MHZ
DEVICE_CONFIG_DEVICE_TREE $PARTS/board.dtb
DEVICE_CONFIG_DISK_root $DISK"
  [ -z "$SCREEN" ] || echo "DEVICE_CONFIG_SCREEN_VNC_PORT 5987"; } > "$OUT/linux-device.txt"
cp "$HERE/ecu.txt" "$OUT/ecu1-device.txt"
[ -z "$REAL_TIME" ] || echo "DEBUG_FUNC_REAL_TIME 1" >> "$OUT/ecu1-device.txt"

set -- --device-bus "$PARTS/athrill_device_bus.so" --bus-config "$HERE/buses.json" --max-delay-usec 40 \
	--machine -c1 -t $((S * 160000000)) -m "$HERE/ecu-memory.txt" -d "$OUT/ecu1-device.txt" --console-log "$OUT/ecu1.txt" "$PARTS/ecu1.elf" \
	--machine -c1 -t $((S * 160000000)) -m "$HERE/ecu-memory.txt" -d "$HERE/ecu.txt" --console-log "$OUT/ecu2.txt" "$PARTS/ecu2.elf" \
	--machine --cpu "$PARTS/athrill-cpu-armv8a.so" -c1 -t $((S * MHZ * 1000000)) -m "$HERE/linux-memory.txt" \
		-d "$OUT/linux-device.txt" --console-log "$OUT/linux.txt" "$PARTS/linux.elf"
exec "$PARTS/athrill3" "$@" > "$OUT/athrill.txt" 2>&1
