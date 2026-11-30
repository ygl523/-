#!/usr/bin/env bash
set -euo pipefail
[[ $EUID == 0 ]] || { echo '需要 sudo'; exit 1; }
CCF_DEPLOY_DIR='/home/linkerbot/可视化界面第一版/可视化界面/app/deploy'
visudo -cf "$CCF_DEPLOY_DIR/ccf-local-can.sudoers"
modprobe can
modprobe can_raw
modprobe peak_usb
install -o root -g root -m 0755 "$CCF_DEPLOY_DIR/ccf-local-can" /usr/local/sbin/ccf-local-can
install -o root -g root -m 0440 "$CCF_DEPLOY_DIR/ccf-local-can.sudoers" /etc/sudoers.d/ccf-local-can
install -o root -g root -m 0644 "$CCF_DEPLOY_DIR/99-ccf-local-machine.rules" /etc/udev/rules.d/99-ccf-local-machine.rules
udevadm control --reload-rules
udevadm trigger --subsystem-match=usb --attr-match=idVendor=2bc5
udevadm trigger --subsystem-match=video4linux
udevadm settle
echo 'CAN 内核驱动和设备权限就绪；未启动设备控制。'
