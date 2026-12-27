#!/bin/bash
set -eo pipefail
export KBUILD_BUILD_TIMESTAMP="2026-01-01 00:00:00 UTC" KBUILD_BUILD_USER=athrill KBUILD_BUILD_HOST=athrill KBUILD_BUILD_VERSION=1
export SOURCE_DATE_EPOCH=1767225600 LC_ALL=C ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu-
CC=aarch64-linux-gnu-gcc
[ "$(uname -m)" = aarch64 ] && HOSTCC=$CC || HOSTCC=gcc

# Extract on the volume, where Linux filenames differing only in case can coexist.
if [ ! -f /b/commit ] || [ "$(cat /b/commit)" != "$1" ] || [ ! -d /b/linux ]; then
    rm -rf /b/linux /b/o /b/commit
    mkdir /b/linux
    git -c safe.directory=/sources/linux.git --git-dir=/sources/linux.git archive "$1" | tar -x -C /b/linux
    echo "$1" > /b/commit
fi
rm -rf /b/busybox-1.36.1
tar -xjf /sources/busybox-1.36.1.tar.bz2 -C /b
busybox=/b/busybox-1.36.1
make -s -C "$busybox" HOSTCC="$HOSTCC" defconfig
sed -i -e 's/^# CONFIG_STATIC is not set/CONFIG_STATIC=y/' -e 's/^CONFIG_TC=y/# CONFIG_TC is not set/' "$busybox/.config"
make -s -C "$busybox" HOSTCC="$HOSTCC" -j4 busybox

export KCONFIG_ALLCONFIG=/tmp/all.config
cat /test/linux/linux.config /linux/linux.config > $KCONFIG_ALLCONFIG
mkdir -p /b/o
make -s -C /b/linux O=/b/o HOSTCC=$HOSTCC allnoconfig
grep '^CONFIG_' /linux/linux.config | while read -r line; do grep -Fxq "$line" /b/o/.config || { echo "the kernel has no $line"; exit 1; }; done
make -s -C /b/linux O=/b/o HOSTCC=$HOSTCC -j4 Image scripts_dtc
# Copies with one date, which goes into the file, too
cp -r root /tmp/root; mkdir -p /tmp/root/demo
cp /linux/screen.sh /linux/screen.py /tmp/root/demo/; cp /linux/init "$busybox/busybox" /tmp/
find /tmp/root /tmp/init /tmp/busybox -exec touch -h -d @1767225600 {} +
sed -e 's# /test/init # /tmp/init #' -e 's# /out/busybox # /tmp/busybox #' /test/linux/root.list > /tmp/root.list
(cd /tmp/root
 find . -mindepth 1 -type d | LC_ALL=C sort | sed 's#^\.##; s#.*#dir & 0755 0 0#'
 find . -type f | LC_ALL=C sort | sed 's#^\.##; s#.*#file & /tmp/root& 0755 0 0#') >> /tmp/root.list
/b/o/usr/gen_init_cpio -t 1767225600 /tmp/root.list > /tmp/rootfs.cpio
END=$((0x8000000 + $(stat -c %s /tmp/rootfs.cpio)))
$CC -E -nostdinc -undef -D__DTS__ -DONE_CORE -x assembler-with-cpp -I /test/linux -I /b/linux/scripts/dtc/include-prefixes \
	-DROOTFS_START=0x8000000 -DROOTFS_END=$END /linux/raspi4-can.dts > /tmp/board.dts
/b/o/scripts/dtc/dtc -q -I dts -O dtb -o /tmp/board.dtb /tmp/board.dts
$CC -c -o /tmp/firmware.o /test/interrupt/firmware.S -DUART=0xfe201000
$CC -c -o /tmp/screen.o /linux/screen.S -DDEVICETREE='"/tmp/board.dtb"' -DROOTFS='"/tmp/rootfs.cpio"' -DUART=0xfe201000 \
	-I/test/linux -Wa,-I/b/o/arch/arm64/boot
$CC -nostdlib -static -Wl,--build-id=none,--no-warn-rwx-segments,--defsym=RAM=0 -T /test/linux/boot.ld -o linux.elf /tmp/firmware.o /tmp/screen.o
chown --reference=. linux.elf
