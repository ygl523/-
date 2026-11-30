"""Read-only time-series teaching, reversible editing and explicit replay jobs."""
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import threading
import time
import uuid
from urllib.request import Request

from arm_safety import return_targets
from arm_coordinates import motor_limits
from arm_speed_limits import motion_settings, speed_limits
from feedback_clock import sample_age, sample_stamp, hand_age, hand_stamp
from cup_task_waypoints import ROOT, save
from hand_control_limits import POSITION_FEEDBACK_MAX_AGE_S
from task1_engine import LocalServices
from teaching_manual import TeachingManual
from teaching_steps import StepModules
from teaching_trajectory import NAMES, MAX_FRAMES, ReplayCurve, number, reconstruct_points, FEEDBACK_ACCELERATION_FRACTION


class ReplayCancelled(Exception):
    pass


class TeachingServices(LocalServices):
    def claim_resource(self, key):
        if key not in self.credentials:
            port = 8766 if key == 'arm' else 8780
            prefix = '/api/left/' if key == 'left' else '/api/'
            self.credentials[key] = self.request(port, prefix+'claim', {})

    def arm(self):
        return self.request(8766, '/api/state')

    def hand(self, side):
        return self.request(8780, '/api/'+('left/' if side == 'left' else '')+'state')

    def claim_resources(self, sides):
        for key,port,path in [('arm',8766,'/api/claim')]+[(s,8780,'/api/'+('left/' if s=='left' else '')+'claim') for s in sorted(sides)]:
            if key not in self.credentials:
                self.credentials[key] = self.request(port,path,{})

    def send(self, key, payload):
        credential = self.credentials[key]
        credential['sequence'] += 1
        path = '/api/command' if key == 'arm' else '/api/'+('left/' if key == 'left' else '')+'move'
        packet={**payload, **credential}
        if payload.get('action')=='replay_trajectory':
            # Loading/validating a long immutable trajectory can exceed the
            # short normal status timeout. Stop still uses a separate request.
            req=Request('http://127.0.0.1:8766'+path,data=json.dumps(packet).encode(),
                headers={'Content-Type':'application/json','X-CCF-CSRF':self.sessions[8766]})
            with self.http.open(req,timeout=30) as response:return json.load(response)
        return self.request(8766 if key == 'arm' else 8780, path, packet)

    def hold(self):
        errors = []
        for key in list(self.credentials):
            try:
                if key == 'arm':
                    self.request(8766,'/api/command',{'action':'stop'})
                else:
                    prefix='/api/'+('left/' if key=='left' else '')
                    self.request(8780,prefix+'stop',{})
                    until=time.monotonic()+2
                    while True:
                        state=self.hand(key)
                        if not state.get('busy') and not state.get('direct_halt_required'):break
                        if time.monotonic() >= until:raise ValueError('手部保持未确认')
                        time.sleep(.05)
                self.credentials.pop(key)
            except Exception as exc:
                errors.append(key+': '+str(exc))
        if errors:raise ValueError('保持指令未确认：'+'；'.join(errors))


def arm_ready(arm, unclaimed=False, enabled=False, recording=False):
    if arm.get('error'):raise ValueError('机械臂执行器中止：'+str(arm['error']))
    if arm.get('simulated') or arm.get('closed'):
        raise ValueError('需要无故障的实机双臂反馈')
    joints=arm.get('joints') or {}
    if set(joints) != set(NAMES):raise ValueError('等待完整14轴反馈')
    now=time.time()
    for n in NAMES:
        sample=joints[n]
        number(sample.get('position'),-100,100,n+'角度')
        if not sample.get('fresh') or not 0 <= sample_age(sample, wall=now) <= .5 or sample.get('fault'):
            raise ValueError(n+'位置反馈过期或故障，录制/回放已阻断')
    if not recording and not arm.get('continuous_feedback_replay_available'):
        raise ValueError('机械臂服务需要重载新版反馈同步回放执行器')
    if not recording and arm.get('control_version') != 'task-control-v9-enable-interlock':
        raise ValueError('旧版机械臂服务尚未载入回零保护，请完成现场停机后重新启动')
    if enabled and not arm.get('all_enabled'):raise ValueError('双臂使能反馈丢失')
    if unclaimed and (arm.get('moving') or arm.get('lease_active')):
        raise ValueError('双臂正在运动或被工作台/其他任务占用，请先释放控制权')
    return joints


def hand_ready(hand, unclaimed=False, confirming_hold=False):
    sample=hand.get('sample') or {}
    if (hand.get('mode') != 'hardware' or (not confirming_hold and (not hand.get('ready') or hand.get('direct_halt_required'))) or
            not 0 <= hand_age(sample) <= POSITION_FEEDBACK_MAX_AGE_S or
            not 0 <= hand_age(sample, 'health_sample') <= .5 or
            any(sample.get('fault_raw',[1]))):
        result=hand.get('last_result') or {}
        reason=result.get('reason') if result.get('status') in ('stopped','failed') else None
        raise ValueError('等待手部新鲜、无故障反馈'+('；执行器：'+str(reason) if reason else ''))
    if unclaimed and (hand.get('busy') or hand.get('lease_active')):raise ValueError('手部控制权仍被占用')


class ContinuousTeaching(StepModules):
    def __init__(self, root=ROOT, services=None, other_busy=lambda:False):
        self.root=Path(root)
        self.directory=self.root/'deploy/continuous-teaching'
        self.directory.mkdir(parents=True,exist_ok=True)
        self.services=services or TeachingServices()
        self.other_busy=other_busy
        self.manual=TeachingManual(TeachingServices, arm_ready, hand_ready)
        self.lock=threading.RLock()
        self.actions=threading.RLock()
        self.worker=None
        self.recorder=None
        self.record_stop=threading.Event()
        self.recording=None
        self._brief_cache={}
        self.step_drafts={}
        self.run={'status':'idle','message':'等待选择示范','step_index':-1,'completed':[],'events':[]}
        path=self.directory/'task3-selection.json'
        self.selection=json.loads(path.read_text()) if path.exists() else {
            'revision':0,'mode':'planned','recording_id':None,'repeat_count':1,
            'rate':1.,'speed_percent':10,'acceleration_percent':10}
        # A service restart never resumes motion. Recover raw samples read-only.
        for p in self.directory.glob('[a-f0-9]'*32+'.json'):
            c=json.loads(p.read_text())
            if c.get('status')=='recording':
                frames=[]
                raw=self.directory/(c['id']+'.raw.jsonl')
                if raw.exists():
                    for line in raw.read_text().splitlines():
                        try:frames.append(json.loads(line))
                        except ValueError:break  # retain every complete flushed frame
                c.update(frames=frames,status='interrupted',recording_error='服务中断；已恢复完整落盘帧')
                save(p,c)

    def busy(self):
        return bool(self.run['status'] in ('running','pausing','paused') or self.worker and self.worker.is_alive())

    def idle(self):
        if self.recording or self.busy() or self.other_busy() or self.manual.active():raise ValueError('请先结束录制、调节或任务，再修改示范')

    def manual_command(self,p):
        with self.actions,self.lock:
            if self.recording or self.busy() or self.other_busy():raise ValueError('请先停止演示或录制，再手动调节')
            if p.get('gesture_id'):
                presets=self.selected_gestures({'gestures':{p.get('side'):p['gesture_id']}})
                p={**p,'raw':presets[p['side']]['raw']}
            result=self.manual.start(p)
            self.step_drafts.clear()
            return result

    def manual_preview(self, p):
        with self.actions, self.lock:
            self.idle()
            return self.manual.preview(p)

    def spatial_preview(self, p):
        with self.actions, self.lock:
            self.idle()
            c = self.get(p.get('id'))
            if c['revision'] != p.get('expected_revision'):
                raise ValueError('序列已更新，请刷新后重新预览')
            if c.get('capture_mode') != 'steps':
                raise ValueError('空间步骤预览用于单步示教序列；连续录制请使用高级编排')
            return self.preview(p, single='frame_id' in p)

    def manual_stop(self,p=None):
        with self.actions:
            self.manual.stop()
            return {'ok':True}

    def path(self, ident):
        if not isinstance(ident,str) or not re.fullmatch('[a-f0-9]{32}',ident):raise ValueError('示范编号无效')
        return self.directory/(ident+'.json')

    def get(self, ident):
        with self.lock:
            if self.recording and self.recording['id']==ident:return copy.deepcopy(self.recording)
            path=self.path(ident)
            if not path.exists():raise ValueError('示范不存在')
            return json.loads(path.read_text())

    @staticmethod
    def brief(c):
        frames=c['frames']
        span=frames[-1]['t']-frames[0]['t'] if len(frames)>1 else 0
        return {k:c.get(k) for k in ('id','name','revision','status','sample_hz','created_at','recording_error')} | {
            'frame_count':len(frames),'duration_s':frames[-1]['t'] if frames else 0,
            'effective_sample_hz':(len(frames)-1)/span if span else 0,
            'hand_action_count':len(c['hand_actions']),'bridge_count':len(c.get('bridges',[]))}

    def library(self):
        with self.lock:
            out=[]
            for p in self.directory.glob('[a-f0-9]'*32+'.json'):
                stamp=p.stat().st_mtime_ns
                cached=self._brief_cache.get(p.name)
                if cached is None or cached[0]!=stamp:
                    c=json.loads(p.read_text())
                    cached=(stamp,self.brief(c),c['hand_actions'])
                    self._brief_cache[p.name]=cached
                out.append(cached[1])
            if self.recording:out=[x for x in out if x['id']!=self.recording['id']]+[self.brief(self.recording)]
            return sorted(out,key=lambda x:x['created_at'],reverse=True)

    def state(self):
        with self.lock:
            return {'pid':os.getpid(),'teaching_version':'continuous-v15-spatial-preview','manual_preview_available':True,'return_preview_available':True,
                    'paused_return_available':self.run['status']=='paused' and not (self.worker and self.worker.is_alive()) and not self.recording and not self.manual.active() and not self.other_busy(),
                    'recording':self.brief(self.recording) if self.recording else None,
                    'run':self.public_run(),'worker_active':self.busy(),
                    'manual':self.manual.state(), 'manual_active':self.manual.active(),
                    'library':self.library(),'completed_tasks':self.completed_task_records(),'task3_selection':copy.deepcopy(self.selection),
                    'joint_names':list(NAMES),'sample_hz':50}

    def live_feedback(self):
        """Read-only telemetry, including disabled joints; never claim or enable."""
        result={'sampled_at':time.time(),'arms':None,'hands':{},'errors':{},'capture_ready':True}
        try:
            arm=self.services.arm()
            result['arms']={k:arm.get(k) for k in ('all_enabled','moving','error','lease_active','individual_joint_control','single_arm_enable_control','safety_latched','enable_settling','safety_revision')}
            profile=arm.get('safety_settings') or {}
            result['arms']['return_pose_available']={k:profile.get('schema_version') in (3,4) and profile.get('return_poses',{}).get(k) is not None for k in ('zero','safe')}
            result['arms']['single_arm_enable_control']=bool(arm.get('single_arm_enable_control') or arm.get('individual_joint_control'))
            result['arms']['joints']={n:{k:v.get(k) for k in
                ('position','velocity','torque','enabled','fresh','fault','temperature','limits','hardware_limits','soft_limit_exceeded','enabled_timestamp_unix','position_timestamp_unix','timestamp_unix')}
                for n,v in (arm.get('joints') or {}).items()}
            arm_ready(arm,recording=True)
            if arm.get('moving'):raise ValueError('双臂正在运动，请停稳后读取')
        except Exception as exc:result['errors']['arms']=str(exc)
        for side in ('left','right'):
            try:
                hand=self.services.hand(side)
                result['hands'][side]={k:hand.get(k) for k in ('ready','busy','lease_active','direct_halt_required','sample')}
                hand_ready(hand)
                raw=(hand.get('sample') or {}).get('position_raw')
                if not isinstance(raw,list) or len(raw)!=6 or any(type(v) is not int or not 0<=v<=255 for v in raw):
                    raise ValueError('缺少完整六通道位置反馈')
                if hand.get('busy'):raise ValueError('手部动作中，请停稳后读取')
            except Exception as exc:result['errors'][side]=str(exc)
        result['capture_ready']=not result['errors']
        result['sampled_at']=time.time()
        return result

    def configure_motion(self,p):
        with self.actions,self.lock:
            self.idle();c=self.get(p.get('id'))
            if c.get('capture_mode')!='steps' or p.get('expected_revision')!=c['revision']:raise ValueError('请选择单步模块并刷新版本')
            speed=number(p.get('speed_percent'),1,100,'整体速度上限')
            accel=number(p.get('acceleration_percent'),1,100,'加速度上限')
            smooth=number(p.get('smooth_transition_s'),.2,10,'柔和启停时间')
            overrides=p.get('step_speeds',{})
            if not isinstance(overrides,dict):raise ValueError('逐步速度格式无效')
            ids={str(f['id']) for f in c['frames']}
            if set(overrides)-ids:raise ValueError('速度设置包含不存在的步骤')
            clean={k:number(v,1,100,'步骤速度') for k,v in overrides.items()}
            parallel=p.get('parallel_hands',c.get('motion_settings',{}).get('parallel_hands',False))
            if type(parallel) is not bool:raise ValueError('双手同时执行设置无效')
            auto=p.get('auto_return_safe',c.get('motion_settings',{}).get('auto_return_safe',False))
            repeats=p.get('repeat_count',c.get('motion_settings',{}).get('repeat_count',1))
            if type(auto) is not bool:raise ValueError('自动回安全位设置无效')
            if type(repeats) is not int or not 1<=repeats<=100:raise ValueError('循环次数应为1–100整数')
            save(self.directory/(c['id']+'.before-motion.json'),c)
            c['motion_settings']={'speed_percent':speed,'acceleration_percent':accel,
                                  'smooth_transition_s':smooth,'step_speeds':clean,'parallel_hands':parallel,
                                  'auto_return_safe':auto,'repeat_count':repeats}
            c['revision']+=1;save(self.path(c['id']),c)
            return self.get(c['id'])

    @staticmethod
    def point_motion(step,options,arm):
        speed=step.get('speed_percent',options['speed_percent'])
        accel=step.get('acceleration_percent',options['acceleration_percent'])
        packet={'action':'move_task','targets':step['targets'],'speed_percent':speed,'acceleration_percent':accel}
        minimum=step.get('smooth_transition_s')
        if minimum is not None:
            delta=max(abs(v-arm['joints'][n]['position']) for n,v in step['targets'].items())
            if delta>1e-8:
                # The controller uses a resting quintic profile: peaks are
                # 1.875*d/T and (10/sqrt(3))*d/T^2. Explicit caps also bound
                # short legs without changing gains, watchdogs or CAN timing.
                limits=speed_limits()
                packet['speed']=min(min(limits[n]['speed_rad_s']*speed/100 for n in step['targets']),1.875*delta/minimum)
                packet['acce']=min(min(limits[n]['acceleration_rad_s2']*accel/100 for n in step['targets']),5.78*delta/minimum**2)
        return packet

    def gesture_library(self):
        path=self.directory/'hand-gestures.json'
        presets=json.loads(path.read_text()) if path.exists() else []
        known={g['id'] for g in presets}
        config=self.root/'deploy/task1-control.json'
        if config.exists():
            c=json.loads(config.read_text())
            for key,label in [('prepare_raw','任务一 · 准备张开'),('grasp_raw','任务一 · 抓杯'),('release_raw','任务一 · 松手')]:
                ident='task1_'+key
                raw=c.get(key)
                if ident not in known and isinstance(raw,list) and len(raw)==6 and all(type(v)is int and 0<=v<=255 for v in raw):
                    presets.append({'id':ident,'name':label,'side':'left','raw':raw})
        return {'presets':presets}

    def save_gesture(self,p):
        with self.actions,self.lock:
            self.idle()
            name=p.get('name');raw=p.get('raw')
            if not isinstance(name,str) or not 0<len(name.strip())<=80:raise ValueError('请填写手势名称')
            if not isinstance(raw,list) or len(raw)!=6 or any(type(v)is not int or not 0<=v<=255 for v in raw):raise ValueError('手势必须是六个0–255整数')
            if p.get('side') not in ('left','right'):raise ValueError('请选择左右手')
            presets=self.gesture_library()['presets']
            if len(presets)>=500:raise ValueError('手势库已满')
            item={'id':uuid.uuid4().hex,'name':name.strip(),'side':p['side'],'raw':raw}
            presets.append(item);save(self.directory/'hand-gestures.json',presets)
            return item

    def selected_gestures(self,p):
        selection=p.get('gestures') or {};out={}
        presets={g['id']:g for g in self.gesture_library()['presets']}
        for side,ident in selection.items():
            if side not in ('left','right') or ident not in presets or presets[ident]['side']!=side:raise ValueError('所选手势不存在或左右手不匹配')
            out[side]=copy.deepcopy(presets[ident])
        return out

    def set_step_gestures(self,p):
        with self.actions,self.lock:
            c=self._editable_steps(p)
            frame=next((f for f in c['frames'] if type(p.get('frame_id')) is int and f['id']==p['frame_id']),None)
            if frame is None:raise ValueError('步骤不存在')
            selected=self.selected_gestures(p)
            modes=p.get('completion_modes',{})
            if not isinstance(modes,dict) or any(s not in ('left','right') or m not in ('target_reached','stable_hold') for s,m in modes.items()):
                raise ValueError('手部完成方式无效')
            if not selected and not modes and not any(k in p for k in ('delay_s','joint_positions','hand_raw','step_name','speed_percent')):
                raise ValueError('请选择要修改的步骤设置')
            delay=number(p['delay_s'],0,120,'本步完成后延时') if 'delay_s' in p else None
            positions=p.get('joint_positions',{})
            if not isinstance(positions,dict) or set(positions)-set(NAMES):raise ValueError('关节目标格式无效')
            limits=motor_limits()
            positions={n:number(v,*limits[n],n+'目标角度') for n,v in positions.items()}
            raw=p.get('hand_raw',{})
            if (not isinstance(raw,dict) or set(raw)-{'left','right'} or set(raw)&set(selected) or
                any(not isinstance(v,list) or len(v)!=6 or any(type(x)is not int or not 0<=x<=255 for x in v) for v in raw.values())):
                raise ValueError('双手目标须为六个0–255整数，且不能同时选择同侧预设')
            label=self._label(p['step_name']) if 'step_name' in p else None
            speed=number(p['speed_percent'],1,100,'步骤速度') if p.get('speed_percent') is not None else None
            original=copy.deepcopy(c)
            for side in selected.keys()|modes.keys()|raw.keys():
                matches=[a for a in c['hand_actions'] if a['frame_id']==p['frame_id'] and a['side']==side]
                if len(matches)!=1:raise ValueError('步骤手动作不唯一，请在高级编排中处理')
                action=matches[0]
                if side in selected:
                    g=selected[side];action.update(raw=g['raw'],name=g['name'],gesture_id=g['id'],target_source='preset')
                    action.pop('measured_sample',None)
                if side in modes and modes[side]!=action.get('completion_condition','target_reached'):
                    action.update(self.hand_completion({'completion_condition':modes[side],'stable_s':.5,'on_timeout':'fail'}))
                if side in raw:
                    action.update(raw=raw[side],target_source='edited')
                    action.pop('gesture_id',None);action.pop('measured_sample',None)
            for n,v in positions.items():frame['joints'][n]['position']=v
            if positions:frame['target_source']='edited'
            if label is not None:frame['name']=label
            if 'speed_percent' in p:
                motion=c.setdefault('motion_settings',{'speed_percent':10,'acceleration_percent':3,'smooth_transition_s':.8,'step_speeds':{}})
                overrides=motion.setdefault('step_speeds',{})
                if speed is None:overrides.pop(str(frame['id']),None)
                else:overrides[str(frame['id'])]=speed
            if delay is not None:frame['delay_s']=delay
            save(self.directory/(c['id']+'.before-gesture.json'),original)
            c['revision']+=1;save(self.path(c['id']),c)
            return self.get(c['id'])

    def _step_feedback(self, selected=None):
        selected=selected or {}
        arm=self.services.arm();joints=arm_ready(arm,recording=True)
        if arm.get('moving'):raise ValueError('请等待双臂停稳后保存')
        hands={side:({'sample':{'position_raw':list(selected[side]['raw'])},'preset':selected[side]} if side in selected else self.services.hand(side)) for side in ('left','right')}
        for hand in hands.values():
            if hand.get('preset'):continue
            hand_ready(hand)
            if hand.get('busy'):raise ValueError('请等待双手动作结束后保存')
            raw=hand['sample'].get('position_raw')
            if not isinstance(raw,list) or len(raw)!=6 or any(type(v) is not int or not 0<=v<=255 for v in raw):
                raise ValueError('双手需要完整六通道实测反馈')
        # Revalidate original measurements after all reads, avoiding stale mixed snapshots.
        arm_ready(arm,recording=True)
        for hand in hands.values():
            if not hand.get("preset"):hand_ready(hand)
        return arm,joints,hands

    def read_step(self, payload=None):
        with self.actions,self.lock:
            self.idle()
            selected=self.selected_gestures(payload or {})
            _,first,first_hands=self._step_feedback(selected)
            time.sleep(.15)
            arm,joints,hands=self._step_feedback(selected)
            if any(abs(joints[n]['position']-first[n]['position'])>math.radians(.5) for n in NAMES):
                raise ValueError('双臂尚未停稳，请停稳后重新读取')
            if any(abs(a-b)>2 for side in hands for a,b in zip(hands[side]['sample']['position_raw'],first_hands[side]['sample']['position_raw'])):
                raise ValueError('双手尚未停稳，请确认手势后重新读取')
            token=uuid.uuid4().hex
            self.step_drafts={token:{'captured_at':time.time(),'arm':copy.deepcopy(arm),'joints':copy.deepcopy(joints),'hands':copy.deepcopy(hands)}}
            return {'token':token,'captured_at':self.step_drafts[token]['captured_at'],
                    'arms':{side:[joints[n]['position'] for n in NAMES if n.startswith('arm_'+side)] for side in hands},
                    'hands':{side:list(h['sample']['position_raw']) for side,h in hands.items()},
                    'hand_sources':{side:('预设：'+h['preset']['name'] if h.get('preset') else '实测') for side,h in hands.items()}}

    def capture_step(self, payload):
        """Save measured arms and both hands atomically; never command hardware."""
        with self.actions,self.lock:
            self.idle()
            if payload.get('confirmed') is not True:raise ValueError('请确认当前双手手势正确且双臂已停稳')
            name=payload.get('name','')
            if not isinstance(name,str) or not 0 < len(name.strip()) <=80:raise ValueError('请填写1–80字模块名称')
            label=payload.get('step_name','')
            if not isinstance(label,str) or not 0 < len(label.strip()) <=80:raise ValueError('请填写1–80字步骤名称')
            interval=number(payload.get('interval_s',3),1,60,'步骤过渡时间')
            if payload.get('id'):
                c=self.get(payload['id'])
                if c.get('capture_mode')!='steps':raise ValueError('请选择单步模块，或新建单步模块')
                if payload.get('expected_revision')!=c['revision']:raise ValueError('模块已更新，请刷新后重试')
            else:
                c={'schema_version':1,'id':uuid.uuid4().hex,'name':name.strip(),'revision':0,
                   'coordinate_frame':'motor_rad','joint_names':list(NAMES),'sample_hz':0,
                   'capture_mode':'steps','created_at':time.time(),'status':'saved',
                   'frames':[],'hand_actions':[],'bridges':[]}
            if len(c['hand_actions'])>=500:raise ValueError('单步模块最多250步')
            token=payload.get('snapshot_token')
            if token:
                draft=self.step_drafts.get(token)
                if not draft or time.time()-draft['captured_at']>120:raise ValueError('读取结果已过期或已保存，请重新读取')
                arm,joints,hands=draft['arm'],draft['joints'],draft['hands']
            else:
                arm,joints,hands=self._step_feedback()
            fid=max((f['id'] for f in c['frames']),default=-1)+1
            frame={'id':fid,'t':c['frames'][-1]['t']+interval if c['frames'] else 0.,
                   'observed_at_unix':draft['captured_at'] if token else time.time(),'joints':copy.deepcopy(joints),'name':label.strip()}
            c['frames'].append(frame)
            for side,hand in hands.items():
                c['hand_actions'].append({'id':uuid.uuid4().hex,'frame_id':fid,'side':side,
                    'name':label.strip()+(' · 左手' if side=='left' else ' · 右手'),
                    'raw':list(hand['sample']['position_raw']),**({'gesture_id':hand['preset']['id'],'target_source':'preset'} if hand.get('preset') else {'measured_sample':copy.deepcopy(hand['sample']),'target_source':'measured'}),'speed_percent':30,'timeout_s':15,'wait_s':0,
                    **self.hand_completion({})})
            c['revision']+=1
            save(self.path(c['id']),c)
            persisted=self.get(c['id'])
            if persisted!=c:raise ValueError('保存回读不一致，请检查模块文件')
            if token:self.step_drafts.pop(token,None)
            return persisted

    def record_start(self, payload):
        with self.actions,self.lock:
            self.idle()
            name=payload.get('name')
            if not isinstance(name,str) or not 0 < len(name.strip()) <= 80:raise ValueError('请填写1–80字示范名称')
            if self.services.credentials:raise ValueError('上次保持未确认，请先停止回放')
            joints=arm_ready(self.services.arm(),recording=True)
            c={'schema_version':1,'id':uuid.uuid4().hex,'name':name.strip(),'revision':0,
               'coordinate_frame':'motor_rad','joint_names':list(NAMES),'sample_hz':50,
               'created_at':time.time(),'status':'recording','frames':[], 'hand_actions':[], 'bridges':[]}
            save(self.path(c['id']),c)
            self.recording=c
            self.record_stop.clear()
            self.recorder=threading.Thread(target=self._record,args=(copy.deepcopy(joints),),daemon=True)
            self.recorder.start()
            return {'accepted':True,'id':c['id']}

    def _record(self, first):
        c=self.recording
        began=time.monotonic();last_flush=began;deadline=began
        error=None
        try:
            with (self.directory/(c['id']+'.raw.jsonl')).open('x') as stream:
                joints=first
                while True:
                    now=time.monotonic()
                    frame={'id':len(c['frames']),'t':max(0.,now-began),'observed_at_unix':time.time(),
                           'joints':copy.deepcopy(joints)}
                    with self.lock:c['frames'].append(frame)
                    stream.write(json.dumps(frame,ensure_ascii=False,allow_nan=False)+'\n')
                    if now-last_flush >= .2:stream.flush();last_flush=now
                    if len(c['frames']) >= MAX_FRAMES or now-began >= 1800:break
                    deadline+=.02
                    if self.record_stop.wait(max(0.,deadline-time.monotonic())):break
                    sampled_at=time.monotonic()
                    joints=arm_ready(self.services.arm(),recording=True)
                    if time.monotonic()-now > .5:raise ValueError('录制采样中断超过500ms，已保存中断前帧')
                    deadline=max(deadline,sampled_at)
                stream.flush();os.fsync(stream.fileno())
        except Exception as exc:error=str(exc)
        finally:
            with self.lock:
                c.update(status='interrupted' if error else 'saved',recording_error=error,revision=c['revision']+1)
                try:save(self.path(c['id']),c)
                finally:self.recording=None

    def record_finish(self, payload=None):
        with self.actions:
            with self.lock:
                if not self.recording:raise ValueError('当前没有录制')
                ident=self.recording['id'];self.record_stop.set();worker=self.recorder
            worker.join(4)
            if worker.is_alive():raise ValueError('录制仍在保存，请稍后刷新')
            return self.brief(self.get(ident))

    def edit(self, payload):
        with self.actions,self.lock:
            self.idle();c=self.get(payload.get('id'))
            if payload.get('expected_revision') != c['revision']:raise ValueError('示范已更新，请刷新后重试')
            original=copy.deepcopy(c)
            op=payload.get('operation')
            if op=='delete_range':
                start=number(payload.get('start_s'),0,7200,'删除开始时间')
                end=number(payload.get('end_s'),start,7200,'删除结束时间')
                bridge=number(payload.get('bridge_s',1),.1,30,'连接时间')
                frames=c['frames'];removed={f['id'] for f in frames if start <= f['t'] <= end}
                if not removed:raise ValueError('所选时间段内没有帧')
                kept=[f for f in frames if f['id'] not in removed]
                if len(kept)<2:raise ValueError('编辑后至少保留两帧')
                left=[f for f in kept if f['t']<start];right=[f for f in kept if f['t']>end]
                if left and right:
                    a,b=left[-1],right[0]
                    shift=b['t']-a['t']-bridge
                    for f in right:f['t']-=shift
                    c['bridges'].append({'from_id':a['id'],'to_id':b['id'],'minimum_duration_s':bridge})
                zero=kept[0]['t']
                for f in kept:f['t']-=zero
                c['frames']=kept
                c['hand_actions']=[a for a in c['hand_actions'] if a['frame_id'] not in removed]
                valid={f['id'] for f in kept}
                c['bridges']=[b for b in c['bridges'] if b['from_id'] in valid and b['to_id'] in valid]
                for p in c.get('checkpoints',[]):
                    if p['frame_id'] not in valid:p['frame_id']=None
                for segment in c.get('segments',[]):
                    ids=[f['id'] for f in kept if f.get('source',{}).get('segment_id')==segment['id']]
                    segment.update(start_frame_id=ids[0] if ids else None,end_frame_id=ids[-1] if ids else None)
            elif op=='set_hand_completion':
                policy=self.hand_completion(payload)
                for action in c['hand_actions']:action.update(policy)
            elif op in ('add_hand','update_hand'):
                action=payload.get('action') or {}
                if action.get('frame_id') not in {f['id'] for f in c['frames']}:raise ValueError('请选择现有关键帧')
                if action.get('side') not in ('left','right'):raise ValueError('请选择左手或右手')
                raw=action.get('raw')
                if not isinstance(raw,list) or len(raw)!=6 or any(type(x) is not int or not 0 <= x <=255 for x in raw):
                    raise ValueError('手姿需要六通道0–255整数')
                name=action.get('name','手部动作')
                if not isinstance(name,str) or not 0 < len(name.strip()) <=80:raise ValueError('手动作名称无效')
                number(action.get('speed_percent',30),1,100,'手速度')
                number(action.get('timeout_s',10),.1,120,'手超时')
                number(action.get('wait_s',0),0,120,'动作后等待')
                old=next((a for a in c['hand_actions'] if a['id']==payload.get('action_id')),{}) if op=='update_hand' else {}
                policy=self.hand_completion({**old,**action})
                before_approach=action.get('before_approach',False)
                if op=='update_hand' and 'before_approach' not in action:
                    old=next((a for a in c['hand_actions'] if a['id']==payload.get('action_id')),{})
                    before_approach=old.get('before_approach',False)
                if type(before_approach) is not bool or before_approach and action['frame_id']!=c['frames'][0]['id']:
                    raise ValueError('起点接近前的手动作必须绑定首帧')
                checkpoint_id=action.get('checkpoint_id')
                if checkpoint_id:
                    check=next((p for p in c.get('checkpoints',[]) if p['id']==checkpoint_id),None)
                    if not check or check['frame_id']!=action['frame_id'] or check.get('side',action['side'])!=action['side']:
                        raise ValueError('手动作必须与所选动作点的位置及左右手一致')
                if op=='update_hand':
                    index=next((i for i,a in enumerate(c['hand_actions']) if a['id']==payload.get('action_id')),None)
                    if index is None:raise ValueError('手动作不存在')
                    ident=c['hand_actions'][index]['id']
                else:
                    if len(c['hand_actions']) >=500:raise ValueError('手动作最多500项')
                    index=len(c['hand_actions']);ident=uuid.uuid4().hex
                updated={'id':ident,'frame_id':action['frame_id'],
                    'side':action['side'],'name':name.strip(),'raw':raw,'speed_percent':action.get('speed_percent',30),
                    'timeout_s':action.get('timeout_s',10),'wait_s':action.get('wait_s',0),
                    **policy,
                    **({'before_approach':True} if before_approach else {}),
                    **({'checkpoint_id':checkpoint_id} if checkpoint_id else {})}
                if op=='update_hand':c['hand_actions'][index]=updated
                else:
                    # Configure cards in any order while keeping their intended
                    # order at a shared stop (e.g. grip cup before press button).
                    if checkpoint_id:
                        order={p['id']:i for i,p in enumerate(c.get('checkpoints',[]))}
                        index=next((i for i,a in enumerate(c['hand_actions']) if a['frame_id']==updated['frame_id'] and
                            a.get('checkpoint_id') in order and order[a['checkpoint_id']]>order[checkpoint_id]),index)
                    c['hand_actions'].insert(index,updated)
            elif op=='move_hand':
                index=next((i for i,a in enumerate(c['hand_actions']) if a['id']==payload.get('action_id')),None)
                direction=payload.get('direction')
                if index is None or type(direction) is not int or direction not in (-1,1):raise ValueError('手动作顺序无效')
                peers=[i for i,a in enumerate(c['hand_actions']) if a['frame_id']==c['hand_actions'][index]['frame_id']]
                target=peers.index(index)+direction
                if not 0<=target<len(peers):raise ValueError('已经是本帧首个或末个手动作')
                other=peers[target]
                c['hand_actions'][index],c['hand_actions'][other]=c['hand_actions'][other],c['hand_actions'][index]
            elif op in ('add_checkpoint','update_checkpoint'):
                frame_id=payload.get('frame_id');name=payload.get('name')
                if frame_id is not None and frame_id not in {f['id'] for f in c['frames']}:raise ValueError('请选择现有帧')
                if not isinstance(name,str) or not 0<len(name.strip())<=80:raise ValueError('请填写动作点名称')
                side=payload.get('side')
                if side is not None and side not in ('left','right'):raise ValueError('请选择左右手')
                checks=c.setdefault('checkpoints',[])
                if op=='add_checkpoint':
                    if len(checks)>=500:raise ValueError('动作点最多500项')
                    checks.append({'id':uuid.uuid4().hex,'name':name.strip(),'frame_id':frame_id,'required':True,
                        **({'side':side} if side else {})})
                else:
                    check=next((p for p in checks if p['id']==payload.get('checkpoint_id')),None)
                    if not check:raise ValueError('动作点不存在')
                    if any(a.get('checkpoint_id')==check['id'] for a in c['hand_actions']) and (check['frame_id']!=frame_id or check.get('side')!=side):
                        raise ValueError('已有手动作，请先删除该动作再重新绑定位置或左右手')
                    check.update(name=name.strip(),frame_id=frame_id)
                    if side:check['side']=side
            elif op=='delete_checkpoint':
                if payload.get('checkpoint_id') not in {p['id'] for p in c.get('checkpoints',[])}:raise ValueError('动作点不存在')
                if any(a.get('checkpoint_id')==payload['checkpoint_id'] for a in c['hand_actions']):raise ValueError('请先删除此动作点的手动作')
                c['checkpoints']=[p for p in c['checkpoints'] if p['id']!=payload['checkpoint_id']]
            elif op=='delete_hand':
                if payload.get('action_id') not in {a['id'] for a in c['hand_actions']}:raise ValueError('手动作不存在')
                c['hand_actions']=[a for a in c['hand_actions'] if a['id'] != payload['action_id']]
            elif op=='rename':
                name=payload.get('name')
                if not isinstance(name,str) or not 0 < len(name.strip()) <=80:raise ValueError('示范名称无效')
                c['name']=name.strip()
            elif op=='restore':
                revision=payload.get('backup_revision')
                if type(revision) is not int or revision<0:raise ValueError('备份版本无效')
                backup=self.directory/'backups'/c['id']/f'{revision}.json'
                if not backup.exists():raise ValueError('备份不存在')
                c=json.loads(backup.read_text())
            else:raise ValueError('未知编辑操作')
            save(self.directory/'backups'/c['id']/f'{original["revision"]}.json',original)
            c.update(revision=original['revision']+1,status='saved')
            save(self.path(c['id']),c)
            return c

    def merge(self,payload):
        """Create an independent recording, preserving measurement stamps and provenance."""
        with self.actions,self.lock:
            self.idle()
            sources=payload.get('sources');name=payload.get('name')
            if not isinstance(sources,list) or not 2<=len(sources)<=50:raise ValueError('请选择2–50段示范并排序')
            if not isinstance(name,str) or not 0<len(name.strip())<=80:raise ValueError('合并名称无效')
            bridge=number(payload.get('bridge_s',1),.1,30,'连接最短时间')
            clips=[]
            for source in sources:
                if not isinstance(source,dict):raise ValueError('片段信息无效')
                c=self.get(source.get('id'))
                if source.get('expected_revision')!=c['revision']:raise ValueError('原片段已更新，请刷新后合并')
                if c['status']=='recording' or len(c['frames'])<2:raise ValueError('请先完成各段录制')
                if c['joint_names']!=list(NAMES) or c['coordinate_frame']!='motor_rad':raise ValueError('片段坐标或关节不一致')
                clips.append(c)
            if sum(len(c['frames']) for c in clips)>MAX_FRAMES:raise ValueError('合并后帧数超过90000')
            merged={'schema_version':1,'id':uuid.uuid4().hex,'name':name.strip(),'revision':1,
                'coordinate_frame':'motor_rad','joint_names':list(NAMES),'sample_hz':50,'created_at':time.time(),
                'status':'saved','frames':[],'hand_actions':[],'bridges':[],'segments':[],'checkpoints':[]}
            for c in clips:
                frames=c['frames'];mapping={f['id']:len(merged['frames'])+i for i,f in enumerate(frames)}
                segment_id=uuid.uuid4().hex
                join=None
                start=merged['frames'][-1]['t']+bridge if merged['frames'] else 0.
                if start+frames[-1]['t']-frames[0]['t']>7200:raise ValueError('合并时间超过7200秒')
                if merged['frames']:
                    previous=merged['frames'][-1]['id']
                    gaps={n:abs(merged['frames'][-1]['joints'][n]['position']-frames[0]['joints'][n]['position'])*180/math.pi for n in NAMES}
                    limiting=max(gaps,key=gaps.get)
                    join={'max_delta_deg':gaps[limiting],'joint':limiting,'from_frame_id':previous,'to_frame_id':mapping[frames[0]['id']]}
                    merged['bridges'].append({'from_id':previous,'to_id':mapping[frames[0]['id']],'minimum_duration_s':bridge})
                    merged['checkpoints'].append({'id':uuid.uuid4().hex,'frame_id':previous,'required':True,
                        'name':merged['segments'][-1]['name']+' → '+c['name']})
                for f in frames:
                    new=copy.deepcopy(f)
                    new.update(id=mapping[f['id']],t=start+f['t']-frames[0]['t'],
                        source={'recording_id':c['id'],'revision':c['revision'],'frame_id':f['id'],'time_s':f['t'],'segment_id':segment_id})
                    merged['frames'].append(new)
                check_mapping={p['id']:uuid.uuid4().hex for p in c.get('checkpoints',[])}
                for action in c['hand_actions']:
                    new={**copy.deepcopy(action),'id':uuid.uuid4().hex,'frame_id':mapping[action['frame_id']]}
                    if new.get('before_approach') and mapping[frames[0]['id']]!=0:new.pop('before_approach')
                    if action.get('checkpoint_id'):new['checkpoint_id']=check_mapping[action['checkpoint_id']]
                    merged['hand_actions'].append(new)
                for b in c.get('bridges',[]):
                    merged['bridges'].append({**b,'from_id':mapping[b['from_id']],'to_id':mapping[b['to_id']]})
                for p in c.get('checkpoints',[]):
                    merged['checkpoints'].append({**p,'id':check_mapping[p['id']],'frame_id':mapping.get(p['frame_id'])})
                merged['segments'].append({'id':segment_id,'recording_id':c['id'],'revision':c['revision'],'name':c['name'],
                    'start_frame_id':mapping[frames[0]['id']],'end_frame_id':mapping[frames[-1]['id']],'join_from_previous':join})
            save(self.path(merged['id']),merged)
            return merged

    def hand_presets(self):
        """Reuse saved targets; this only reads config and recording files."""
        out=[];seen=set()
        def add(action,source,side='right'):
            raw=action.get('raw')
            if not isinstance(raw,list) or len(raw)!=6 or any(type(v) is not int or not 0<=v<=255 for v in raw):return
            side=action.get('side',side);key=(side,tuple(raw),action.get('name'))
            if key in seen:return
            seen.add(key)
            out.append({**{k:action[k] for k in ('name','raw','speed_percent','timeout_s','wait_s') if k in action},'side':side,'source':source})
        with self.lock:
            for brief in self.library():
                cached=self._brief_cache.get(brief['id']+'.json')
                actions=self.recording['hand_actions'] if self.recording and self.recording['id']==brief['id'] else cached[2]
                for a in actions:add(a,brief['name'])
            for task in ('task3','task2'):
                path=self.root/'deploy'/f'{task}-control.json'
                if path.exists():
                    c=json.loads(path.read_text())
                    for a in c.get('hand_actions',{}).values():add(a,task, c.get('side','right'))
        return {'presets':out}

    def capture_hand(self,payload):
        side=payload.get('side')
        if side not in ('left','right'):raise ValueError('请选择左右手')
        state=self.services.hand(side);hand_ready(state)
        if state.get('busy'):raise ValueError('手部尚未停稳')
        return {'raw':state['sample']['position_raw']}

    def frame_library(self):
        path=self.directory/'frame-poses.json'
        return json.loads(path.read_text()) if path.exists() else {'schema_version':1,'poses':{}}

    def save_frame(self,p):
        """Promote any recorded frame to a provenance-preserving B pose."""
        with self.actions,self.lock:
            paused=p.get('paused_run_id')
            if paused:
                if self.run['status']!='paused' or paused!=self.run.get('id') or not self.run.get('paused_pose'):
                    raise ValueError('暂停位已失效，请重新暂停后保存')
            else:self.idle()
            c=self.get(p.get('id'))
            if paused and c['id']!=self.run['plan']['recording_id']:raise ValueError('暂停位来源示范不一致')
            if type(p.get('expected_revision')) is not int or p['expected_revision']!=c['revision']:
                raise ValueError('示范已更新，请刷新后保存帧')
            frame=next((f for f in c['frames'] if f['id']==p.get('frame_id')),None)
            if frame is None:raise ValueError('帧不存在')
            if paused:frame={**frame,**self.run['paused_pose']}
            if p.get('kind') not in ('keypoint','intermediate'):raise ValueError('请选择关键位或中间位')
            name=p.get('name')
            if not isinstance(name,str) or not 0 < len(name.strip()) <=80:raise ValueError('请填写位姿名称')
            library=self.frame_library()
            if len(library['poses'])>=1000:raise ValueError('帧位姿库最多1000项')
            limits=motor_limits();raw={n:frame['joints'][n]['position'] for n in NAMES}
            safe={n:min(limits[n][1]-math.radians(.2),max(limits[n][0]+math.radians(.2),v)) for n,v in raw.items()}
            ident='frame_'+uuid.uuid4().hex[:16]
            pose={'id':ident,'name':name.strip(),'kind':p['kind'],'coordinate_frame':'motor_rad',
                  'source':{'recording_id':c['id'],'recording_revision':c['revision'],'recording_name':c['name'],
                            'frame_id':frame['id'],'time_s':frame['t'],'observed_at_unix':frame['observed_at_unix']},
                  'raw_targets':raw,'targets':safe,'limit_margin_deg':.2,
                  'clipped_joints':[n for n in NAMES if raw[n]!=safe[n]],'created_at':time.time()}
            if paused:pose['source'].update(capture_mode='paused_replay_actual',run_id=paused,
                cycle=self.run['cycle'],step_id=self.run['paused_pose']['step_id'])
            library['poses'][ident]=pose
            save(self.directory/'frame-poses.json',library)
            return pose

    def save_paused_pose(self,p):
        with self.actions,self.lock:
            if self.run['status']!='paused' or not self.run.get('paused_pose'):raise ValueError('请先暂停回放')
            plan=self.run['plan'];c=self.get(plan['recording_id'])
            f=min(c['frames'],key=lambda f:abs(f['t']-self.run['paused_pose']['t']))
            return self.save_frame({**p,'id':c['id'],'expected_revision':plan['recording_revision'],
                'frame_id':f['id'],'paused_run_id':self.run['id']})

    @staticmethod
    def replay_curve(points,options):
        settings={n:{**motion_settings(n,options['speed_percent']),
                    'acceleration_rad_s2':max(1.,speed_limits()[n]['acceleration_rad_s2']*options['acceleration_percent']/100)} for n in NAMES}
        return ReplayCurve(points,motor_limits(),settings,options['rate'],FEEDBACK_ACCELERATION_FRACTION)

    def options(self,p):
        repeats=p.get('repeat_count',1)
        if type(repeats) is not int or not 1 <= repeats <=100:raise ValueError('重复次数应为1–100整数')
        return {'repeat_count':repeats,
                'rate':number(p.get('rate',1),.1,2,'回放倍率'),
                'speed_percent':number(p.get('speed_percent',10),1,100,'臂速度'),
                'acceleration_percent':number(p.get('acceleration_percent',10),1,100,'臂加速度')}

    def configure_task3(self,p):
        with self.actions,self.lock:
            self.idle()
            if p.get('expected_revision') != self.selection['revision']:raise ValueError('任务三模式已更新，请刷新')
            if p.get('mode') not in ('planned','replay'):raise ValueError('任务三模式无效')
            ident=p.get('recording_id')
            if p['mode']=='replay':
                c=self.get(ident)
                if len(c['frames'])<2:raise ValueError('请先完成连续示范录制')
            self.selection={'revision':self.selection['revision']+1,'mode':p['mode'],
                            'recording_id':ident,**self.options(p)}
            save(self.directory/'task3-selection.json',self.selection)
            return copy.deepcopy(self.selection)

    def preview(self,p,*,single=False):
        with self.lock:
            c=self.get(p.get('id'));options=self.options(p)
        motion=c.get('motion_settings',{}) if c.get('capture_mode')=='steps' else {}
        if motion:options.update({k:motion[k] for k in ('speed_percent','acceleration_percent')})
        if 'repeat_count' in motion:options['repeat_count']=self.options({'repeat_count':motion['repeat_count']})['repeat_count']
        frames=c['frames']
        if single:
            if c.get('capture_mode')!='steps':raise ValueError('单步执行仅适用于单步示教序列')
            frames=[f for f in frames if type(p.get('frame_id')) is int and f['id']==p['frame_id']]
            if len(frames)!=1:raise ValueError('步骤不存在')
            c=copy.deepcopy(c)
            c['hand_actions']=[a for a in c['hand_actions'] if a['frame_id']==frames[0]['id']]
            if sorted(a['side'] for a in c['hand_actions'])!=['left','right']:raise ValueError('单步执行需要唯一的左右手动作')
            for action in c['hand_actions']:action.pop('before_approach',None)
            options['repeat_count']=1
        elif len(frames)<2:raise ValueError('至少需要两帧完整双臂示范')
        if c['status']=='recording':raise ValueError('请先结束录制')
        points=[{'t':f['t'],'q':[f['joints'][n]['position'] for n in NAMES]} for f in frames]
        events={}
        initial=[]
        for action in c['hand_actions']:
            if action.get('before_approach'):
                if action['frame_id']!=frames[0]['id']:raise ValueError('起点手动作位置已变化，请重新绑定首帧')
                initial.append(action)
            else:events.setdefault(action['frame_id'],[]).append(action)
        steps=[];cursor=0;duration=0.;clipped=set();clipped_values=0
        # Every edit seam and hand action is a resting waypoint. Other frames
        # retain continuous slopes, so dense recordings do not stop each frame.
        checks=[] if single else c.get('checkpoints',[])
        pending=[p['name'] for p in checks if p.get('required') and not self.checkpoint_done(c,p)]
        seams={b['from_id'] for b in c['bridges']} | {b['to_id'] for b in c['bridges']} | {p['frame_id'] for p in checks}
        stops=list(range(len(frames))) if c.get('capture_mode')=='steps' else sorted({i for i,f in enumerate(frames) if f['id'] in events or f['id'] in seams}|{len(frames)-1})
        first=self.replay_curve(points[:2] if len(points)>1 else [points[0],{**points[0],'t':points[0]['t']+1}],options)
        for action in initial:
            steps.append({'id':action['id'],'kind':'hand',**action})
            if action['wait_s']:steps.append({'id':action['id']+'_wait','kind':'wait','name':'手动作后等待','seconds':action['wait_s']})
            duration+=action['wait_s']
        steps.append({'id':'approach','kind':'arm','name':'双臂平滑到达示范起点','targets':first.starts})
        for end in stops:
            if end>cursor:
                chunk=reconstruct_points(frames[cursor:end+1])
                curve=self.replay_curve(chunk,options)
                duration+=curve.duration;clipped.update(curve.clipped_joints);clipped_values+=curve.clipped_values
                if c.get('capture_mode')=='steps':
                    steps.append({'id':f'arm_{end}','kind':'arm','name':frames[end].get('name',f'步骤{end+1}'),
                                  'targets':curve.targets})
                else:
                    steps.append({'id':f'arm_{end}','kind':'trajectory','name':f'双臂连续回放 {frames[cursor]["t"]:.2f} → {frames[end]["t"]:.2f}s',
                                  'points':chunk,'targets':curve.targets,'source_start_s':frames[cursor]['t'],
                                  'source_end_s':frames[end]['t'],**curve.summary()})
            for action in events.get(frames[end]['id'],[]):
                steps.append({'id':action['id'],'kind':'hand','name':('左手 · ' if action['side']=='left' else '右手 · ')+action['name'],**action})
                if action['wait_s']:steps.append({'id':action['id']+'_wait','kind':'wait','name':'手动作后等待','seconds':action['wait_s']})
                duration+=action['wait_s']
            if c.get('capture_mode')=='steps':
                delay=number(frames[end].get('delay_s',0),0,120,'本步完成后延时')
                if delay:
                    steps.append({'id':f'step_delay_{frames[end]["id"]}','kind':'wait',
                                  'name':frames[end].get('name',f'步骤{end+1}')+f' · 完成后延时 {delay:g} 秒',
                                  'seconds':delay,'frame_id':frames[end]['id']})
                    duration+=delay
            cursor=end
        return_groups=[]
        if c.get('capture_mode')=='steps':
            frame_indices={f['id']:i for i,f in enumerate(frames)}
            current=0
            for step in steps:
                if step['kind']=='arm':
                    current=0 if step['id']=='approach' else int(step['id'].split('_')[1])
                elif step['kind']=='hand':current=frame_indices[step['frame_id']]
                step['waypoint_index']=current
                step['frame_id']=frames[current]['id']
                if step['kind']=='arm':
                    step['speed_percent']=min(options['speed_percent'],motion.get('step_speeds',{}).get(str(frames[current]['id']),options['speed_percent']))
                    step['acceleration_percent']=options['acceleration_percent']
                    step['smooth_transition_s']=motion.get('smooth_transition_s',.8)
            return_groups=[[copy.deepcopy(st) for st in steps if st['waypoint_index']==i] for i in range(len(frames))]
            for group in return_groups:group.sort(key=lambda st:st['kind']!='arm')
        if single:steps[0]['name']='单步执行 · '+frames[0].get('name','步骤')+' · 双臂到位'
        auto_return=not single and c.get('capture_mode')=='steps' and motion.get('auto_return_safe',False)
        if auto_return:
            active_arm=self.services.arm()
            targets=return_targets(active_arm.get('safety_settings'),'safe')
            targets={n:number(v,*active_arm['joints'][n]['limits'],n+'安全位目标') for n,v in targets.items()}
            steps.append({'id':'task_return_wait','kind':'wait','name':'本轮任务完成，等待10秒后回安全位',
                          'seconds':10.,'task_phase':'return_wait','frame_id':frames[-1]['id'],'waypoint_index':len(frames)-1})
            steps.append({**copy.deepcopy(return_groups[0][0]),'id':'task_return_safe','targets':targets,
                          'name':'本轮结束，双臂自动回安全位，双手保持原手势','task_phase':'return_safe'})
            duration+=10.
        result={'recording_id':c['id'],'recording_revision':c['revision'],'recording_name':c['name'],
                'execution_mode':'single_step' if single else 'continuous_replay','scheme_intent':'C','steps':steps,'options':options,
                'return_groups':[] if single else return_groups,'direction':'forward',
                'parallel_hands':motion.get('parallel_hands',False),'auto_return_safe':bool(auto_return),
                'duration_s':duration,'clipped_values':clipped_values,'clipped_joints':sorted(clipped),
                'margin_deg':.2,'repeat_count':options['repeat_count'],'pending_hand_points':pending,
                'timing_note':'预计为名义时长，预留加速度用于反馈调速；关节滞后时双臂共同放慢或等待，实际时长会增加。起点接近、手到位等待和末端确认另计，录制中的静止等待保留'}
        if single:result['selected_frame_id']=frames[0]['id']
        if auto_return:result['completion_message']='全部循环完成，已回安全位，等待下次启动'
        return result

    def execute_step(self,p):
        return self.start(p,source='single_step')

    def _return_context(self, p, preview=False):
        paused=self.run['status']=='paused'
        if paused:
            if self.recording or self.manual.active() or self.other_busy() or (self.worker and self.worker.is_alive()):
                raise ValueError('暂停尚在收尾或设备被占用，请稍后再试')
            if not preview and (p.get('destination')!='safe' or p.get('run_id')!=self.run.get('id')):
                raise ValueError('暂停任务已变化，请刷新后直达安全位')
        else:
            self.idle()
            if not preview and p.get('run_id') is not None:
                raise ValueError('暂停任务已变化，请刷新后重试')
        return paused

    def _return_plan(self,p,arm):
        destination=p.get('destination')
        if destination not in ('zero','safe'):raise ValueError('请选择设置中的零位或安全位')
        c=self._editable_steps(p) if p.get('id') else None
        motion=c.get('motion_settings',{}) if c else {}
        options=self.options({'speed_percent':motion.get('speed_percent',10),
                              'acceleration_percent':motion.get('acceleration_percent',3)})
        targets=return_targets(arm.get('safety_settings'),destination)
        limits={n:arm['joints'][n]['limits'] for n in NAMES}
        # Unlike sampled replay, a designated return pose must not be
        # silently clipped to a different target.
        targets={n:number(v,*limits[n],n+'返回目标') for n,v in targets.items()}
        speed=options['speed_percent']
        label='总回零位' if destination=='zero' else '直达设置安全位'
        step={'id':'return_'+destination,'kind':'arm','name':label,'targets':targets,
              'speed_percent':speed,'acceleration_percent':options['acceleration_percent'],
              'smooth_transition_s':motion.get('smooth_transition_s',.8)}
        plan={'recording_id':c['id'] if c else None,'recording_revision':c['revision'] if c else None,
              'recording_name':c['name'] if c else '设置返回位置','execution_mode':destination+'_return',
              'scheme_intent':'C','steps':[step],'options':options,'return_groups':[],
              'direction':'forward','parallel_hands':False,'repeat_count':1,'pending_hand_points':[],
              'duration_s':0.,'hands_unchanged':True,
              'start_message':label+'；双手保持当前手势',
              'completion_message':('双臂已回零位' if destination=='zero' else '双臂已到设置安全位')+'，双手保持当前手势'}
        return plan

    def return_preview(self,p):
        """Read-only geometry from current feedback; never claim, enable or hold."""
        with self.actions,self.lock:
            self._return_context(p,preview=True)
            arm=self.services.arm()
            arm_ready(arm,unclaimed=True,recording=True)
            plan=self._return_plan({**p,'destination':'safe'},arm)
            starts={n:number(arm['joints'][n]['position'],*arm['joints'][n]['limits'],n+'当前姿态') for n in NAMES}
            return {**plan,'starts':starts,'preview_id':uuid.uuid4().hex,
                    'paused_run_id':self.run.get('id') if self.run['status']=='paused' else None,
                    'safety_revision':arm.get('safety_revision'),'collision_checked':False,
                    'coordinate_frame':'motor_rad','expires_in_s':120}

    def return_pose(self,p):
        """Return arms only; replacing a paused task is an explicit terminal action."""
        with self.actions,self.lock:
            paused=self._return_context(p)
            arm=self.services.arm()
            arm_ready(arm,unclaimed=True)
            if arm.get('safety_latched') or not arm.get('all_enabled') or arm.get('enable_settling'):
                raise ValueError('返回前请先单独使能双臂并等待稳定反馈；回零与安全位不再自动使能')
            plan=self._return_plan(p,arm)
            previous=self.run
            if paused:
                plan['return_from_run_id']=previous['id']
                plan['start_message']+='；原暂停任务已结束，不再继续旧动作'
                # Old worker has exited and pause has already confirmed hold.
                # Validate via the normal idle launch path; restore pause on rejection.
                self.run={**previous,'status':'stopped'}
            try:
                result=self._launch_plan(plan,p['destination']+'_return')
            except Exception:
                if paused:self.run=previous
                raise
            self._continuation=None
            return result

    @staticmethod
    def checkpoint_done(c,p):
        return p['frame_id'] is not None and any(a['frame_id']==p['frame_id'] and (
            a.get('checkpoint_id')==p['id'] if p.get('side') else True) for a in c['hand_actions'])

    def readiness(self,plan=None):
        reasons=[];arm=None;hands={}
        try:
            arm=self.services.arm();arm_ready(arm,unclaimed=not self.busy())
            if not self.busy():
                limits={n:arm['joints'][n].get('limits',motor_limits()[n]) for n in NAMES}
                if plan:
                    for step in plan['steps']:
                        for n,v in step.get('targets',{}).items():
                            if not limits[n][0] <= v <= limits[n][1]:raise ValueError(n+' 步骤目标超出软限位')
                        for point in step.get('points',[]):
                            for n,v in zip(NAMES,point['q']):
                                if not limits[n][0] <= v <= limits[n][1]:raise ValueError(n+' 回放目标超出软限位')
                if any(not limits[n][0] <= arm['joints'][n]['position'] <= limits[n][1] for n in NAMES):
                    raise ValueError('当前双臂有实测关节超出软限位，请停机核对设置和姿态')
            if self.services.credentials and not self.busy():raise ValueError('上次保持未确认，请再次停止确认')
        except Exception as exc:reasons.append(str(exc))
        if plan:
            for side in {s['side'] for s in plan['steps'] if s['kind']=='hand'}:
                try:
                    hands[side]=self.services.hand(side);hand_ready(hands[side],unclaimed=not self.busy())
                    if any(s['kind']=='hand' and s['side']==side and s.get('completion_condition')=='stable_hold' for s in plan['steps']) and not hands[side].get('stable_hold_available'):
                        raise ValueError('手部执行器需要支持稳定后保持模式')
                except Exception as exc:reasons.append(('左手：' if side=='left' else '右手：')+str(exc))
        return {'ready':not reasons,'reasons':reasons},arm,hands

    def event(self,message,**extra):
        with self.lock:
            entry={'at':time.time(),'message':message,**extra}
            self.run['message']=message;self.run['events']=(self.run['events']+[entry])[-100:]
            directory=self.root/'reports';directory.mkdir(parents=True,exist_ok=True)
            with (directory/'continuous-replay.jsonl').open('a') as stream:
                stream.write(json.dumps({'run_id':self.run.get('id'),**entry},ensure_ascii=False)+'\n')
            save(directory/'continuous-replay-last-run.json',self.public_run())

    def public_run(self):
        run=copy.deepcopy({k:v for k,v in self.run.items() if k!='plan'})
        if self.run.get('plan'):
            run['plan']={k:v for k,v in self.run['plan'].items() if k!='steps'}
            run['plan']['steps']=[{k:v for k,v in s.items() if k!='points'} for s in self.run['plan']['steps']]
        return run

    def start(self,p,source='teaching'):
        with self.actions,self.lock:
            self.idle();plan=self.preview(p,single=source=='single_step')
            if plan['pending_hand_points']:raise ValueError('请先配置手动作：'+'；'.join(plan['pending_hand_points']))
            if type(p.get('expected_revision')) is not int or p['expected_revision'] != plan['recording_revision']:raise ValueError('示范已编辑，请重新预览后启动')
            return self._launch_plan(plan,source)

    def _launch_plan(self,plan,source):
        with self.actions,self.lock:
            self.idle()
            readiness,_,_=self.readiness(plan)
            if not readiness['ready']:raise ValueError('；'.join(readiness['reasons']))
            self.run={'id':uuid.uuid4().hex,'status':'running','message':plan.get('start_message','准备单步执行' if source=='single_step' else '准备连续示范回放'),'step_index':-1,
                      'completed':[],'events':[],'started_at':time.time(),'plan':plan,'source':source,'cycle':1}
            self._frozen_plan=plan
            self.worker=threading.Thread(target=self._execute,args=(plan,),daemon=True)
            self.worker.start()
            return {'accepted':True,'run_id':self.run['id']}

    def return_first(self,p):
        """Reverse the frozen discrete route, never infer position from nearest pose."""
        with self.actions,self.lock:
            self.idle()
            if self.run.get('id')!=p.get('run_id') or self.run['status'] not in ('stopped','failed','completed'):
                raise ValueError('请先停止当前演示，并使用本轮执行记录退回')
            previous=self.run.get('plan') or {}
            groups=previous.get('return_groups')
            if not groups or previous.get('recording_id')!=p.get('id'):
                raise ValueError('没有此单步模块的本轮执行路径，不能自动推断退回路线')
            if p.get('expected_revision')!=previous['recording_revision'] or self.get(p['id'])['revision']!=previous['recording_revision']:
                raise ValueError('模块版本已改变，不能使用旧执行路径自动退回')
            index=self.run.get('step_index',-1);steps=previous['steps']
            if not 0<=index<len(steps):raise ValueError('本轮尚未进入姿态步骤，没有可确认的退回起点')
            step=steps[index];waypoint=step.get('waypoint_index')
            if type(waypoint)is not int or not 0<=waypoint<len(groups):raise ValueError('执行位置缺失，不能自动退回')
            # If stopped on the way to a forward waypoint, retrace to the last
            # waypoint, not onward to the unfinished target. During reverse,
            # continue toward the same unfinished reverse destination.
            if previous.get('direction')!='reverse' and step['kind']=='arm' and step['id'] not in self.run['completed']:
                waypoint=max(0,waypoint-1)
            reverse=[]
            for i in range(waypoint,-1,-1):
                for original in groups[i]:
                    st=copy.deepcopy(original)
                    st['id']='return_'+str(i)+'_'+st['id']
                    st['name']='退回第'+str(i+1)+'步 · '+st['name']
                    reverse.append(st)
            plan={**copy.deepcopy(previous),'steps':reverse,'options':{**previous['options'],'repeat_count':1},
                  'repeat_count':1,'direction':'reverse','return_from_run_id':self.run['id']}
            plan['auto_return_safe']=False
            plan.pop('completion_message',None)
            readiness,_,_=self.readiness(plan)
            if not readiness['ready']:raise ValueError('；'.join(readiness['reasons']))
            self.run={'id':uuid.uuid4().hex,'status':'running','message':'沿已保存步骤退回第一步并恢复手势',
                      'step_index':-1,'completed':[],'events':[],'started_at':time.time(),'plan':plan,'source':'return_first','cycle':1}
            self._frozen_plan=plan
            self.worker=threading.Thread(target=self._execute,args=(plan,),daemon=True)
            self.worker.start()
            return {'accepted':True,'run_id':self.run['id']}

    @staticmethod
    def hand_completion(action):
        condition=action.get('completion_condition','target_reached')
        timeout=action.get('on_timeout','fail')
        if condition not in ('target_reached','stable_hold') or timeout not in ('fail','hold_continue'):
            raise ValueError('手部完成方式无效')
        if timeout=='hold_continue' and condition!='stable_hold':raise ValueError('超时继续须先保持当前位置')
        stable=number(action.get('stable_s',.3),.2,2,'手部稳定时间')
        return {'completion_condition':condition,'on_timeout':timeout,'stable_s':stable}

    def _check(self, sides=(), enabled=True):
        if self.run['status']!='running':raise ReplayCancelled()
        arm=self.services.arm();arm_ready(arm,enabled=enabled)
        if not arm.get('lease_active'):raise ValueError('双臂控制权已释放，回放中止')
        for side in sides:
            try:
                hand=self.services.hand(side);hand_ready(hand)
                if not hand.get('lease_active'):raise ValueError('手部控制权已释放，回放中止')
            except ValueError as exc:
                raise ValueError(('左手：' if side=='left' else '右手：')+str(exc)) from exc
        return arm

    def update_progress(self,step,arm,duration,completed=False):
        if step['kind']!='trajectory':return
        motion=arm.get('motion') or {}
        if not completed and motion.get('targets')!=step['targets']:return
        remaining=0. if completed else min(duration,max(0.,motion['remaining_s']))
        fraction=1.-remaining/duration
        self.run['progress']={'step_id':step['id'],'fraction':fraction,
            'elapsed_s':duration-remaining,'remaining_s':remaining,'duration_s':duration,
            'source_time_s':step['source_start_s']+step['source_duration_s']*fraction,
            'source_end_s':step['source_end_s']}
        if motion.get('replay_sync'):self.run['progress']['feedback']=copy.deepcopy(motion['replay_sync'])

    def _execute_target_hands(self, group, sides, reuse=False):
        """Dispatch independent hands together; each still needs two fresh arrivals.

        Only target-reached actions can be batched. Stable grasp/hold actions and
        explicit waits retain their original ordered completion protocol.
        """
        previous={}; counts={s['id']:0 for s in group}; started=time.monotonic()
        with self.actions,self.lock:
            self._check(sides)
            for step in group:
                hand=self.services.hand(step['side']);hand_ready(hand)
                last=hand.get('last_result') or {}
                unchanged=(reuse and not hand.get('busy') and last.get('target_raw')==step['raw'] and
                           last.get('status') in ('target_reached','already_at_target') and
                           hand['sample']['position_raw']==step['raw'])
                if unchanged:
                    self.event('复用已到位手势，继续核对反馈',step_id=step['id'])
                else:
                    self.services.send(step['side'],{'target_raw':step['raw'],'speed_percent':step['speed_percent'],
                        'timeout_s':step['timeout_s'],**self.hand_completion(step)})
        while True:
            with self.actions,self.lock:
                self._check(sides)
                for step in group:
                    hand=self.services.hand(step['side']);hand_ready(hand)
                    if not hand.get('lease_active'):raise ValueError('手部控制权已释放，回放中止')
                    result=hand.get('last_result') or {}
                    if result.get('status') in ('timeout','failed','stopped'):raise ValueError('手部动作未完成：'+str(result))
                    reached=(not hand.get('busy') and result.get('target_raw')==step['raw'] and
                        result.get('status') in ('target_reached','already_at_target') and
                        all(abs(a-b)<=1 for a,b in zip(hand['sample']['position_raw'],step['raw'])))
                    stamp=hand_stamp(hand['sample']);ident=step['id']
                    if previous.get(ident)!=stamp:
                        counts[ident]=counts[ident]+1 if reached else 0;previous[ident]=stamp
                    if counts[ident]<2 and time.monotonic()-started>step['timeout_s']+2:
                        raise ValueError(step['name']+'到位等待超时')
                if all(n>=2 for n in counts.values()):
                    self.run['completed'].extend(s['id'] for s in group)
                    return
            time.sleep(.04)

    def _execute(self,plan,continuation=None):
        sides={s['side'] for s in plan['steps'] if s['kind']=='hand'}
        options=plan['options']
        try:
            with self.actions,self.lock:
                if self.run['status']!='running':raise ReplayCancelled()
                self.services.claim_resources(sides)
                if plan.get('execution_mode') not in ('zero_return', 'safe_return'):
                    self.services.send('arm',{'action':'enable_all'})
                elif not self.services.arm().get('all_enabled'):
                    raise ValueError('返回前双臂需已使能且反馈稳定')
            until=time.monotonic()+8
            while True:
                with self.actions:
                    if self._check(sides,enabled=False).get('all_enabled'):break
                if time.monotonic()>until:raise ValueError('双臂使能等待超时')
                time.sleep(.05)
            self.event(plan.get('start_message') or ('仅执行所选步骤；完成后保持当前位置' if plan.get('execution_mode')=='single_step' else '倒序退回第一步；逐步恢复左右手手势' if plan.get('direction')=='reverse' else 'C类完整示范回放；已冻结示范版本与手动作'),recording_id=plan['recording_id'],recording_revision=plan['recording_revision'])
            for cycle in range(continuation['cycle'] if continuation else 0,options['repeat_count']):
                continuing=continuation and cycle==continuation['cycle']
                steps=continuation['steps'] if continuing else plan['steps']
                with self.lock:self.run.update(cycle=cycle+1,
                    completed=continuation['completed'][:] if continuing else [],plan={**plan,'steps':steps})
                batched=set()
                for i in range(continuation['index'] if continuing else 0,len(steps)):
                    step=steps[i]
                    if step['id'] in batched:continue
                    if step['kind']=='hand' and step.get('completion_condition','target_reached')=='target_reached':
                        group=[step]
                        following=steps[i+1] if i+1<len(steps) else {}
                        if (plan.get('parallel_hands') and following.get('kind')=='hand' and
                                following['side']!=step['side'] and following.get('waypoint_index')==step.get('waypoint_index') and
                                following.get('completion_condition','target_reached')=='target_reached'):
                            group.append(following)
                        with self.actions,self.lock:
                            self._check(sides);self.run['step_index']=i
                            self.run.pop('progress',None);self._step_started=time.monotonic()
                            self.event(' / '.join(s['name'] for s in group),step_id=step['id'],cycle=cycle+1)
                        self._execute_target_hands(group,sides,reuse=bool(plan.get('return_groups')))
                        batched.update(s['id'] for s in group[1:])
                        continue
                    with self.actions,self.lock:
                        arm_state=self._check(sides);self.run['step_index']=i
                        self.run.pop('progress',None)
                        self._step_started=time.monotonic()
                        self.event(step['name'],step_id=step['id'],cycle=cycle+1)
                        if step['kind']=='arm':
                            self.services.send('arm',self.point_motion(step,options,arm_state))
                            timeout=120
                        elif step['kind']=='trajectory':
                            ident=uuid.uuid4().hex
                            packet={'points':step['points'],**options}
                            path=self.root/'reports/teaching-plans'/f'{ident}.json'
                            path.parent.mkdir(parents=True,exist_ok=True)
                            # Unique immutable file, written fully before the
                            # controller receives its ID/hash. Compact encoding
                            # keeps a 90,000-frame plan below its upload bound.
                            path.write_text(json.dumps(packet,ensure_ascii=False,allow_nan=False,separators=(',',':')))
                            result=self.services.send('arm',{'action':'replay_trajectory','plan_id':ident,
                                'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
                            trajectory_duration=result['duration_s']
                            # The controller owns the feedback/stall watchdog.
                            # Wall-time limits must not cancel legitimate slow
                            # progress or a feedback-governed wait.
                            timeout=None
                        elif step['kind']=='hand':
                            hand_packet={'target_raw':step['raw'],'speed_percent':step['speed_percent'],
                                'timeout_s':step['timeout_s'],**self.hand_completion(step)}
                            if hand_packet['completion_condition']=='stable_hold' and not self.services.hand(step['side']).get('stable_hold_available'):
                                raise ValueError('手部执行器需要支持稳定后保持模式')
                            hand_command=self.services.send(step['side'],hand_packet)
                            timeout=step['timeout_s']+2
                        else:timeout=step['seconds']+1
                    began=time.monotonic();last=None;count=0
                    with self.lock:self._step_started=began
                    while True:
                        with self.actions,self.lock:
                            stable_hand=step['kind']=='hand' and step.get('completion_condition')=='stable_hold'
                            arm=self._check(sides-{step['side']} if stable_hand else sides)
                            if step['kind'] in ('arm','trajectory'):
                                if step['kind']=='trajectory':self.update_progress(step,arm,trajectory_duration)
                                result=arm.get('last_move_result') or {}
                                if not arm.get('moving') and result.get('targets')==step['targets'] and result.get('reached') is False:
                                    raise ValueError(step['name']+'终点反馈未到位，已保持当前位置')
                                reached=not arm.get('moving') and result.get('reached') and result.get('targets')==step['targets']
                                reached=reached and all(abs(arm['joints'][n]['position']-v) <= math.radians(.2) for n,v in step['targets'].items())
                                stamp=tuple(sample_stamp(arm['joints'][n]) for n in NAMES)
                            elif step['kind']=='hand':
                                hand=self.services.hand(step['side'])
                                result=hand.get('last_result') or {}
                                holding=(stable_hand and result.get('status')=='holding' and
                                    result.get('target_raw')==step['raw'] and
                                    result.get('sequence')==hand_command.get('sequence') and
                                    bool((hand.get('hold_pending') or {}).get('completion')))
                                hand_ready(hand,confirming_hold=holding)
                                if not hand.get('lease_active'):raise ValueError('手部控制权已释放，回放中止')
                                if result.get('status') in ('timeout','failed','stopped'):raise ValueError('手部动作未完成：'+str(result))
                                reached=(not hand.get('busy') and result.get('target_raw')==step['raw'] and
                                    result.get('status') in ('target_reached','already_at_target') and
                                    all(abs(a-b)<=1 for a,b in zip(hand['sample']['position_raw'],step['raw'])))
                                if stable_hand:
                                    reached=(not hand.get('busy') and result.get('status')=='position_held' and
                                        result.get('target_raw')==step['raw'] and result.get('sequence')==hand_command.get('sequence') and
                                        result.get('hold_status')=='feedback_confirmed' and result.get('closing_target_active') is False and
                                        len(result.get('hold_target_raw',[]))==6 and
                                        all(abs(a-b)<=1 for a,b in zip(hand['sample']['position_raw'],result['hold_target_raw'])))
                                stamp=hand_stamp(hand['sample'])
                            else:
                                elapsed=time.monotonic()-began
                                reached=elapsed>=step['seconds'];stamp=time.monotonic()
                                if step.get('task_phase')=='return_wait':
                                    self.run['progress']={'step_id':step['id'],'remaining_s':max(0.,step['seconds']-elapsed)}
                            if stamp != last:count=count+1 if reached else 0;last=stamp
                            if count>=2:
                                if stable_hand:
                                    self.event('手部已保持当前位置，再进行下一步',step_id=step['id'],
                                        completion_reason=result['completion_reason'],target_raw=step['raw'],hold_raw=result['hold_target_raw'])
                                if step['kind']=='trajectory':self.update_progress(step,arm,trajectory_duration,completed=True)
                                self.run['completed'].append(step['id']);break
                        if timeout is not None and time.monotonic()-began>timeout:raise ValueError(step['name']+'到位等待超时')
                        time.sleep(.04)
            with self.actions,self.lock:
                self._check(sides);self.services.hold()
                self.run.update(status='completed',finished_at=time.time())
                if plan.get('execution_mode')=='continuous_replay' and plan.get('direction')=='forward':
                    self.remember_task_completion(plan)
                self.event(plan.get('completion_message') or ('单步执行完成，保持当前位置' if plan.get('execution_mode')=='single_step' else '已退回第一步并恢复对应手势，保持当前位置' if plan.get('direction')=='reverse' else '示范回放完成并保持；物品操作结果需现场确认'))
        except ReplayCancelled:pass
        except Exception as exc:
            with self.actions,self.lock:
                self.run.update(status='failed',finished_at=time.time(),failure_reason=str(exc))
                try:self.services.hold()
                except Exception as hold:self.run['hold_error']=str(hold)
                self.event(str(exc))

    def paused_continuation(self,plan,steps,index,progress,source_t,wait_remaining):
        continuation={'cycle':self.run['cycle']-1,'steps':steps[:],
                      'index':max(0,index),'completed':self.run['completed'][:]}
        step=steps[index] if index>=0 else None
        if step and step['kind']=='trajectory':
            curve=self.replay_curve(step['points'],plan['options'])
            fraction=progress.get('fraction',0.)
            cut=step['points'][0]['t']+curve.source_duration*fraction
            q,_=curve.at(curve.duration*fraction)
            approach={'id':'resume_'+uuid.uuid4().hex[:12],'kind':'arm','name':'平滑衔接暂停位置',
                      'targets':q,'source_start_s':source_t}
            remaining=[];span=curve.source_duration*(1.-fraction)
            if span>1e-6:
                # A cut can land microseconds before a knot. Re-sample the
                # remainder uniformly so restart scaling cannot amplify it.
                count=min(MAX_FRAMES,max(2,math.ceil(span/.02)+1));rest=[]
                for k in range(count):
                    t=cut+span*k/(count-1)
                    position,_=curve.at((t-step['points'][0]['t'])*curve.stretch)
                    rest.append({'t':t,'q':[position[n] for n in NAMES]})
                # Endpoint evaluation can round by one ULP. Preserve the exact
                # frozen targets used by the executor's completion contract.
                rest[0]['q']=[q[n] for n in NAMES]
                rest[-1]['q']=[step['targets'][n] for n in NAMES]
                tail=self.replay_curve(rest,plan['options'])
                remaining=[{**step,'points':rest,'targets':tail.targets,'source_start_s':source_t,**tail.summary()}]
            else:approach['targets']=step['targets']
            continuation['steps']=steps[:index]+[approach]+remaining+steps[index+1:]
        elif step and step['kind']=='wait':continuation['steps'][index]={**step,'seconds':wait_remaining}
        return continuation

    def pause(self,payload=None):
        with self.actions,self.lock:
            if self.run['status']!='running':raise ValueError('当前没有正在回放的示范')
            arm=self._check(enabled=False)
            plan=self.run['plan'];steps=plan['steps'];index=self.run['step_index']
            step=steps[index] if index>=0 else None
            if step and step['kind']=='trajectory':
                result=arm.get('last_move_result') or {}
                reached=not arm.get('moving') and result.get('reached') and result.get('targets')==step['targets']
                self.update_progress(step,arm,step['duration_s'],completed=reached)
            progress=self.run.get('progress') or {}
            previous_source=next((s['source_end_s'] for s in reversed(steps[:max(0,index)]) if 'source_end_s' in s),0.)
            source_t=progress.get('source_time_s',step.get('source_start_s',previous_source) if step else 0.)
            wait_remaining=max(0.,step['seconds']-(time.monotonic()-getattr(self,'_step_started',time.monotonic()))) if step and step['kind']=='wait' else None
            # Hold immediately, before potentially expensive tail planning.
            # The old worker exits on its next check and cannot advance steps.
            self.run['status']='pausing'
            try:
                self.services.hold()
                held_at=time.time();held_mono=time.monotonic();until=held_mono+2.;previous=None
                while True:
                    arm=self.services.arm();joints=arm_ready(arm,unclaimed=True,recording=True)
                    stamps={n:sample_stamp(j) for n,j in joints.items()}
                    if not arm.get('moving') and all(t >= (held_mono if 'position_timestamp_monotonic' in joints[n] else held_at) for n,t in stamps.items()):
                        if previous and all(stamps[n]>previous[n][0] for n in NAMES):
                            if all(abs(joints[n]['position']-previous[n][1])<=math.radians(.2) for n in NAMES):break
                            previous=None
                        if previous is None:previous={n:(stamps[n],joints[n]['position']) for n in NAMES}
                    if time.monotonic()>until:raise ValueError('暂停后双臂稳定位置尚未确认，请停止后重试')
                    time.sleep(.025)
                captured_at=time.time()
                self._continuation=self.paused_continuation(plan,steps,index,progress,source_t,wait_remaining)
                self.run.update(status='paused',paused_at=time.time(),paused_pose={
                    't':source_t,'observed_at_unix':captured_at,'joints':copy.deepcopy(joints),
                    'step_id':step['id'] if step else 'prepare'})
                self.event('回放已暂停并保持；可保存暂停实测位姿，继续将衔接剩余轨迹')
                return {'ok':True,'status':'paused'}
            except Exception as exc:
                self.run.update(status='failed',finished_at=time.time());self.event(str(exc));raise

    def resume(self,payload=None):
        with self.actions,self.lock:
            if self.run['status']!='paused':raise ValueError('当前没有暂停的回放')
            worker=self.worker;run_id=self.run['id']
        if worker:worker.join(2)
        with self.actions,self.lock:
            if self.run['status']!='paused' or self.run['id']!=run_id:raise ValueError('暂停状态已改变')
            if worker and worker.is_alive():raise ValueError('暂停尚在收尾，请稍后继续')
            arm_ready(self.services.arm(),unclaimed=True)
            for side in {s['side'] for s in self._frozen_plan['steps'] if s['kind']=='hand'}:
                hand_ready(self.services.hand(side),unclaimed=True)
            self.run.update(status='running',plan={**self._frozen_plan,'steps':self._continuation['steps']},
                            step_index=self._continuation['index'])
            self.run.pop('paused_pose',None);self.run.pop('progress',None)
            self._step_started=time.monotonic()
            self.event('从暂停位置继续；已完成动作不会重放')
            self.worker=threading.Thread(target=self._execute,args=(self._frozen_plan,self._continuation),daemon=True)
            self.worker.start()
            return {'accepted':True,'run_id':run_id}

    def stop(self,payload=None):
        with self.actions,self.lock:
            failure = self.run.get('failure_reason') or (self.run.get('message') if self.run['status']=='failed' else None)
            if self.run['status'] in ('running','pausing','paused'):self.run.update(status='stopped',finished_at=time.time())
            try:
                self.manual.stop()
                self.services.hold()
            except Exception as exc:
                self.run['status']='failed';self.event(str(exc));raise
            if failure:
                self.run['failure_reason']=failure
                self.event('已停止；故障原因：'+failure)
            else:self.event('回放已停止并保持；重新开始将从示范起点执行')
            return {'ok':True}

    def task3_preview(self):
        return self.preview({'id':self.selection['recording_id'],**self.selection})

    def task3_start(self):
        c=self.get(self.selection['recording_id'])
        return self.start({'id':c['id'],'expected_revision':c['revision'],**self.selection},source='task3')

    def close(self):
        self.record_stop.set()
        if self.recorder:self.recorder.join(4)
        self.stop()
        if self.worker:self.worker.join(4)
