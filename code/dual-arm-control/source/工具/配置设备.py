"""Update a known device profile while stopped. Does not query/change physical IDs."""
import argparse,json,shutil
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]/'app'
sys.path.insert(0,str(ROOT/'scripts'))
from package_guard import check
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--right-serial');p.add_argument('--right-firmware',help='例如 3.0.2')
p.add_argument('--left-serial');p.add_argument('--left-firmware',help='例如 1.3.1')
p.add_argument('--cameras',nargs=3,metavar=('主相机序列号','相机A序列号','相机B序列号'))
a=p.parse_args()
if not any(vars(a).values()):
 for name in ('right-hand-debug.json','left-hand-debug.json','dashboard.json'):
  print(name);print((ROOT/'deploy'/name).read_text())
 raise SystemExit(0)
check(idle=True)
updates={}
telemetry=json.loads((ROOT/'deploy/joint-telemetry.json').read_text())
for side in ('left','right'):
 serial=getattr(a,f'{side}_serial');firmware=getattr(a,f'{side}_firmware')
 if bool(serial)!=bool(firmware):p.error('更新手身份时必须同时提供序列号和固件版本')
 if not serial:continue
 try:fw=[int(x) for x in firmware.split('.')];assert len(fw)==3 and all(0<=x<=255 for x in fw)
 except (ValueError,AssertionError):p.error('固件必须是三个 0–255 的整数，如 3.0.2')
 cfg=json.loads((ROOT/f'deploy/{side}-hand-debug.json').read_text())
 cfg.update(serial=serial,firmware=fw,evidence='Operator supplied device profile')
 updates[f'{side}-hand-debug.json']=cfg
 for item in telemetry['interfaces']:
  if item['role']=='hand_'+side:item.update(serial=serial,firmware=fw)
 updates['joint-telemetry.json']=telemetry
if a.cameras:
 cfg=json.loads((ROOT/'deploy/dashboard.json').read_text())
 for cam,serial in zip(cfg['cameras'],a.cameras):cam.update(serial=serial,mount='安装位置待确认')
 cfg['cup_perception']['serial']=a.cameras[0]
 cfg.update(verified_at=None,evidence='Operator supplied profile; extrinsic calibration required')
 updates['dashboard.json']=cfg
for name,data in updates.items():
 path=ROOT/'deploy'/name
 backup=path.with_suffix(path.suffix+'.before-device-edit')
 if not backup.exists():shutil.copy2(path,backup)
 path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
print('配置已更新。更换相机后请重跑安装.sh 更新 USB 权限，并重新标定；设备身份将在启动时核验。')
