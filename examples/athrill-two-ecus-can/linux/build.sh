#!/bin/sh
# Builds the Linux of this example, linux.elf, and its board for Athrill, board.dtb.
#   build.sh <athrill-target-armv8a> <directory for the result>
# Before, in athrill-target-armv8a (docs/testing.md, "Linux"): docker build -t athrill-armv8a-toolchain docker/,
# test/linux/fetch.sh, test/linux/build.sh. ROS_IMAGE is a Docker image for arm64 with ROS 2 Jazzy and its build tools.
set -e
[ $# = 2 ] || { echo "usage: $0 <athrill-target-armv8a> <directory for the result>"; exit 1; }
HERE=$(cd "$(dirname "$0")/.." && pwd); TARGET=$(cd "$1" && pwd); mkdir -p "$2"; WORK=$(cd "$2" && pwd)
ROS_IMAGE=${ROS_IMAGE:-ros:jazzy}
[ -f "$TARGET/test/linux/build/busybox" ] || { echo "missing: $TARGET/test/linux/build/busybox (see the first lines of this file)"; exit 1; }
python3 -B "$HERE/linux/board.py" "$TARGET" "$WORK/board.dtb"
docker run --rm --pull never --platform linux/arm64 --network none -v "$HERE:/example:ro" -v "$WORK:/work" --entrypoint bash "$ROS_IMAGE" \
	/example/linux/build-ros.sh
docker run --rm --pull never --network none -v athrill-armv8a-linux:/b:ro -v athrill-two-ecus-linux:/o -v "$TARGET/test:/test:ro" \
	-v "$HERE/linux:/linux:ro" -v "$WORK:/work" -w /work athrill-armv8a-toolchain sh /linux/pack.sh
ls -l "$WORK/linux.elf"
