# In the ROS 2 container (build.sh): the programs into /demo, and then all files that they open, into /work/root
set -e
. /opt/ros/jazzy/setup.sh
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST HOME=/tmp
cmake -S /example/ros2 -B /tmp/build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/demo > /tmp/log 2>&1 \
	&& cmake --build /tmp/build --parallel 3 >> /tmp/log 2>&1 && cmake --install /tmp/build >> /tmp/log 2>&1 || { tail -30 /tmp/log; exit 1; }
grep -i "warning:" /tmp/log || true
# Together, so that each finds the other and opens all it needs
for program in count_display can_receiver; do
	LD_DEBUG=files LD_DEBUG_OUTPUT=/tmp/open-$program timeout -s INT 5 /demo/bin/$program > /dev/null 2>&1 &
done
wait
PROGRAMS="/demo/bin/can_receiver /demo/bin/count_display /demo/bin/can_up"
ROOT=/work/root; rm -rf $ROOT; mkdir -p $ROOT
# shellcheck disable=SC2086
{ ldd $PROGRAMS | grep -o '/[^ )]*'; grep -ohE 'calling init: .*' /tmp/open-* | sed 's/calling init: //'; } | sed 's/:$//' | sort -u > /tmp/files
while read -r file; do
	[ -f "$file" ] || continue
	mkdir -p "$ROOT$(dirname "$file")"; cp -L "$file" "$ROOT$file"
done < /tmp/files
for file in $PROGRAMS; do mkdir -p "$ROOT$(dirname "$file")"; cp "$file" "$ROOT$file"; done
INDEX=opt/ros/jazzy/share/ament_index/resource_index
mkdir -p "$ROOT/$INDEX"
cp -r "/$INDEX/rmw_typesupport" "/$INDEX/packages" "$ROOT/$INDEX/"
find $ROOT -type f \( -name '*.so*' -o -path '*/demo/bin/*' \) -exec strip --strip-unneeded {} +
du -sm $ROOT
