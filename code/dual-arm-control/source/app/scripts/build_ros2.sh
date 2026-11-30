#!/usr/bin/env bash
# Build/import the core ROS package. This script never starts a hardware node.
set -eo pipefail
CCF_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_ROOT"
if [[ ! -r /opt/ros/jazzy/setup.bash ]]; then
    echo 'ROS 2 Jazzy missing: system installation requires the competition operator.' >&2
    exit 2
fi
source /opt/ros/jazzy/setup.bash
if [[ ! -x .ros-venv/bin/python ]]; then
    python3 -m venv --system-site-packages .ros-venv
fi
.ros-venv/bin/python -m pip install 'python-can==4.6.1'
.ros-venv/bin/python -m colcon --log-base reports/ros-build-log build \
    --base-paths repos/linkerhand-ros2-sdk --packages-select linker_hand_ros2_sdk \
    --build-base ros2_ws/build --install-base ros2_ws/install --symlink-install
source ros2_ws/install/setup.bash
.ros-venv/bin/python -c 'from linker_hand_ros2_sdk.linker_hand_advanced_o6 import LinkerHandAdvancedO6; print("O6 ROS import OK; no node instantiated")'
