# In the toolchain container (build.sh): the kernel, the root file system and the Devicetree into one file.
# The same sources give the same file.
set -e
export KBUILD_BUILD_TIMESTAMP="2026-01-01 00:00:00 UTC" KBUILD_BUILD_USER=athrill KBUILD_BUILD_HOST=athrill KBUILD_BUILD_VERSION=1
export ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- KCONFIG_ALLCONFIG=/tmp/all.config
CC=aarch64-linux-gnu-gcc
[ "$(uname -m)" = aarch64 ] && HOSTCC=$CC || HOSTCC=gcc
cat /test/linux/linux.config /linux/linux.config > $KCONFIG_ALLCONFIG
make -s -C /b/linux O=/o HOSTCC=$HOSTCC allnoconfig
grep '^CONFIG_' /linux/linux.config | while read -r line; do grep -Fxq "$line" /o/.config || { echo "the kernel has no $line"; exit 1; }; done
make -s -C /b/linux O=/o HOSTCC=$HOSTCC -j4 Image scripts_dtc
# Copies with one date, which goes into the file, too
cp -r root /tmp/root; mkdir -p /tmp/root/demo
cp /linux/screen.sh /linux/screen.py /tmp/root/demo/; cp /linux/init /test/linux/build/busybox /tmp/
find /tmp/root /tmp/init /tmp/busybox -exec touch -h -d @1767225600 {} +
sed -e 's# /test/init # /tmp/init #' -e 's# /out/busybox # /tmp/busybox #' /test/linux/root.list > /tmp/root.list
(cd /tmp/root
 find . -mindepth 1 -type d | LC_ALL=C sort | sed 's#^\.##; s#.*#dir & 0755 0 0#'
 find . -type f | LC_ALL=C sort | sed 's#^\.##; s#.*#file & /tmp/root& 0755 0 0#') >> /tmp/root.list
/o/usr/gen_init_cpio -t 1767225600 /tmp/root.list > /tmp/rootfs.cpio
END=$((0x8000000 + $(stat -c %s /tmp/rootfs.cpio)))
$CC -E -nostdinc -undef -D__DTS__ -DONE_CORE -x assembler-with-cpp -I /test/linux -I /b/linux/scripts/dtc/include-prefixes \
	-DROOTFS_START=0x8000000 -DROOTFS_END=$END /linux/raspi4-can.dts > /tmp/board.dts
/o/scripts/dtc/dtc -q -I dts -O dtb -o /tmp/board.dtb /tmp/board.dts
$CC -c -o /tmp/firmware.o /test/interrupt/firmware.S -DUART=0xfe201000
$CC -c -o /tmp/screen.o /linux/screen.S -DDEVICETREE='"/tmp/board.dtb"' -DROOTFS='"/tmp/rootfs.cpio"' -DUART=0xfe201000 \
	-I/test/linux -Wa,-I/o/arch/arm64/boot
$CC -nostdlib -static -Wl,--build-id=none,--no-warn-rwx-segments,--defsym=RAM=0 -T /test/linux/boot.ld -o linux.elf /tmp/firmware.o /tmp/screen.o
