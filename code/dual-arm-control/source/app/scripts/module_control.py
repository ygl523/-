"""Fixed local module launchers; share the system's lifecycle job lock."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import subprocess
import threading
import time
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler

MODULES = {
    'task1': {'name':'任务一 · 杯子取放', 'mode':'hardware', 'port':8785, 'path':'/', 'health':'/health'},
    'task2': {'name':'任务二 · 封口摆放', 'mode':'hardware', 'port':8786, 'path':'/', 'health':'/health'},
    'task3': {'name':'任务三 · 取标贴签', 'mode':'hardware', 'port':8765, 'path':'/task3.html', 'health':'/api/task3/health'},
    'scene': {'name':'空间与实时感知', 'mode':'vision', 'port':8767, 'path':'/dashboard.html', 'health':'/api/system'},
    'arms': {'name':'双臂工作台', 'mode':'hardware', 'port':8766, 'path':'/', 'health':'/api/state'},
    'hands': {'name':'灵巧手工作台', 'mode':'hardware', 'port':8780, 'path':'/hand-poses.html', 'health':'/api/state'},
    'hands-left': {'name':'左手工作台', 'mode':'hardware', 'port':8780, 'path':'/hand-poses.html?side=left', 'health':'/api/left/state'},
    'waypoints': {'name':'中间位与路线', 'mode':'hardware', 'port':8781, 'path':'/', 'health':'/health'},
    'right-waypoints': {'name':'右臂位姿采集', 'mode':'hardware', 'port':8781, 'path':'/?side=right', 'health':'/health'},
    'handeye': {'name':'手眼标定', 'mode':'hardware', 'port':8784, 'path':'/', 'health':'/health'},
    'task2-perception': {'name':'任务二感知', 'mode':'vision', 'port':8767, 'path':'/task2-perception.html', 'health':'/api/system'},
    'dataset': {'name':'相机数据采集', 'mode':'vision', 'port':8790, 'path':'/', 'health':'/health'},
    'camera-main': {'name':'Gemini 335L 原始预览', 'mode':'vision', 'port':8771, 'path':'/', 'health':'/health'},
    'camera-a': {'name':'Gemini 2 · A 原始预览', 'mode':'vision', 'port':8772, 'path':'/', 'health':'/health'},
    'camera-b': {'name':'Gemini 2 · B 原始预览', 'mode':'vision', 'port':8773, 'path':'/', 'health':'/health'},
}


class ModuleControl:
    def __init__(self, app, probe=None, command=None, wait_s=45):
        self.app = app
        self.http = build_opener(ProxyHandler({}))
        self.probe = probe or self.probe_http
        self.command = command or self.run_command
        self.wait_s = wait_s

    def spec(self, key):
        if key not in MODULES:
            raise ValueError('未知模块')
        item = {**MODULES[key], 'id':key}
        # Pages supplied by the persistent client keep their original URL.
        port = 8765 if key in ('scene','task2-perception') else item['port']
        item['url'] = f"http://127.0.0.1:{port}{item['path']}"
        return item

    def probe_http(self, key):
        item = MODULES[key]
        try:
            try:
                with self.http.open(f"http://127.0.0.1:{item['port']}{item['health']}", timeout=.8) as response:
                    data = json.load(response)
            except HTTPError as exc:
                if key != 'dataset' or exc.code != 404:
                    raise
                # Keep an older, already-running collector and its batch alive.
                with self.http.open('http://127.0.0.1:8790/api/status', timeout=4) as response:
                    data = json.load(response)
            if not isinstance(data, dict):
                raise ValueError('模块状态格式无效')
            if key == 'dataset':
                if not {'output','count','target'} <= set(data):
                    raise ValueError('采集服务状态不完整')
            elif key.startswith('camera-'):
                if not data.get('frames') or data.get('error') or data.get('last_frame_age_s',99) >= 5:
                    raise ValueError('等待相机实时画面')
            elif key == 'arms':
                if 'joints' not in data:
                    raise ValueError('等待双臂服务')
            elif key in ('hands','hands-left'):
                if data.get('side') != ('left' if key=='hands-left' else 'right'):
                    raise ValueError('等待双手服务')
            elif key not in ('scene','task2-perception') and not data.get('ok'):
                raise ValueError('等待模块服务')
            return {'available':True, 'data':data}
        except Exception as exc:
            return {'available':False, 'reason':str(exc)}

    def state(self, key):
        item = self.spec(key)
        pipeline = self.app.pipeline_state()
        with self.app.lock:
            job = dict(self.app.job) if self.app.job else None
        # Collector and camera checks are independent and run concurrently.
        if key == 'dataset':
            with ThreadPoolExecutor(max_workers=2) as pool:
                module_future = pool.submit(self.probe,key)
                camera_future = pool.submit(self.probe,'camera-main')
                module, camera = module_future.result(), camera_future.result()
        else:
            module, camera = self.probe(key), None
        needs_switch = (item['mode']=='hardware' and pipeline['running'] and pipeline.get('mode') != 'hardware')
        task3_hardware = key != 'task3' or (pipeline.get('ready') and pipeline.get('mode') == 'hardware')
        ready = module['available'] and not needs_switch and task3_hardware and (camera is None or camera['available'])
        data = module.get('data',{})
        return {**item, 'ready':ready, 'service_available':module['available'],
                'requires_switch':needs_switch, 'pipeline':pipeline, 'job':job,
                'busy':bool(job and job['status']=='running'),
                'reason':module.get('reason') if not module['available'] else camera.get('reason') if camera and not camera['available'] else
                         '任务三管理已连接；执行需要启动完整系统' if not task3_hardware else None,
                'dataset':{k:data.get(k) for k in ('output','count','target')} if key=='dataset' and module['available'] else None}

    def remember_dataset(self, data):
        # Resume only a real saved batch in our dataset root, never a path from
        # HTTP payloads. Existing custom collectors are still opened unchanged.
        output = Path(data['output']).resolve()
        if not output.is_relative_to((self.app.root/'datasets').resolve()) or not (output/'dataset.json').is_file():
            return
        path = self.app.root/'reports/dataset-current.json'
        temp = path.with_suffix('.json.tmp')
        temp.write_text(json.dumps({'output':str(output)},ensure_ascii=False)+'\n')
        temp.replace(path)

    def action(self, key, action='open'):
        item = self.spec(key)
        if action not in ('open','switch-hardware','stop','new-batch') or action in ('stop','new-batch') and key!='dataset':
            raise ValueError('不支持的模块操作')
        if action=='switch-hardware' and item['mode']!='hardware':
            raise ValueError('该模块不需要切换硬件模式')
        # Do not hold the lifecycle lock across HTTP probes.
        state = self.state(key)
        with self.app.lock:
            job = self.app.job
            if job and job['status']=='running':
                if job.get('module')==key and job['action']==action:
                    return {'job':dict(job)}
                return {'waiting':True,'job':dict(job)}
            if action=='open' and state['requires_switch']:
                return {'requires_switch':True,'module':state}
            if action=='open' and state['ready']:
                if key=='dataset':
                    self.remember_dataset(state['dataset'])
                return {'ready':True,'url':state['url']}
            self.app.job = {'id':secrets.token_hex(8), 'action':action, 'module':key,
                            'status':'running', 'phase':'正在准备模块', 'started_unix':time.time(), 'error':None}
            self.app.worker = threading.Thread(target=self.finish,args=(key,action),daemon=False)
            self.app.worker.start()
            return {'job':dict(self.app.job)}

    def phase(self, text):
        with self.app.lock:
            self.app.job['phase'] = text

    def run_command(self, args):
        env = {k:v for k,v in os.environ.items() if k not in ('PYTHONPATH','LD_LIBRARY_PATH')}
        with (self.app.root/'reports/local-module-action.log').open('w') as out:
            result = subprocess.run(args,cwd=self.app.root,env=env,stdout=out,stderr=subprocess.STDOUT)
        if result.returncode:
            raise ValueError((self.app.root/'reports/local-module-action.log').read_text()[-2500:])

    def pipeline_action(self, action):
        code = self.app.runner(action)
        if code:
            try:
                error = (self.app.root/'reports/local-system-action.log').read_text()[-2500:]
            except OSError:
                error = f'系统启动失败（退出码 {code}）'
            raise ValueError(error)

    def wait(self, key):
        until = time.monotonic()+self.wait_s
        reason = ''
        while time.monotonic()<until:
            result = self.probe(key)
            if result['available']:
                return result['data']
            reason = result.get('reason','等待服务')
            time.sleep(.2)
        raise ValueError(self.spec(key)['name']+'未就绪：'+reason+'。可在此页重试，或返回首页查看系统状态。')

    def finish(self, key, action):
        try:
            if action=='stop':
                self.phase('正在停止采集服务，保留已保存数据')
                self.command(['bash','scripts/collect_camera_dataset.sh','stop'])
                self.app.complete(0,None)
                return
            pipeline = self.app.pipeline_state()
            if action=='switch-hardware' and pipeline['running'] and pipeline.get('mode')!='hardware':
                self.phase('正在停止视觉服务，准备切换到完整系统')
                self.pipeline_action('stop')
                pipeline = self.app.pipeline_state()
            camera_already_running = key=='dataset' and self.probe('camera-main')['available']
            if not pipeline['running'] and not camera_already_running:
                hardware = MODULES[key]['mode']=='hardware'
                self.phase('正在识别设备并启动完整系统' if hardware else '正在启动相机与视觉服务')
                self.pipeline_action('start' if hardware else 'vision')
            if key=='dataset':
                self.phase('等待 Gemini 335L 实时画面')
                self.wait('camera-main')
                existing = self.probe('dataset')
                if action=='new-batch':
                    self.phase('正在切换采集批次，保留上一批数据')
                    self.command(['bash','scripts/collect_camera_dataset.sh','stop'])
                    self.command(['bash','scripts/collect_camera_dataset.sh','start'])
                elif not existing['available']:
                    self.phase('正在启动采集服务，恢复已有批次')
                    self.command(['bash','scripts/collect_camera_dataset.sh','start','--resume-current'])
                self.remember_dataset(self.wait('dataset'))
            else:
                self.phase('等待'+self.spec(key)['name']+'就绪')
                self.wait(key)
            self.app.complete(0,None)
        except Exception as exc:
            self.app.complete(-1,str(exc))
