#!/bin/bash
# Trace both nodes together so discovery loads the middleware and message types.
set -e
. /opt/ros/jazzy/setup.sh
set -o pipefail
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST HOME=/tmp
cmake -S /example/ros2 -B /tmp/build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/demo
cmake --build /tmp/build --parallel 3
cmake --install /tmp/build

LD_DEBUG=files LD_DEBUG_OUTPUT=/tmp/open-display timeout -s INT 5 /demo/bin/count_display &
display=$!
LD_DEBUG=files LD_DEBUG_OUTPUT=/tmp/open-receiver timeout -s INT 5 /demo/bin/can_receiver &
receiver=$!
wait "$display" || [ $? = 124 ]
# The receiver can exit after discovery because the build container has no can0.
wait "$receiver" || [ $? = 1 ] || [ $? = 124 ]

PROGRAMS="/demo/bin/can_receiver /demo/bin/count_display /demo/bin/can_up"
ROOT=/work/root
rm -rf "$ROOT"
mkdir -p "$ROOT"
ldd $PROGRAMS > /tmp/dependencies
if grep 'not found' /tmp/dependencies; then exit 1; fi
{ grep -o '/[^ )]*' /tmp/dependencies
  grep -ohE 'calling init: .*' /tmp/open-* | sed 's/calling init: //'
} | sed 's/:$//' | sort -u > /tmp/files
while read -r file; do
    [ -f "$file" ] || continue
    mkdir -p "$ROOT$(dirname "$file")"
    cp -L "$file" "$ROOT$file"
done < /tmp/files
mkdir -p "$ROOT/demo/bin"
cp $PROGRAMS "$ROOT/demo/bin/"
INDEX=opt/ros/jazzy/share/ament_index/resource_index
mkdir -p "$ROOT/$INDEX"
cp -r "/$INDEX/rmw_typesupport" "/$INDEX/packages" "$ROOT/$INDEX/"
find "$ROOT" -type f \( -name '*.so*' -o -path '*/demo/bin/*' \) -exec strip --strip-unneeded {} +
chown -R --reference=/work "$ROOT"
du -sm "$ROOT"
