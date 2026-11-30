#!/usr/bin/env python3
"""Temporarily switch to 335L high-resolution calibration; restore the saved camera setup."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from urllib.request import Request, urlopen

from cup_task_waypoints import save

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT/'deploy/dashboard.json'
BACKUP = ROOT/'reports/camera-mode-before.json'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('calibration-highres', 'restore', 'status'))
    args = parser.parse_args()
    config = json.loads(CONFIG.read_text())
    if args.mode == 'status':
        print(json.dumps({'mode': config.get('temporary_camera_mode', 'normal'),
                          'cameras': config['cameras'], 'restore_backup': str(BACKUP)}, ensure_ascii=False, indent=2))
        return
    if args.mode == 'restore':
        original = json.loads(BACKUP.read_text())
        config['cameras'] = original['cameras']
        config.pop('temporary_camera_mode', None)
        save(CONFIG, config)
        print('已恢复切换前的相机配置；相机管理服务将自动重新打开三路相机。')
        return
    if config.get('temporary_camera_mode'):
        print('当前已处于高分辨率标定模式，保留现有采集批次。')
        return
    save(BACKUP, config)
    primary = config['cameras'][0]['serial']
    for camera in config['cameras']:
        camera['enabled'] = camera['serial'] == primary
        if camera['enabled']:
            camera.update(size='1280x800', depth_size='640x480', fps=10, jpeg_quality=95, color_png=True)
    config['temporary_camera_mode'] = {'name': '335L-calibration-highres',
        'started_at': datetime.now().astimezone().isoformat(), 'backup': str(BACKUP)}
    # Preserve every existing image and pose; switch the active collection only.
    request = Request('http://127.0.0.1:8784/api/new-session', data=b'{}',
                      headers={'Content-Type': 'application/json'}, method='POST')
    with urlopen(request, timeout=10) as response:
        session = json.load(response)['state']['session']
    save(CONFIG, config)
    print(json.dumps({'mode': config['temporary_camera_mode'], 'new_dataset': session['path']}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
