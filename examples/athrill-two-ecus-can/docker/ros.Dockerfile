FROM ros:jazzy@sha256:87607f86c5b50042f4f0c966554e0e0b8ebf31b95834b7fd37855a81995be363

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake ros-jazzy-ament-cmake ros-jazzy-rclcpp ros-jazzy-std-msgs \
    ros-jazzy-rmw-fastrtps-cpp \
    && rm -rf /var/lib/apt/lists/*
