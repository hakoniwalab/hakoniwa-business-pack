FROM ros:jazzy@sha256:87607f86c5b50042f4f0c966554e0e0b8ebf31b95834b7fd37855a81995be363

RUN apt-get update && apt-get install -y --no-install-recommends \
    ros-jazzy-rqt-graph python3-pyqt5 graphviz fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && test -x /usr/bin/dot \
    && test -f /usr/lib/aarch64-linux-gnu/qt5/plugins/platforms/libqlinuxfb.so
