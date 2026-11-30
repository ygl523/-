"""Generate scoped helper and USB rules for this account/path; no hardware access."""
from pathlib import Path
import getpass,json,re,shlex,os
root=Path(__file__).resolve().parents[1]
app=root/'app';deploy=app/'deploy'
if os.geteuid()==0:raise SystemExit('请以接收方普通用户运行此脚本')
user=getpass.getuser()
if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*\$?',user):raise SystemExit('请由管理员审核特殊用户名的 sudoers 规则')
for name in ('hand-control','arm-control','joint-telemetry'):
    (app/'reports').mkdir(exist_ok=True)
    (app/f'reports/{name}.lock').touch(exist_ok=True)
text=(root/'驱动/ccf-local-can.template').read_text()
text=text.replace("ROOT = Path('__INSTALL_ROOT__')",f'ROOT = Path({str(app)!r})')
(deploy/'ccf-local-can').write_text(text)
(deploy/'ccf-local-can.sudoers').write_text(f'{user} ALL=(root) NOPASSWD: /usr/local/sbin/ccf-local-can up, /usr/local/sbin/ccf-local-can down\n')
rules=['# Scoped to configured cameras; generated for current account.']
for camera in json.loads((deploy/'dashboard.json').read_text())['cameras']:
    serial=camera['serial']
    if not re.fullmatch(r'[A-Za-z0-9_-]+',serial):raise SystemExit('相机序列号格式无效')
    rules += [f'SUBSYSTEM=="usb", ENV{{DEVTYPE}}=="usb_device", ATTR{{idVendor}}=="2bc5", ATTR{{serial}}=="{serial}", OWNER="{user}"',f'SUBSYSTEM=="video4linux", ATTRS{{idVendor}}=="2bc5", ATTRS{{serial}}=="{serial}", OWNER="{user}"']
(deploy/'99-ccf-local-machine.rules').write_text('\n'.join(rules)+'\n')
installer='''#!/usr/bin/env bash
set -euo pipefail
[[ $EUID == 0 ]] || { echo '需要 sudo'; exit 1; }
CCF_DEPLOY_DIR=__DEPLOY__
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
'''
(deploy/'install-generated-permissions.sh').write_text(installer.replace('__DEPLOY__',shlex.quote(str(deploy))))
print('已生成当前用户和安装路径的权限文件。')
