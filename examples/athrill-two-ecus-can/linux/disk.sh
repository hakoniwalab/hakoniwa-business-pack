#!/bin/sh
set -eu
export LC_ALL=C E2FSPROGS_FAKE_TIME=1767225600
mkdir /tmp/root
tar -xf root.tar -C /tmp/root
cd /tmp/root
mkdir -p dev proc sys tmp
rm -rf usr/include opt/ros/jazzy/include usr/src usr/share/doc usr/share/doc-base \
    usr/share/man usr/share/info usr/share/cmake* usr/lib/gcc usr/lib/llvm-* \
    usr/bin/cmake* usr/bin/gcc* usr/bin/g++* usr/bin/*-gcc* usr/bin/*-g++* \
    usr/bin/cc usr/bin/c++ usr/bin/cpp* usr/bin/*-cpp* usr/bin/clang* \
    var/lib/apt/lists/* var/cache/apt/* var/log/* tmp/*
find . \( -name '*.a' -o -name '*.la' -o -name '*.pyc' \) -delete
find . -exec touch -h -d "@$E2FSPROGS_FAKE_TIME" {} +
size=$(du -sk --apparent-size . | cut -f1)
mb=$((size * 115 / 102400 + 64))
cd /work
mke2fs -t ext4 -O ^has_journal -U 5e4761b2-5226-4a25-8400-7e1e8836e025 \
    -E hash_seed=2ec1ab33-3f5e-4adf-b30d-d05ad5e66157 -m 0 -d /tmp/root root.img "${mb}M"
chown --reference=. root.img
