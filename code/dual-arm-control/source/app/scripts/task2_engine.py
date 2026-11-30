"""Task-two orchestration over existing services; boot and editing never move."""
import copy
import json
import math
import os
from pathlib import Path
import threading
import time
import uuid

from cup_task_waypoints import ROOT, save, publish_task2_control_presets
from task1_engine import ACTIVE, Cancelled, LocalServices, TaskOne, hardware_ready
from task2_planning import (KEYS, LEGS, NAMES, LABELS, RightArmKinematics,
                            ReferenceSolveError, validate, issues, observation, compile_steps, solve_key)
from hand_control_limits import POSITION_FEEDBACK_MAX_AGE_S
from task_pose_manual import adjusted_targets

CONFIG_PATH = ROOT/'deploy/task2-control.json'


class RightServices(LocalServices):
    def claim_hand_only(self):
        self.credentials['hand'] = self.request(8780, '/api/claim', {})

    def request(self, port, path, payload=None):
        # The legacy /api/* hand endpoints are bound to the right-hand engine.
        if port == 8780:
            path = path.replace('/api/left/', '/api/', 1)
        return super().request(port, path, payload)

    def capture_state(self, kind):
        return self.request(8780, '/api/state') if kind == 'hand' else self.request(8766, '/api/state')


class TaskTwo(TaskOne):
    def __init__(self, services=None, config_path=CONFIG_PATH, journal=True):
        self.services = services or RightServices()
        self.config_path = Path(config_path)
        self.config = validate(json.loads(self.config_path.read_text()))
        if self.config_path.resolve() == CONFIG_PATH.resolve():
            publish_task2_control_presets(self.config)
        self.kinematics = RightArmKinematics()
        self.lock = threading.RLock()
        self.actions = threading.RLock()
        self.changed = threading.Condition(self.lock)
        self.worker = None
        self.pause_generation = 0
        self.journal = journal
        self.run = {'status': 'idle', 'message': '等待任务二配置', 'step_index': -1, 'completed': [], 'events': []}

    def event(self, message, **extra):
        with self.lock:
            entry = {'at': time.time(), 'message': message.replace('左手', '右手'), **extra}
            self.run['message'] = entry['message']
            self.run['events'] = (self.run['events']+[entry])[-80:]
            if self.journal:
                try:
                    with (ROOT/'reports/task2-control.jsonl').open('a') as out:
                        out.write(json.dumps({'run_id': self.run.get('id'), **entry}, ensure_ascii=False)+'\n')
                    save(ROOT/'reports/task2-last-run.json', self.run)
                except OSError as exc:
                    self.run['audit_error'] = str(exc)

    def idle_edit(self):
        if self.run['status'] in ACTIVE or self.worker and self.worker.is_alive():
            raise ValueError('任务进行中不能修改编排或采集位姿')

    def import_teaching_pose(self,payload):
        """Import a saved historical frame, never current hardware feedback."""
        with self.actions,self.lock:
            self.idle_edit()
            if payload.get('expected_config')!=self.config:raise ValueError('B类编排已更新，请刷新后导入')
            root=self.config_path.parent.parent
            library=json.loads((root/'deploy/continuous-teaching/frame-poses.json').read_text())
            pose=library['poses'].get(payload.get('pose_id'))
            if not pose or pose.get('coordinate_frame')!='motor_rad':raise ValueError('示教帧位姿不存在')
            kind=payload.get('kind')
            if kind not in ('keypoint','intermediate','initial'):raise ValueError('导入类型无效')
            key=payload.get('key')
            if kind=='keypoint' and key not in self.config['keypoints']:raise ValueError('请选择有效关键位')
            from arm_coordinates import motor_limits
            from teaching_trajectory import MARGIN
            names=[f'arm_right_R{i}_Joint' for i in range(1,8)]
            values={n:pose['targets'][n] for n in names};limits=motor_limits()
            if any(not limits[n][0]+MARGIN-1e-12 <= values[n] <= limits[n][1]-MARGIN+1e-12 for n in names):
                raise ValueError('保存帧位姿不满足当前关节内侧限幅，请从原帧重新保存')
            c=copy.deepcopy(self.config);ident=pose['id']
            c['poses'][ident]={'name':pose['name'],'targets':values}
            if kind=='keypoint':c['keypoints'][key]['reference_pose']=ident
            elif kind=='initial':c['initial_pose']=ident
            save(root/'reports/teaching-import-backups'/f'{time.time_ns()}-{self.config_path.stem}.json',self.config)
            result=self.configure(c)
            save(root/'reports/teaching-imports'/f'{time.time_ns()}-{ident}.json',{
                'target':self.config_path.name,'kind':kind,'key':key,'pose':pose})
            return result

    def manual_move(self, payload):
        """Start exactly one arm OR hand action from a current saved row."""
        with self.actions, self.lock:
            self.idle_edit()
            if set(payload) != {'kind', 'location', 'hand_slot', 'offset_m', 'orientation_offset_deg', 'expected_config'}:
                raise ValueError('单步操作字段无效')
            if payload['expected_config'] != self.config:
                raise ValueError('编排已更新，请保存或刷新后再移动')
            if self.services.credentials:
                raise ValueError('上次保持未确认，请先停止确认')
            c = copy.deepcopy(self.config)
            location = payload['location']
            if not isinstance(location, dict): raise ValueError('请选择关键位或中间位')
            if set(location) == {'key'} and isinstance(location['key'], str) and location['key'] in c['keypoints']:
                key = location['key']; row = c['keypoints'][key]; ident = row['reference_pose']
                offset, orientation = row['offset_m'], row['orientation_offset_deg']
                if payload['offset_m'] is not None or payload['orientation_offset_deg'] is not None:
                    raise ValueError('关键位使用已保存微调量')
            elif (set(location) == {'leg', 'index'} and isinstance(location['leg'], str) and
                  location['leg'] in c['routes'] and type(location['index']) is int and
                  0 <= location['index'] < len(c['routes'][location['leg']])):
                key = None; row = c['routes'][location['leg']][location['index']]; ident = row['pose_id']
                offset, orientation = payload['offset_m'], payload['orientation_offset_deg']
            else: raise ValueError('请选择有效关键位或中间位')
            kind = payload['kind']
            step = {'id': 'manual_'+str(kind), 'kind': kind}
            if kind == 'arm':
                if payload['hand_slot'] is not None: raise ValueError('机械臂单步不执行手部动作')
                if ident not in c['poses']: raise ValueError('先选择并保存该位置的参考位姿')
                if 'tcp_in_flange_m' in c: tcp = c['tcp_in_flange_m']
                else:
                    if key is None:
                        from task3_planning import ENDPOINTS, BUTTON_KEYS
                        start, end = ENDPOINTS[location['leg']]
                        key_for_tcp = end or start
                    else:
                        from task3_planning import BUTTON_KEYS
                        key_for_tcp = key
                    tcp = c['press_tcp_in_flange_m' if key_for_tcp in BUTTON_KEYS else 'grasp_tcp_in_flange_m']
                step.update(name='右臂移至 '+c['poses'][ident]['name'], pose_id='manual_reference', reference_pose=ident,
                            targets=adjusted_targets(c, c['poses'][ident]['targets'], offset, orientation, tcp, self.kinematics))
            elif kind == 'hand':
                slot = payload['hand_slot']
                if slot not in ('before_hand', 'after_hand'): raise ValueError('请选择到位前或到位后手姿态')
                action = c['hand_actions'].get(row[slot])
                if not action or action['raw'] is None: raise ValueError('该手动作尚未选择或示教')
                step.update(name='右手切换至 '+action['name'], target_raw=copy.deepcopy(action['raw']),
                            completion_condition=action['completion'], stable_s=c['grasp_stable_s'])
            else: raise ValueError('未知单步操作')
            hardware_ready(*self.services.state(), unclaimed=True)
            self.run = {'id': uuid.uuid4().hex, 'status': 'running', 'message': step['name'], 'manual': kind,
                        'step_index': 0, 'completed': [], 'events': [], 'started_at': time.time(),
                        'plan': {'steps': [step], 'config': c, 'solutions': {}, 'fallbacks': [], 'execution_mode': 'manual'}}
            self.worker = threading.Thread(target=self.execute_manual, args=(step, c), daemon=True)
            self.worker.start()
            return {'accepted': True, 'run_id': self.run['id'], 'step': copy.deepcopy(step)}

    def acquire(self):
        if self.run.get('manual') == 'hand':
            if not self.services.credentials:
                hardware_ready(*self.services.state(), unclaimed=True)
                self.services.claim_hand_only()
            return
        return super().acquire()

    def execute_manual(self, step, c):
        try:
            self.event(step['name']+'；单步调试')
            self.execute_step(step, c)
            while True:
                self.gate()
                with self.actions, self.lock:
                    if self.run['status'] == 'paused': continue
                    if self.run['status'] not in ACTIVE: raise Cancelled()
                    self.services.hold()
                    self.run.update(status='completed', completed=[step['id']], finished_at=time.time())
                    self.event('单步实测到位，控制权已释放')
                    break
        except Cancelled:
            pass
        except Exception as exc:
            with self.actions, self.lock:
                self.run['status'] = 'failed'
                try: self.services.hold()
                except Exception as hold_error: self.run['hold_error'] = str(hold_error)
                self.event(str(exc)); self.changed.notify_all()

    def configure(self, updates):
        with self.actions, self.lock:
            self.idle_edit()
            if set(updates)-set(self.config):
                raise ValueError('未知任务参数')
            c = validate({**self.config, **updates})
            save(self.config_path, c)
            self.config = c
            if self.config_path.resolve() == CONFIG_PATH.resolve():
                publish_task2_control_presets(c)
            return c

    def capture(self, payload):
        """Only read real feedback and save; never claim, enable or command."""
        with self.actions, self.lock:
            self.idle_edit()
            kind, ident = payload.get('kind'), payload.get('id')
            if kind not in ('hand', 'initial', 'keypoint', 'via'):
                raise ValueError('采集类型无效')
            c = copy.deepcopy(self.config)
            sample_state = self.services.capture_state(kind)
            if kind == 'hand':
                if ident not in c['hand_actions']:
                    raise ValueError('未知手部动作')
                hand = sample_state
                sample = hand.get('sample') or {}
                if (hand.get('side') != 'right' or hand.get('mode') != 'hardware' or
                        not hand.get('ready') or hand.get('direct_halt_required') or
                        not 0 <= time.time()-sample.get('sample_unix', 0) <= POSITION_FEEDBACK_MAX_AGE_S or
                        any(sample.get('fault_raw', [1]))):
                    raise ValueError('右手未就绪：'+str(hand.get('blocked_reason') or '反馈过期或保持未确认'))
                if hand.get('busy'):
                    raise ValueError('采集右手姿态前请等待手部动作结束')
                c['hand_actions'][ident]['raw'] = list(hand['sample']['position_raw'])
            elif kind in ('initial', 'keypoint', 'via'):
                if kind == 'keypoint' and ident not in KEYS:
                    raise ValueError('未知关键位')
                arm = sample_state
                if arm.get('simulated') or arm.get('closed') or arm.get('error'):
                    raise ValueError('右臂采集需要无故障的实机反馈')
                if arm.get('moving'):
                    raise ValueError('采集右臂位姿前请等待机械臂运动结束')
                now = time.time()
                for name in NAMES:
                    joint = arm.get('joints', {}).get(name, {})
                    value = joint.get('position')
                    stamp = joint.get('position_timestamp_unix', joint.get('timestamp_unix', 0))
                    if (not joint.get('fresh') or joint.get('fault') or
                            type(value) not in (int, float) or not math.isfinite(value) or
                            type(stamp) not in (int, float) or not 0 <= now-stamp <= .5):
                        raise ValueError('等待右臂七轴新鲜、无故障反馈：'+name)
                pose_id = 'capture_'+uuid.uuid4().hex[:12]
                c['poses'][pose_id] = {'name': payload.get('name') or ('初始位' if kind == 'initial' else KEYS[ident] if kind == 'keypoint' else '中间位'),
                                      'targets': {n: arm['joints'][n]['position'] for n in NAMES}}
                if kind == 'initial':
                    c['initial_pose'] = pose_id
                elif kind == 'keypoint':
                    c['keypoints'][ident]['reference_pose'] = pose_id
            return self.configure(c)

    def read_arm_targets(self):
        arm = self.services.capture_state('via')
        if arm.get('simulated') or arm.get('closed') or arm.get('error'):
            raise ValueError('右臂采集需要无故障的实机反馈')
        if arm.get('moving'):
            raise ValueError('采集右臂位姿前请等待机械臂运动结束')
        now = time.time()
        for name in NAMES:
            joint = arm.get('joints', {}).get(name, {})
            value = joint.get('position')
            stamp = joint.get('position_timestamp_unix', joint.get('timestamp_unix', 0))
            if (not joint.get('fresh') or joint.get('fault') or type(value) not in (int, float)
                    or not math.isfinite(value) or type(stamp) not in (int, float) or not 0 <= now-stamp <= .5):
                raise ValueError('等待右臂七轴新鲜、无故障反馈：'+name)
        return {n: arm['joints'][n]['position'] for n in NAMES}

    def save_pose_change(self, config):
        validate(config)
        if self.journal:
            save(ROOT/'reports/task2-pose-backups'/f'{time.time_ns()}-{uuid.uuid4().hex[:8]}.json', self.config)
        return self.configure(config)

    def reteach_pose(self, payload):
        with self.actions, self.lock:
            self.idle_edit()
            ident = payload.get('pose_id')
            if set(payload) != {'pose_id', 'expected_targets'} or not isinstance(ident, str) or ident not in self.config['poses']:
                raise ValueError('请选择现有位姿进行重新示教')
            if payload['expected_targets'] != self.config['poses'][ident]['targets']:
                raise ValueError('该位姿已被更新，请刷新后重新示教')
            c = copy.deepcopy(self.config)
            c['poses'][ident]['targets'] = self.read_arm_targets()
            return self.save_pose_change(c)

    def insert_pose(self, payload):
        with self.actions, self.lock:
            self.idle_edit()
            leg, index, name = payload.get('leg'), payload.get('index'), payload.get('name')
            if (set(payload) != {'leg', 'index', 'name', 'expected_route', 'expected_endpoints'} or not isinstance(leg, str)
                    or leg not in LEGS or type(index) is not int or not 0 <= index <= len(self.config['routes'][leg])
                    or not isinstance(name, str) or not 1 <= len(name.strip()) <= 80):
                raise ValueError('请选择路线、插入位置并填写新位姿名称')
            keys = self.config['keypoints']
            endpoints = {'approach': [self.config['initial_pose'], keys['pickup']['reference_pose']],
                         'to_sealer': [keys['pickup']['reference_pose'], keys['sealer']['reference_pose']],
                         'after_sealing': [keys['sealer']['reference_pose'], keys['sealed_pickup']['reference_pose']],
                         'to_final': [keys['sealed_pickup']['reference_pose'], keys['final']['reference_pose']],
                         'return': [keys['final']['reference_pose'], self.config['initial_pose']]}[leg]
            if payload['expected_route'] != self.config['routes'][leg] or payload['expected_endpoints'] != endpoints:
                raise ValueError('该段路线已被修改，请保存或刷新路线后再插入')
            if len(self.config['poses']) >= 100 or len(self.config['routes'][leg]) >= 30:
                raise ValueError('位姿库或该段中间位已达上限')
            c = copy.deepcopy(self.config)
            ident = 'capture_'+uuid.uuid4().hex[:12]
            c['poses'][ident] = {'name': name.strip(), 'targets': self.read_arm_targets()}
            c['routes'][leg].insert(index, {'pose_id': ident, 'before_hand': None, 'after_hand': None, 'wait_s': 0})
            return self.save_pose_change(c)

    def delete_poses(self, payload):
        """Persist deletions without hardware IO; retain incomplete route rows."""
        with self.actions, self.lock:
            self.idle_edit()
            ids = payload.get('pose_ids')
            if (set(payload) != {'pose_ids'} or not isinstance(ids, list) or not 1 <= len(ids) <= 100 or
                    any(not isinstance(ident, str) or ident not in self.config['poses'] for ident in ids)):
                raise ValueError('请选择位姿库中存在的位姿')
            c = copy.deepcopy(self.config)
            for ident in ids:
                c['poses'].pop(ident, None)
            if c['initial_pose'] in ids:
                c['initial_pose'] = None
            for point in c['keypoints'].values():
                if point['reference_pose'] in ids:
                    point['reference_pose'] = None
            for rows in c['routes'].values():
                for row in rows:
                    if row['pose_id'] in ids:
                        row['pose_id'] = None
            validate(c)
            if self.journal:
                save(ROOT/'reports/task2-pose-backups'/f'{time.time_ns()}-{uuid.uuid4().hex[:8]}.json', self.config)
            return self.configure(c)

    def import_poses(self):
        with self.actions, self.lock:
            self.idle_edit()
            plan = json.loads((ROOT/'deploy/right-cup-task-waypoints.json').read_text())
            if plan.get('side') != 'right' or plan.get('coordinate_frame') != 'motor_rad':
                raise ValueError('只允许导入右臂电机弧度位姿')
            c = copy.deepcopy(self.config)
            for ident, pose in plan['poses'].items():
                c['poses']['right_'+ident] = {'name': pose['name'], 'targets': copy.deepcopy(pose['targets'])}
            return self.configure(c)

    def perception(self):
        try:
            data = json.loads((ROOT/'web/task2-perception-state.json').read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def observation(self, label='cup', after=0, run_id=None, perception=None):
        perception = self.perception() if perception is None else perception
        scene = perception.get('observations')
        if not isinstance(scene, dict):
            try:
                scene = json.loads((ROOT/'web/task2-observations.json').read_text())
            except (OSError, ValueError) as exc:
                raise ValueError('任务二同帧三维观测尚未接入') from exc
        return observation(perception, scene, label, after=after, run_id=run_id)

    def readiness(self, c):
        # Real site references are mandatory; perception may select the
        # explicitly authorized reference-only fallback at each checkpoint.
        return issues(c)

    def state(self):
        with self.lock:
            c = copy.deepcopy(self.config)
            run = copy.deepcopy(self.run)
        result = {'pid': os.getpid(), 'config': c, 'run': run,
                  'worker_active': bool(self.worker and self.worker.is_alive()),
                  'reference_fallback_enabled': True,
                  'steps': run.get('plan', {}).get('steps', []) if run.get('plan') else compile_steps(c),
                  'keypoint_names': KEYS, 'route_names': LEGS}
        reasons = self.readiness(c)
        try:
            arm, hand = self.services.state()
            result.update(arm=arm, hand=hand)
            hardware_ready(arm, hand, unclaimed=run['status'] not in ACTIVE)
        except Exception as exc:
            reasons.append(str(exc).replace('左手', '右手'))
        p = self.perception()
        result['perception'] = {k: p.get(k) for k in ('available', 'model_loaded', 'same_source_frame', 'observed_at_unix', 'source_frame_id', 'source_camera_serial', 'reason', 'run_id', 'algorithm_version', 'image_jpeg_base64', 'observations', 'label_aliases')}
        result['perception']['objects'] = {label: ((p.get('result') or {}).get('objects') or {}).get(label) for label in LABELS}
        result['readiness'] = {'ready': not reasons, 'reasons': list(dict.fromkeys(reasons))}
        return result

    def preview(self):
        with self.lock:
            c = copy.deepcopy(self.config)
        reasons = issues(c)
        plan = {'steps': compile_steps(c), 'issues': reasons, 'solutions': {}, 'preview_only': True,
                'fallbacks': [], 'execution_mode': 'perception',
                'deferred': ['封口后抓取位在退让、等待后重新检查 cup_coverd；识别不满足或解算失败时后续使用参考轨迹及勾选的关键位微调']}
        if not reasons:
            try:
                data, reason = self.phase_observations(c, 'initial', 0, self.perception().get('run_id'))
                if not reason:
                    try:
                        for key in ('pickup', 'sealer', 'final'):
                            source = c['keypoints'][key]['source']
                            plan['solutions'][key] = solve_key(c, key, data.get(source), self.kinematics)
                    except ReferenceSolveError as exc:
                        reason = str(exc)
                if reason:
                    self.reference_plan(c, plan, tuple(KEYS), reason, 'initial')
            except Exception as exc:
                plan['issues'].append(str(exc))
        return plan

    def start(self):
        with self.actions, self.lock:
            self.idle_edit()
            if self.services.credentials:
                raise ValueError('上次保持未确认，请再次停止确认后重试')
            c = copy.deepcopy(self.config)
            reasons = self.readiness(c)
            if reasons:
                raise ValueError('暂不可启动：'+'；'.join(reasons))
            hardware_ready(*self.services.state(), unclaimed=True)
            self.run = {'id': uuid.uuid4().hex, 'status': 'perceiving', 'message': '检查感知或使用参考关键位',
                        'step_index': -1, 'completed': [], 'events': [], 'started_at': time.time(),
                        'plan': {'steps': compile_steps(c), 'config': c, 'solutions': {},
                                 'fallbacks': [], 'execution_mode': 'perception'}}
            self.worker = threading.Thread(target=self.execute, args=(c,), daemon=True)
            self.worker.start()
            return {'accepted': True, 'run_id': self.run['id']}

    def gate(self):
        super().gate()
        # Continue checking hardware while holding a cup, including the sealing
        # wait and perception checkpoint. Idle/preview never own credentials.
        if self.services.credentials:
            arm, hand = self.services.state()
            hand_only = self.run.get('manual') == 'hand'
            hardware_ready(arm, hand, enabled=not hand_only)
            if (not hand_only and not arm.get('lease_active')) or not hand.get('lease_active'):
                raise ValueError('控制权已被释放，任务中止')

    def delay(self, seconds):
        remaining = seconds
        while remaining > 0:
            self.gate()
            began = time.monotonic()
            time.sleep(min(.08, remaining))
            remaining -= time.monotonic()-began

    def phase_observations(self, c, phase, after, run_id):
        """One immediate check; never combine a valid cup with a failed target."""
        labels = (['cup']+(['target'] if c['keypoints']['final']['source'] == 'target' else [])
                  if phase == 'initial' else ['cup_coverd'])
        try:
            # Read the detector envelope once: independent file reads can race
            # a publisher update and spuriously combine two otherwise valid frames.
            snapshot = self.perception()
            data = {label: self.observation(label, after, run_id, perception=snapshot) for label in labels}
            if len({(d['source_frame_id'], d['run_id'], d['source_camera_serial']) for d in data.values()}) != 1:
                raise ValueError('杯子与成品目标尚未来自同一识别帧')
            return data, None
        except (ValueError, OSError) as exc:
            return {}, str(exc)

    def wait_observations(self, c, phase, after, run_id):
        """Allow a NEW three-frame window before selecting the recorded fallback.

        Preview remains immediate. Execution waits with pause/stop and hardware
        checks; paused time does not consume the configured perception budget.
        """
        remaining = c['perception_timeout_s']
        while True:
            self.gate()
            began = time.monotonic()
            data, reason = self.phase_observations(c, phase, after, run_id)
            remaining -= time.monotonic()-began
            self.gate()
            if not reason:
                return data, None
            if remaining <= 0:
                return {}, reason
            interval = min(.08, remaining)
            self.delay(interval)
            remaining -= interval

    def reference_plan(self, c, plan, keys, reason, phase):
        """Recorded route, with explicitly opted-in keypoint adjustments only."""
        solutions = {}
        for key in keys:
            point = c['keypoints'][key]
            ref = point['reference_pose']
            if point.get('apply_adjustment_in_reference') and any(point['offset_m']+point['orientation_offset_deg']):
                solved = solve_key(c, key, None, self.kinematics, fixed_reference=True)
                solved.update(mode='reference_adjusted', reason=reason)
                solutions[key] = solved
            else:
                solutions[key] = {'targets': copy.deepcopy(c['poses'][ref]['targets']),
                                  'mode': 'reference_fallback', 'reference_pose': ref, 'reason': reason}
        # Publish only after every requested adjustment passes the existing IK guards.
        plan['execution_mode'] = 'reference_only' if phase == 'initial' else 'reference_remaining'
        plan['fallbacks'].append({'phase': phase, 'reason': reason, 'keypoints': list(keys)})
        plan['solutions'].update(solutions)
        for step in plan['steps']:
            key = step.get('keypoint')
            if key in solutions:
                solved = solutions[key]
                step.update(targets=solved['targets'], dynamic=False, reference_fallback=True,
                            reference_adjustment=solved['mode'] == 'reference_adjusted')
                step.pop('grasp_guard', None)
                if solved.get('grasp_guard'):
                    step.update(pose_id='grasp', grasp_guard=solved['grasp_guard'])

    def use_references(self, c, solutions, phase, reason):
        keys = tuple(KEYS) if phase == 'initial' else ('sealed_pickup', 'final')
        with self.lock:
            reference = copy.deepcopy(self.run['plan'])
        self.reference_plan(c, reference, keys, reason, phase)
        while True:
            self.gate()
            with self.actions, self.lock:
                if self.run['status'] == 'paused':
                    continue
                if self.run['status'] not in ACTIVE:
                    raise Cancelled()
                self.run['plan'] = reference
                solutions.update(copy.deepcopy(reference['solutions']))
                self.event('参考位保底：'+reason+'；'+('整轮' if phase == 'initial' else '后续')+'按参考轨迹运行，并应用各关键位勾选的微调',
                           fallback_phase=phase, fallback_reason=reason)
                return

    def execute(self, c):
        observations, solutions = {}, {}
        reference_only = False
        perception_run = self.perception().get('run_id')
        sealed_after = None
        try:
            for index, original in enumerate(self.run['plan']['steps']):
                step = copy.deepcopy(original)
                while True:
                    self.gate()
                    with self.actions, self.lock:
                        # Never wait for resume while holding the actions lock:
                        # the resume/stop endpoints themselves require it.
                        if self.run['status'] == 'paused':
                            continue
                        if self.run['status'] not in ACTIVE:
                            raise Cancelled()
                        self.run['step_index'] = index
                        self.run['status'] = 'running'
                        self.event(step['name'])
                        break
                if step['kind'] == 'sense':
                    if not reference_only:
                        data, reason = self.wait_observations(c, step['phase'], 0 if step['phase'] == 'initial' else sealed_after,
                                                               perception_run)
                        self.gate()
                        if reason:
                            reference_only = True
                            self.use_references(c, solutions, step['phase'], reason)
                        else:
                            observations.update(data)
                elif step['kind'] == 'solve':
                    keys = ('pickup', 'sealer', 'final') if step['phase'] == 'initial' else ('sealed_pickup',)
                    labels = [c['keypoints'][key]['source'] for key in keys if c['keypoints'][key]['source'] != 'fixed']
                    # A pause between sensing and solving can age the frame.
                    if not reference_only and any(not 0 <= time.time()-observations[label]['observed_at_unix'] < 2.5 for label in labels):
                        data, reason = self.wait_observations(c, step['phase'], 0 if step['phase'] == 'initial' else sealed_after,
                                                               perception_run)
                        self.gate()
                        if reason:
                            reference_only = True
                            self.use_references(c, solutions, step['phase'], reason)
                        else:
                            observations.update(data)
                    if not reference_only:
                        try:
                            for key in keys:
                                source = c['keypoints'][key]['source']
                                solutions[key] = solve_key(c, key, observations.get(source), self.kinematics)
                        except ReferenceSolveError as exc:
                            reference_only = True
                            self.use_references(c, solutions, step['phase'], str(exc))
                    with self.lock:
                        self.run['plan']['solutions'] = copy.deepcopy(solutions)
                elif step['kind'] == 'wait':
                    self.delay(step['seconds'])
                    if step.get('sealing'):
                        # Require the complete stability window AFTER the wait.
                        sealed_after = time.time()
                else:
                    if step.get('keypoint') in solutions:
                        solved = solutions[step['keypoint']]
                        step['targets'] = solved['targets']
                        if solved.get('grasp_guard'):
                            step.update(pose_id='grasp', grasp_guard=solved['grasp_guard'])
                    self.execute_step(step, c)
                with self.lock:
                    self.run['completed'].append(original['id'])
            while True:
                self.gate()
                with self.actions, self.lock:
                    if self.run['status'] == 'paused':
                        continue
                    if self.run['status'] not in ACTIVE:
                        raise Cancelled()
                    self.services.hold()
                    self.run['status'] = 'completed'
                    self.run['finished_at'] = time.time()
                    self.event('任务二完成，右臂已回到初始位')
                    break
        except Cancelled:
            pass
        except Exception as exc:
            with self.actions, self.lock:
                self.run['status'] = 'failed'
                try:
                    self.services.hold()
                except Exception as hold_error:
                    self.run['hold_error'] = str(hold_error)
                self.event(str(exc))
                self.changed.notify_all()
