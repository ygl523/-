#!/usr/bin/env python3
"""Single-task submission entry. --check never opens a service or actuator."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT.parent
ACTIVE = {'running', 'perceiving', 'planning', 'paused', 'pausing'}


def static_check(task):
    profile = json.loads((BUNDLE/'M2_依赖环境/submission-profile.json').read_text())
    required = [f'deploy/task{task}-control.json', 'scripts/local_pipeline.py',
                'scripts/hand_control_engine.py', 'scripts/arm_control_engine.py',
                'repos/linker-sim-assets/src/linker_robot_assets/assets/workstations/p7_i1_o6_bimanual/workstation.urdf']
    for name in required:
        if not (ROOT/name).is_file():raise ValueError('Missing source: '+name)
    for path in (ROOT/'scripts').glob('*.py'):ast.parse(path.read_text(), filename=str(path))
    models = json.loads((BUNDLE/'M3_模型权重/models.json').read_text())
    for item in models:
        path = ROOT/item['path']
        if hashlib.sha256(path.read_bytes()).hexdigest() != item['sha256']:
            raise ValueError('Model hash mismatch: '+item['path'])
    cfg = json.loads((ROOT/f'deploy/task{task}-control.json').read_text())
    missing = []
    if task == 3:
        if not cfg['initial_pose']:missing.append('未采集右臂初始位')
        for name in ('press_tcp_in_flange_m','grasp_tcp_in_flange_m','printer_reference_base_m'):
            if cfg[name] is None:missing.append(name+' 未配置')
        for key,field in (('button_approach','before_hand'),('label_pickup','before_hand'),
                          ('label_pickup','after_hand'),('label_apply','after_hand')):
            ident=cfg['keypoints'][key][field]
            if not ident or cfg['hand_actions'][ident]['raw'] is None:missing.append(key+'/'+field+' 手动作未配置')
        rec=json.loads((ROOT/'deploy/continuous-teaching'/f"{profile['c_recording_id']}.json").read_text())
        if rec['revision']!=profile['c_recording_revision']:raise ValueError('C录制版本改变，请更新版本登记')
        if len(rec['hand_actions'])!=profile['c_hand_action_count'] or any(a.get('completion_condition')!='stable_hold' or
                a.get('on_timeout')!='hold_continue' for a in rec['hand_actions']):
            raise ValueError('C分支缺少稳定保持配置')
    return {'task':task, 'source_root':str(ROOT), 'models_verified':len(models),
            'b_configuration_issues':missing, 'physical_motion_requests':0,
            'submission_acceptance_confirmed':False}


class Client:
    def __init__(self):self.http=build_opener(ProxyHandler({}));self.sessions={}
    def get(self,port,path):
        with self.http.open(f'http://127.0.0.1:{port}{path}',timeout=10) as r:return json.load(r)
    def post(self,port,prefix,action,payload=None):
        # Do not retry a command: a lost response is not proof it was rejected.
        if (port,prefix) not in self.sessions:
            self.sessions[port,prefix]=self.get(port,prefix+'/session')['csrf']
        req=Request(f'http://127.0.0.1:{port}{prefix}/{action}',data=json.dumps(payload or {}).encode(),
            headers={'Content-Type':'application/json','X-CCF-CSRF':self.sessions[port,prefix]})
        try:
            with self.http.open(req,timeout=120) as r:return json.load(r)
        except HTTPError as exc:
            raise ValueError(json.loads(exc.read()).get('error',str(exc))) from exc


def assert_local_services(client):
    # All task copies use the official ports. Never send a command to another
    # checkout or the operator's currently running development workspace.
    for port,path in ((8765,'/api/system-control/state'),(8766,'/api/state'),
                      (8780,'/api/hands'),(8785,'/health'),(8786,'/health')):
        try:state=client.get(port,path)
        except (URLError,TimeoutError,OSError):continue
        pid=state.get('pid')
        try:service_root=Path(f'/proc/{pid}/cwd').resolve(strict=True) if pid else None
        except OSError:service_root=None
        if service_root!=ROOT:
            raise ValueError(f'端口 {port} 属于其他工程；请由操作员先结束该工程，再运行提交副本。')


def reference_used(plan):
    return bool(plan.get('fallbacks') or plan.get('execution_mode')=='reference_only' or
                (plan.get('grasp') or {}).get('fixed_grasp_fallback') or
                any(s.get('reference_fallback') for s in plan.get('steps',[])))


def choose_scheme(task,requested,check,preview=None):
    if task!=3:
        if requested=='C':raise ValueError('任务一、二入口提交B主流程；固定参考降级由原执行器记录。')
        return 'B',None
    missing=check['b_configuration_issues']
    if requested=='B' and missing:raise ValueError('B配置不完整：'+'；'.join(missing))
    if requested=='C':return 'C','操作员显式选择C保底'
    if missing:return 'C','B配置不完整：'+'；'.join(missing)
    if preview and reference_used(preview) and requested=='AUTO':
        return 'C','B预览感知或解算需要固定参考保底，运动前选择C录制'
    return 'B',None


def execute(args,client,check,log):
    profile=json.loads((BUNDLE/'M2_依赖环境/submission-profile.json').read_text())
    selected,reason=choose_scheme(args.task,args.scheme,check)
    if args.preview:
        log('offline_preview',selected_scheme=selected,selection_reason=reason,**check)
        return 0
    assert_local_services(client)
    subprocess.run(['bash','scripts/local_pipeline.sh','start'],cwd=ROOT,check=True)
    deadline=time.monotonic()+90
    while True:
        assert_local_services(client)
        try:
            system=client.get(8765,'/api/system-control/state')
            if system['pipeline']['ready'] and system['pipeline']['mode']=='hardware':break
        except (URLError,TimeoutError,OSError):pass
        if time.monotonic()>=deadline:raise ValueError('系统就绪等待超时，尚未启动任务')
        time.sleep(.5)
    for port,prefix in ((8785,'/api'),(8786,'/api'),(8765,'/api/task3'),(8765,'/api/teaching')):
        state=client.get(port,prefix+'/state')
        if state.get('worker_active') or state.get('recording') or state['run']['status'] in ACTIVE:
            raise ValueError('已有任务或示教占用，未启动提交入口')
    if args.task==3:
        selection=client.get(8765,'/api/teaching/state')['task3_selection']
        # Configure the requested branch before preview/start, never after motion.
        client.post(8765,'/api/task3','replay-config',{'expected_revision':selection['revision'],
            'mode':'planned' if selected=='B' else 'replay','recording_id':profile['c_recording_id'],**profile['c_options']})
        if selected=='B':
            pre=client.post(8765,'/api/task3','preview')
            if pre.get('issues'):raise ValueError('B预览不可执行：'+'；'.join(pre['issues']))
            selected,reason=choose_scheme(3,args.scheme,check,pre)
            if selected=='C':
                selection=client.get(8765,'/api/teaching/state')['task3_selection']
                client.post(8765,'/api/task3','replay-config',{'expected_revision':selection['revision'],
                    'mode':'replay','recording_id':profile['c_recording_id'],**profile['c_options']})
    port,prefix=(8785,'/api') if args.task==1 else (8786,'/api') if args.task==2 else (8765,'/api/task3')
    pre=client.post(port,prefix,'preview')
    if pre.get('issues'):raise ValueError('预览配置不完整：'+'；'.join(pre['issues']))
    log('selected',task=args.task,selected_scheme=selected,selection_reason=reason,
        reference_fallback_in_preview=reference_used(pre),preview={k:v for k,v in pre.items() if k not in ('steps','points')})
    attempted=False
    try:
        attempted=True
        accepted=client.post(port,prefix,'start');run_id=accepted['run_id']
        began=time.monotonic();last=None
        while True:
            state=client.get(port,prefix+'/state');run=state['run']
            if run.get('id')!=run_id:raise ValueError('运行ID改变，未接管另一轮任务')
            if (run['status'],run.get('step_index'),run.get('message'))!=last:
                last=(run['status'],run.get('step_index'),run.get('message'))
                log('progress',task=args.task,run_id=run_id,status=run['status'],step_index=run.get('step_index'),message=run.get('message'))
            if run['status'] in ('completed','failed','stopped'):
                plan=run.get('plan') or {}
                actual='C' if selected=='C' or reference_used(plan) else 'B'
                log('finished',task=args.task,run_id=run_id,status=run['status'],selected_scheme=selected,
                    executed_path_for_review=actual,reference_fallback=reference_used(plan),elapsed_s=time.monotonic()-began,
                    physical_result_requires_confirmation=True)
                (ROOT/'reports/submission-entry'/f'{run_id}-result.json').write_text(json.dumps(run,ensure_ascii=False,indent=2))
                return 0 if run['status']=='completed' else 1
            if time.monotonic()-began>args.timeout:raise ValueError('入口等待超时，停止并保持；此预算不代表比赛限时达标')
            time.sleep(.25)
    except BaseException:
        if attempted:
            try:client.post(port,prefix,'stop');log('stop_requested',task=args.task)
            except Exception as exc:log('stop_unconfirmed',error=str(exc))
        raise


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--task',type=int,choices=(1,2,3),required=True)
    p.add_argument('--scheme',choices=('AUTO','B','C'),default='AUTO')
    p.add_argument('--check',action='store_true',help='仅校验文件、语法、权重与配置，不连接服务')
    p.add_argument('--preview',action='store_true',help='离线预览分支选择，不启动服务或发送命令')
    p.add_argument('--timeout',type=float,default=900,help='入口等待预算秒数，非比赛时限')
    args=p.parse_args()
    if not 1<=args.timeout<=3600:p.error('timeout must be 1..3600 seconds')
    directory=ROOT/'reports/submission-entry';directory.mkdir(parents=True,exist_ok=True)
    path=directory/(time.strftime('%Y%m%d-%H%M%S')+f'-task{args.task}.jsonl')
    def log(event,**fields):
        item={'time_unix':time.time(),'event':event,**fields}
        line=json.dumps(item,ensure_ascii=False)
        print(line,flush=True)
        with path.open('a') as stream:stream.write(line+'\n')
    try:
        check=static_check(args.task)
        if args.check:log('static_check',**check);return 0
        return execute(args,Client(),check,log)
    except (Exception,KeyboardInterrupt) as exc:
        log('entry_failed',error=str(exc) or 'operator interrupt');return 1


if __name__=='__main__':sys.exit(main())
