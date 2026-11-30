#!/usr/bin/env python3
"""Register the homepage launcher for the current desktop user; never start hardware."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def desktop_value(value):
    return str(value).replace('\\', '\\\\').replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')


def main():
    if os.geteuid() == 0:
        raise SystemExit('请以桌面登录用户运行，不要使用 sudo。')
    app = Path(__file__).resolve().parents[1] / 'app'
    launcher = app / 'scripts/open_system.sh'
    icon = app / 'web/ccf-system.svg'
    if not launcher.is_file() or not icon.is_file():
        raise SystemExit('缺少首页启动脚本或图标，请检查工程是否完整。')
    # Exec quoting is interpreted after Desktop Entry string escaping.
    argument = str(launcher).replace('%', '%%')
    for char in ('\\', '"', '`', '$'):
        argument = argument.replace(char, '\\' + char)
    entry = (app / 'deploy/ccf-system.desktop').read_text()
    entry = entry.replace('@LAUNCHER@', desktop_value('"' + argument + '"'))
    entry = entry.replace('@APP_ROOT@', desktop_value(app)).replace('@ICON@', desktop_value(icon))
    data_home = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share')
    if not data_home.is_absolute():
        raise SystemExit('XDG_DATA_HOME 必须为绝对路径。')
    applications = data_home / 'applications'
    applications.mkdir(parents=True, exist_ok=True)
    target = applications / 'ccf-system.desktop'
    with tempfile.TemporaryDirectory(prefix='.robot-launcher-', dir=applications) as staging:
        temporary = Path(staging) / target.name
        temporary.write_text(entry)
        temporary.chmod(0o644)
        if shutil.which('desktop-file-validate'):
            subprocess.run(['desktop-file-validate', str(temporary)], check=True)
        temporary.replace(target)
    if shutil.which('update-desktop-database'):
        subprocess.run(['update-desktop-database', str(applications)], check=True)
    print(f'已安装应用图标：机器人可视化\n位置：{target}\n点击只打开首页，硬件需在页面中点击“运行”。')


if __name__ == '__main__':
    main()
