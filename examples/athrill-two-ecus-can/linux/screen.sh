# On the disk, which has ROS 2 with rqt_graph: draws on the screen, without a window system
export HOME=/tmp ROS_HOME=/tmp XDG_RUNTIME_DIR=/tmp/run PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0
export QT_QPA_PLATFORM=linuxfb:fb=/dev/fb0:nographicsmodeswitch QT_QPA_FB_DISABLE_INPUT=1
unset LD_LIBRARY_PATH AMENT_PREFIX_PATH
mkdir -p -m 700 /tmp/run
. /opt/ros/jazzy/setup.sh
exec python3 /tmp/screen.py
