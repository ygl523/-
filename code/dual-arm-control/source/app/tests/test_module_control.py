import copy
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
import shutil
import socket
import subprocess
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from collect_camera_dataset import Dataset, choose_output, remember_output, handler_for as dataset_handler
from module_control import ModuleControl, MODULES
from system_control import SystemControl, handler_for


class Local:
    def __init__(self, root, mode=None, dataset=False):
        self.root=root;(root/'reports').mkdir()
        self.pipeline={'running':mode is not None,'ready':mode is not None,'mode':mode}
        self.dataset=dataset;self.camera=mode is not None;self.commands=[];self.starts=[]
        self.output=root/'datasets/gemini335l/20261009-154730'
        saved=Dataset(self.output,'http://127.0.0.1:8771',50)
        saved.data['samples']=[{'index':1},{'index':2}];saved.save_manifest()
        self.app=SystemControl(root,runner=self.run)
        self.app.pipeline_state=lambda:copy.deepcopy(self.pipeline)
        self.app.modules=ModuleControl(self.app,probe=self.probe,command=self.command,wait_s=.1)

    def probe(self,key):
        if key=='dataset':return {'available':self.dataset,'data':{'output':str(self.output),'count':2,'target':50},'reason':'采集尚未启动'}
        if key.startswith('camera-'):return {'available':self.camera,'data':{'frames':10},'reason':'相机尚未启动'}
        ready=self.pipeline['running'] and (MODULES[key]['mode']=='vision' or self.pipeline['mode']=='hardware' or key in ('task1','task2'))
        return {'available':ready,'data':{'ok':True},'reason':'服务未启动'}

    def run(self,action):
        self.starts.append(action)
        if action=='stop':self.pipeline={'running':False,'ready':False};self.camera=False;self.dataset=False
        else:self.pipeline={'running':True,'ready':True,'mode':'hardware' if action=='start' else 'vision'};self.camera=True
        return 0

    def command(self,args):
        self.commands.append(args)
        self.dataset=args[2]=='start'

    def finish(self):
        if self.app.worker:self.app.worker.join(2);assert not self.app.worker.is_alive()
        return self.app.job


def test_dataset_open_from_stopped_starts_only_vision_and_resumes_batch(tmp_path):
    local=Local(tmp_path);before=(local.output/'dataset.json').read_bytes()
    result=local.app.modules.action('dataset');assert 'job' in result
    assert local.finish()['status']=='succeeded'
    assert local.starts==['vision']
    assert local.commands==[['bash','scripts/collect_camera_dataset.sh','start','--resume-current']]
    assert (local.output/'dataset.json').read_bytes()==before
    assert choose_output(tmp_path,resume=True)==local.output


def test_task3_management_online_still_starts_hardware_before_execution(tmp_path):
    local=Local(tmp_path);probe=local.app.modules.probe
    local.app.modules.probe=lambda key:{'available':True,'data':{'ok':True}} if key=='task3' else probe(key)
    state=local.app.modules.state('task3')
    assert state['service_available'] and not state['ready']
    local.app.modules.action('task3')
    assert local.finish()['status']=='succeeded' and local.starts==['start']


def test_running_collector_is_reused_without_commands_or_batch_changes(tmp_path):
    local=Local(tmp_path,'hardware',True);before=(local.output/'dataset.json').read_bytes()
    assert local.app.modules.action('dataset')['url']=='http://127.0.0.1:8790/'
    assert local.app.modules.action('dataset')['ready']
    assert local.commands==local.starts==[]
    assert (local.output/'dataset.json').read_bytes()==before


def test_standalone_camera_can_start_collector_without_restarting_camera(tmp_path):
    local=Local(tmp_path);local.camera=True
    local.app.modules.action('dataset');assert local.finish()['status']=='succeeded'
    assert local.starts==[] and len(local.commands)==1


@pytest.mark.parametrize('key',['task1','task2','task3','arms','hands','hands-left','waypoints','right-waypoints','handeye'])
def test_hardware_modules_boot_full_pipeline_without_auto_motion(tmp_path,key):
    local=Local(tmp_path);local.app.modules.action(key)
    assert local.finish()['status']=='succeeded'
    assert local.starts==['start'] and local.commands==[]


def test_existing_vision_requires_visible_switch_before_hardware(tmp_path):
    local=Local(tmp_path,'vision');result=local.app.modules.action('task1')
    assert result['requires_switch'] and local.starts==[]
    local.app.modules.action('task1','switch-hardware')
    assert local.finish()['status']=='succeeded' and local.starts==['stop','start']


def test_home_start_switches_vision_to_full_system(tmp_path):
    local=Local(tmp_path,'vision');local.app.action('start')
    assert local.finish()['status']=='succeeded' and local.starts==['stop','start']


def test_simultaneous_open_is_idempotent_and_serialized_with_system_stop(tmp_path):
    local=Local(tmp_path,'hardware');entered=threading.Event();release=threading.Event()
    command=local.command
    def delayed(args):entered.set();assert release.wait(2);command(args)
    local.app.modules.command=delayed
    first=local.app.modules.action('dataset');assert entered.wait(1)
    second=local.app.modules.action('dataset');assert second['job']['id']==first['job']['id']
    other=local.app.modules.action('scene');assert other['waiting']
    with pytest.raises(RuntimeError):local.app.action('stop')
    release.set();assert local.finish()['status']=='succeeded' and len(local.commands)==1


def test_dataset_stop_keeps_saved_files(tmp_path):
    local=Local(tmp_path,'hardware',True);before=(local.output/'dataset.json').read_bytes()
    local.app.modules.action('dataset','stop');assert local.finish()['status']=='succeeded'
    assert local.commands==[['bash','scripts/collect_camera_dataset.sh','stop']]
    assert local.pipeline['running'] and (local.output/'dataset.json').read_bytes()==before


def test_new_batch_explicitly_switches_collector_and_preserves_old_manifest(tmp_path):
    local=Local(tmp_path,'hardware',True);before=(local.output/'dataset.json').read_bytes()
    local.app.modules.action('dataset','new-batch');assert local.finish()['status']=='succeeded'
    assert local.commands==[['bash','scripts/collect_camera_dataset.sh','stop'],['bash','scripts/collect_camera_dataset.sh','start']]
    assert (local.output/'dataset.json').read_bytes()==before
    assert local.starts==[]


def test_failed_camera_start_reports_error_and_does_not_create_collector(tmp_path):
    local=Local(tmp_path)
    local.app.runner=lambda action:1
    local.app.modules.action('dataset');assert local.finish()['status']=='failed'
    assert local.commands==[] and '系统启动失败' in local.app.job['error']


def test_camera_timeout_is_actionable_without_duplicate_launch(tmp_path):
    local=Local(tmp_path,'hardware');local.camera=False
    local.app.modules.action('dataset');assert local.finish()['status']=='failed'
    assert local.starts==local.commands==[] and '未就绪' in local.app.job['error']


@pytest.mark.parametrize('key,action',[('../../bin/sh','open'),('dataset','shell'),('arms','stop'),('dataset','switch-hardware')])
def test_unlisted_commands_and_modules_never_execute(tmp_path,key,action):
    local=Local(tmp_path)
    with pytest.raises(ValueError):local.app.modules.action(key,action)
    assert local.starts==local.commands==[]


def test_batch_resume_and_fresh_allocation_preserve_prior_manifest(tmp_path):
    (tmp_path/'reports').mkdir()
    root=tmp_path/'datasets/gemini335l';older=root/'20261008-120100';current=root/'20261009-154730'
    for path in (older,current):Dataset(path,'http://127.0.0.1:8771',50)
    assert choose_output(tmp_path,resume=True)==current
    remember_output(tmp_path,older)
    assert choose_output(tmp_path,resume=True)==older
    assert choose_output(tmp_path,provided=current,resume=True)==current
    assert choose_output(tmp_path,resume=False) not in (older,current)
    assert json.loads((current/'dataset.json').read_text())['samples']==[]


def test_dataset_health_does_not_query_camera_or_save_samples(tmp_path):
    dataset=Dataset(tmp_path/'batch','http://127.0.0.1:1',50)
    dataset.fetch=lambda *args:pytest.fail('Health must not query camera')
    server=ThreadingHTTPServer(('127.0.0.1',0),dataset_handler(dataset))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        with build_opener(ProxyHandler({})).open(f'http://127.0.0.1:{server.server_port}/health') as response:
            body=json.load(response)
        assert body['module']=='dataset' and body['count']==0 and body['output']==str(dataset.output)
    finally:server.shutdown();server.server_close()


def test_real_collector_boot_resume_and_port_conflict_are_isolated(tmp_path):
    scripts=tmp_path/'scripts';scripts.mkdir()
    source=Path(__file__).resolve().parents[1]/'scripts/collect_camera_dataset.py'
    shutil.copy2(source,scripts/source.name)
    saved=Dataset(tmp_path/'datasets/gemini335l/20261009-154730','http://127.0.0.1:1',50)
    saved.data['samples']=[{'index':1},{'index':2}];saved.save_manifest();before=saved.manifest.read_bytes()
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    process=subprocess.Popen([sys.executable,str(scripts/source.name),'--port',str(port),'--resume-current','--count','3'],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    http=build_opener(ProxyHandler({}))
    try:
        body=None
        for _ in range(40):
            try:
                with http.open(f'http://127.0.0.1:{port}/health',timeout=.2) as response:body=json.load(response)
                break
            except Exception:time.sleep(.05)
        assert body and body['count']==2 and body['target']==50 and body['output']==str(saved.output)
        assert saved.manifest.read_bytes()==before
    finally:process.terminate();process.communicate(timeout=3)
    assert choose_output(tmp_path,resume=True)==saved.output
    pointer=(tmp_path/'reports/dataset-current.json').read_bytes()
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        sock.bind(('127.0.0.1',port));sock.listen()
        result=subprocess.run([sys.executable,str(scripts/source.name),'--port',str(port)],capture_output=True,timeout=2)
    assert result.returncode!=0 and saved.manifest.read_bytes()==before
    assert (tmp_path/'reports/dataset-current.json').read_bytes()==pointer
    assert len(list((tmp_path/'datasets/gemini335l').iterdir()))==1


def test_module_http_get_is_readonly_post_requires_csrf_host_origin_and_empty_body(tmp_path):
    local=Local(tmp_path,'hardware',True)
    server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(local.app,0));port=server.server_port
    server.RequestHandlerClass=handler_for(local.app,port)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    http=build_opener(ProxyHandler({}));base=f'http://127.0.0.1:{port}'
    try:
        with http.open(base+'/api/system-control/session') as r:csrf=json.load(r)['csrf']
        for path in ('/api/modules','/api/modules/dataset/state'):
            with http.open(base+path) as r:assert r.status==200
        assert local.commands==local.starts==[]
        headers={'Content-Type':'application/json','X-CCF-CSRF':csrf}
        for h,body,code in [({**headers,'Origin':'http://evil.test'},b'{}',403),({**headers,'Host':'evil.test'},b'{}',403),({**headers,'X-CCF-CSRF':'x'},b'{}',403),(headers,b'{"command":"rm"}',409)]:
            with pytest.raises(HTTPError) as exc:http.open(Request(base+'/api/modules/dataset/open',data=body,headers=h))
            assert exc.value.code==code
        with http.open(Request(base+'/api/modules/dataset/open',data=b'{}',headers=headers)) as r:
            assert json.load(r)['ready']
        assert local.commands==local.starts==[]
        with pytest.raises(HTTPError) as exc:http.open(Request(base+'/api/modules/unknown/open',data=b'{}',headers=headers))
        assert exc.value.code==404
    finally:server.shutdown();server.server_close()
