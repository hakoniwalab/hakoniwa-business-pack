#!/bin/sh
# The recipe builds the toolchain and ROS images and checks the downloads first.
set -eu
[ $# = 4 ] || { echo "usage: $0 <athrill-target-armv8a> <work> <downloads> <linux-commit>" >&2; exit 1; }
HERE=$(cd "$(dirname "$0")/.." && pwd)
TARGET=$(cd "$1" && pwd)
mkdir -p "$2"
WORK=$(cd "$2" && pwd)
DOWNLOADS=$(cd "$3" && pwd)

python3 -B "$HERE/linux/board.py" "$TARGET" "$WORK/board.dtb"
docker run --rm --pull never --platform linux/arm64 --network none \
    -v "$HERE:/example:ro" -v "$WORK:/work" --entrypoint bash athrill-two-ecus-ros \
    /example/linux/build-ros.sh
docker run --rm --pull never --network none \
    -v athrill-two-ecus-linux:/b -v "$DOWNLOADS:/sources:ro" -v "$TARGET/test:/test:ro" \
    -v "$HERE/linux:/linux:ro" -v "$WORK:/work" -w /work athrill-two-ecus-linux \
    bash /linux/pack.sh "$4"
ls -l "$WORK/linux.elf"
