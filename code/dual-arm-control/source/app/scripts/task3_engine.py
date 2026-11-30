"""Task-three orchestration and teaching over existing right-arm/hand services."""
import copy
import json
import os
from pathlib import Path
import threading
import time
import uuid

from cup_task_waypoints import ROOT, save, publish_task3_control_presets
from task1_engine import ACTIVE, Cancelled, hardware_ready
from task2_engine import TaskTwo, RightServices
from task2_planning import NAMES, RightArmKinematics, ReferenceSolveError, observation
from task3_planning import (KEYS, LEGS, defaults, validate, endpoints, issues,
                            compile_steps, measured_observations, reference_plan, solve_plan)
from hand_control_limits import POSITION_FEEDBACK_MAX_AGE_S


class TaskThree(TaskTwo):
    def __init__(self, services=None, config_path=None, journal=True):
        self.config_path=Path(config_path or ROOT/'deploy/task3-control.json')
        self.root=self.config_path.parent.parent
        self.services=services or RightServices()
        self.config=validate(json.loads(self.config_path.read_text()) if self.config_path.exists() else defaults())
        if self.config_path.resolve() == (ROOT/'deploy/task3-control.json').resolve():
            publish_task3_control_presets(self.config)
        self.kinematics=RightArmKinematics()
        self.lock=threading.RLock();self.actions=threading.RLock()
        self.changed=threading.Condition(self.lock)
        self.worker=None;self.pause_generation=0;self.journal=journal
        self.run={'status':'idle','message':'等待任务三配置','step_index':-1,'completed':[],'events':[]}
        self.teaching=None

    def replay_selected(self):
        return bool(self.teaching and self.teaching.selection['mode']=='replay')

    def configure_replay(self,payload):
        if self.teaching is None:raise ValueError('连续示教服务未接入')
        return self.teaching.configure_task3(payload)

    def idle_edit(self):
        super().idle_edit()
        if self.teaching and (self.teaching.busy() or self.teaching.recording):
            raise ValueError('请先结束连续录制或回放')

    def event(self, message, **extra):
        with self.lock:
            entry={'at':time.time(),'message':message,**extra}
            self.run['message']=message;self.run['events']=(self.run['events']+[entry])[-100:]
            if self.journal:
                try:
                    directory=self.root/'reports';directory.mkdir(parents=True,exist_ok=True)
                    with (directory/'task3-control.jsonl').open('a') as stream:
                        stream.write(json.dumps({'run_id':self.run.get('id'),**entry},ensure_ascii=False)+'\n')
                    save(directory/'task3-last-run.json',self.run)
                except OSError as exc:self.run['audit_error']=str(exc)

    def configure(self, updates):
        with self.actions,self.lock:
            self.idle_edit()
            if not isinstance(updates,dict) or set(updates)-set(self.config):raise ValueError('未知任务三配置字段')
            if updates.get('revision') != self.config['revision']:raise ValueError('配置已更新，请读取最新配置后重试')
            c=validate({**self.config,**updates})
            c['revision']+=1
            if self.journal:
                save(self.root/'reports/task3-pose-backups'/f'{time.time_ns()}-{uuid.uuid4().hex[:8]}.json',self.config)
            save(self.config_path,c);self.config=c
            if self.config_path.resolve() == (ROOT/'deploy/task3-control.json').resolve():
                publish_task3_control_presets(c)
            return copy.deepcopy(c)

    def check_revision(self,payload):
        if type(payload.get('expected_revision')) is not int or payload['expected_revision'] != self.config['revision']:
            raise ValueError('配置已更新，请读取最新配置后重试')

    def capture(self,payload):
        with self.actions,self.lock:
            self.idle_edit();self.check_revision(payload)
            kind,ident=payload.get('kind'),payload.get('id');c=copy.deepcopy(self.config)
            if kind=='hand':
                if ident not in c['hand_actions']:raise ValueError('未知右手动作')
                hand=self.services.capture_state('hand');sample=hand.get('sample') or {}
                if (hand.get('side')!='right' or hand.get('mode')!='hardware' or not hand.get('ready') or
                        hand.get('busy') or hand.get('direct_halt_required') or
                        not 0 <= time.time()-sample.get('sample_unix',0) <= POSITION_FEEDBACK_MAX_AGE_S or
                        any(sample.get('fault_raw',[1]))):raise ValueError('等待右手静止、新鲜且无故障反馈')
                c['hand_actions'][ident]['raw']=copy.deepcopy(sample.get('position_raw'))
            elif kind in ('initial','keypoint','via'):
                if kind=='keypoint' and ident not in KEYS:raise ValueError('未知任务三关键位')
                name=payload.get('name') or ('初始位' if kind=='initial' else KEYS[ident] if kind=='keypoint' else '中间位')
                pose='capture_'+uuid.uuid4().hex[:12]
                c['poses'][pose]={'name':name,'targets':self.read_arm_targets()}
                if kind=='initial':c['initial_pose']=pose
                elif kind=='keypoint':c['keypoints'][ident]['reference_pose']=pose
            else:raise ValueError('采集类型无效')
            return self.configure(c)

    def reteach_pose(self,payload):
        with self.actions,self.lock:
            self.idle_edit();self.check_revision(payload)
            ident=payload.get('pose_id')
            if not isinstance(ident,str) or ident not in self.config['poses']:raise ValueError('请选择现有位姿')
            if payload.get('expected_targets') != self.config['poses'][ident]['targets']:raise ValueError('位姿已更新，请刷新后重试')
            c=copy.deepcopy(self.config);c['poses'][ident]['targets']=self.read_arm_targets()
            return self.configure(c)

    def insert_pose(self,payload):
        with self.actions,self.lock:
            self.idle_edit();self.check_revision(payload)
            leg,index,name=payload.get('leg'),payload.get('index'),payload.get('name')
            if (not isinstance(leg,str) or leg not in LEGS or type(index) is not int or
                    not 0 <= index <= len(self.config['routes'][leg]) or
                    not isinstance(name,str) or not 0 < len(name.strip()) <= 80):raise ValueError('请选择路线、插入位置并填写名称')
            if payload.get('expected_route') != self.config['routes'][leg] or payload.get('expected_endpoints') != endpoints(self.config,leg):
                raise ValueError('路线已修改，请先保存或刷新后再插入')
            c=copy.deepcopy(self.config);ident='capture_'+uuid.uuid4().hex[:12]
            c['poses'][ident]={'name':name.strip(),'targets':self.read_arm_targets()}
            c['routes'][leg].insert(index,{'pose_id':ident,'before_hand':None,'after_hand':None,'wait_s':0})
            return self.configure(c)

    def delete_poses(self,payload):
        with self.actions,self.lock:
            self.idle_edit();self.check_revision(payload)
            ids=payload.get('pose_ids')
            if (not isinstance(ids,list) or not 1 <= len(ids) <= 100 or
                    any(not isinstance(i,str) or i not in self.config['poses'] for i in ids)):raise ValueError('请选择位姿库中的位姿')
            c=copy.deepcopy(self.config)
            for ident in ids:c['poses'].pop(ident,None)
            if c['initial_pose'] in ids:c['initial_pose']=None
            for p in c['keypoints'].values():
                if p['reference_pose'] in ids:p['reference_pose']=None
            for rows in c['routes'].values():
                for row in rows:
                    if row['pose_id'] in ids:row['pose_id']=None
            return self.configure(c)

    def import_poses(self,payload):
        with self.actions,self.lock:
            self.idle_edit();self.check_revision(payload)
            plan=json.loads((self.root/'deploy/right-cup-task-waypoints.json').read_text())
            if plan.get('side')!='right' or plan.get('coordinate_frame')!='motor_rad':raise ValueError('只能导入右臂电机弧度位姿')
            c=copy.deepcopy(self.config)
            for ident,p in plan['poses'].items():c['poses']['right_'+ident]={'name':p['name'],'targets':copy.deepcopy(p['targets'])}
            return self.configure(c)

    def perception(self):
        def read(name):
            try:
                value=json.loads((self.root/'web'/name).read_text())
                return value if isinstance(value,dict) else {}
            except (OSError,ValueError):return {}
        return {'printer':read('task3-perception-state.json'),'cup':read('task2-perception-state.json')}

    def observations(self):
        p=self.perception()
        return measured_observations(p['printer'],p['cup'])

    def capture_printer_reference(self,payload):
        with self.actions,self.lock:
            self.idle_edit();self.check_revision(payload)
            p=self.perception()['printer']
            measured=observation(p,p.get('observations') or {},'printer')
            c=copy.deepcopy(self.config);c['printer_reference_base_m']=measured['position_base_m']
            return self.configure(c)

    def readiness(self,c):return issues(c,self.kinematics)

    def state(self):
        if self.replay_selected():
            reasons=[];plan=None
            try:plan=self.teaching.task3_preview()
            except (ValueError,OSError) as exc:reasons.append(str(exc))
            readiness,arm,hands=self.teaching.readiness(plan)
            reasons+=readiness['reasons']
            if self.teaching.recording:reasons.append('连续示范正在录制')
            run=self.teaching.public_run()
            steps=(run.get('plan') or plan or {}).get('steps',[])
            steps=[{k:v for k,v in s.items() if k!='points'} for s in steps]
            return {'pid':os.getpid(),'config':copy.deepcopy(self.config),'run':run,
                    'worker_active':self.teaching.busy(),'steps':steps,'arm':arm,'hand':hands.get('right'),
                    'readiness':{'ready':not reasons,'reasons':reasons},'perception':self.perception(),
                    'reference_fallback_enabled':False,'keypoint_names':KEYS,'route_names':LEGS,
                    'replay_selection':copy.deepcopy(self.teaching.selection),'replay_library':self.teaching.library()}
        with self.lock:
            c=copy.deepcopy(self.config);run=copy.deepcopy(self.run)
        reasons=self.readiness(c)
        result={'pid':os.getpid(),'config':c,'run':run,'worker_active':bool(self.worker and self.worker.is_alive()),
                'reference_fallback_enabled':True,'keypoint_names':KEYS,'route_names':LEGS,
                'steps':run.get('plan',{}).get('steps',[]) if run.get('plan') else compile_steps(c),
                'perception':self.perception()}
        try:
            arm,hand=self.services.state();result.update(arm=arm,hand=hand)
            hardware_ready(arm,hand,unclaimed=run['status'] not in ACTIVE)
        except Exception as exc:reasons.append(str(exc).replace('左手','右手'))
        result['readiness']={'ready':not reasons,'reasons':reasons}
        if self.teaching:
            if self.teaching.busy() or self.teaching.recording:
                reasons.append('连续录制或回放占用中')
                result['readiness']['ready']=False
            result.update(replay_selection=copy.deepcopy(self.teaching.selection),replay_library=self.teaching.library())
        return result

    def make_plan(self,c,observed=None,reason=None):
        if reason:plan=reference_plan(c,reason,self.kinematics)
        else:
            try:plan=solve_plan(c,observed,self.kinematics)
            except ReferenceSolveError as exc:plan=reference_plan(c,str(exc),self.kinematics)
        if plan['fallbacks']:
            for step in plan['steps']:
                if step.get('keypoint'):step['reference_fallback']=True
        plan['scheme_intent']='B';return plan

    def preview(self):
        if self.replay_selected():
            plan=self.teaching.task3_preview()
            plan.update(issues=[],solutions={},fallbacks=[],preview_only=True)
            plan['steps']=[{k:v for k,v in s.items() if k!='points'} for s in plan['steps']]
            return plan
        with self.lock:c=copy.deepcopy(self.config)
        reasons=self.readiness(c)
        if reasons:return {'steps':compile_steps(c),'issues':reasons,'solutions':{},'fallbacks':[],'preview_only':True}
        try:observed,reason=self.observations(),None
        except (ValueError,OSError) as exc:observed,reason=None,str(exc)
        try:
            plan=self.make_plan(c,observed,reason);plan.update(issues=[],preview_only=True)
            return plan
        except ReferenceSolveError as exc:
            return {'steps':compile_steps(c),'issues':[str(exc)],'solutions':{},'fallbacks':[],'preview_only':True}

    def start(self):
        if self.replay_selected():return self.teaching.task3_start()
        with self.actions,self.lock:
            self.idle_edit();c=copy.deepcopy(self.config)
            if self.services.credentials:raise ValueError('上次保持未确认，请先停止确认')
            reasons=self.readiness(c)
            if reasons:raise ValueError('暂不可启动：'+'；'.join(reasons))
            hardware_ready(*self.services.state(),unclaimed=True)
            self.run={'id':uuid.uuid4().hex,'status':'perceiving','message':'感知或选择参考状态保底',
                      'step_index':-1,'completed':[],'events':[],'started_at':time.time(),
                      'plan':{'steps':compile_steps(c),'config':c,'solutions':{},'fallbacks':[],'scheme_intent':'B'}}
            self.worker=threading.Thread(target=self.execute,args=(c,),daemon=True);self.worker.start()
            return {'accepted':True,'run_id':self.run['id']}

    def pause(self):
        if self.replay_selected():
            return self.teaching.pause()
        with self.actions,self.lock:
            steps=self.run.get('plan',{}).get('steps',[]);index=self.run.get('step_index',-1)
            if self.run['status'] in ACTIVE and 0 <= index < len(steps) and steps[index].get('stage')=='press':
                result=self.stop();self.event('按压阶段已停止并保持；为避免重复出码，本轮不能继续，请核查后重新开始')
                return result
            return super().pause()

    def resume(self):
        if self.replay_selected():return self.teaching.resume()
        return super().resume()

    def stop(self):
        if self.replay_selected():return self.teaching.stop()
        return super().stop()

    def execute(self,c):
        observed=None;reason=None
        try:
            steps=compile_steps(c)
            for index,original in enumerate(steps):
                def enter():
                    self.run['step_index']=index
                    self.run['status']={'sense':'perceiving','solve':'planning'}.get(original['kind'],'running')
                    self.event(original['name'])
                self.active_update(enter)
                if original['kind']=='sense':
                    remaining=c['perception_timeout_s']
                    while True:
                        self.gate();began=time.monotonic()
                        try:observed,reason=self.observations(),None
                        except (ValueError,OSError) as exc:reason=str(exc)
                        remaining-=time.monotonic()-began;self.gate()
                        if reason is None or remaining <= 0:break
                        interval=min(.08,remaining);self.delay(interval);remaining-=interval
                elif original['kind']=='solve':
                    # Recheck freshness after a pause before solving.
                    if observed and any(not 0 <= time.time()-o['observed_at_unix'] < 2.5 for o in observed.values()):
                        try:observed,reason=self.observations(),None
                        except (ValueError,OSError) as exc:observed,reason=None,str(exc)
                    plan=self.make_plan(c,observed,reason)
                    def accept_plan():
                        self.run['plan'].update(plan)
                        if plan['fallbacks']:self.event('参考状态固定流程保底：'+plan['fallbacks'][0]['reason'],fallback_reason=plan['fallbacks'][0]['reason'])
                    self.active_update(accept_plan)
                elif original['kind']=='wait':self.delay(original['seconds'])
                else:
                    step=copy.deepcopy(original)
                    if step.get('keypoint'):
                        solved=self.run['plan']['solutions'][step['keypoint']];step['targets']=solved['targets']
                        if solved.get('grasp_guard'):step.update(pose_id='grasp',grasp_guard=solved['grasp_guard'])
                    self.execute_step(step,c)
                with self.lock:self.run['completed'].append(original['id'])
            def complete():
                self.services.hold();self.run.update(status='completed',finished_at=time.time())
                self.event('任务三固定顺序执行完成，右臂已返回初始位；出码、取标与贴合质量需现场确认')
            self.active_update(complete)
        except Cancelled:pass
        except Exception as exc:
            with self.actions,self.lock:
                self.run['status']='failed'
                try:self.services.hold()
                except Exception as hold_error:self.run['hold_error']=str(hold_error)
                self.event(str(exc));self.changed.notify_all()

    def active_update(self, work):
        # A pause can arrive after gate(); never wait while owning actions,
        # because pause/resume/stop require that lock themselves.
        while True:
            self.gate()
            with self.actions,self.lock:
                if self.run['status']=='paused':continue
                if self.run['status'] not in ACTIVE:raise Cancelled()
                work();return
