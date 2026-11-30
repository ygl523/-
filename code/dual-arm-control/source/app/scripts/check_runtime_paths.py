"""Read-only relocation guard. It never opens CAN or starts device services."""
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import sys
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {'linkerbot': ('linkerbot', 'linkerbot-python-sdk'),
            'linker_robot_assets': ('linker-robot-assets', 'linker-sim-assets')}


def inspect(root=ROOT):
    root=Path(root).resolve()
    errors=[];origins={}
    if Path(sys.prefix).resolve()!=(root/'.venv').resolve():
        errors.append('请使用当前工程 app/.venv/bin/python 执行路径检查')
    marker=root/'.installed-python-root'
    if not marker.is_file() or marker.read_text().strip()!=str(root):
        errors.append('Python 环境安装位置与当前工程不一致')
    for module,(distribution,repo) in PACKAGES.items():
        source=root/'repos'/repo
        expected=source/'src'/module
        if not expected.resolve().is_relative_to(root):
            errors.append(f'{module} 的本地源码是指向工程外的链接')
        try:
            spec=importlib.util.find_spec(module)
            actual=Path(spec.origin).resolve() if spec and spec.origin else None
            origins[module]=str(actual) if actual else None
            if actual is None or not actual.is_relative_to(expected.resolve()):
                errors.append(f'{module} 引用其他工程或未安装：{actual}')
            raw=importlib.metadata.distribution(distribution).read_text('direct_url.json')
            info=json.loads(raw or '{}');url=urlsplit(info.get('url',''))
            if url.scheme!='file' or url.netloc not in ('','localhost') or Path(unquote(url.path)).resolve()!=source.resolve():
                errors.append(f'{module} 的安装来源不是当前工程仓库')
        except (ImportError,ValueError,OSError,TypeError) as exc:
            errors.append(f'{module} 无法检查：{exc}')
    return {'ok':not errors,'root':str(root),'origins':origins,'errors':errors}


if __name__=='__main__':
    result=inspect()
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if not result['ok']:
        print('已阻止启动：请先停机，按 README「本地依赖路径检查」修复或重建当前工程环境。',file=sys.stderr)
        sys.exit(1)
